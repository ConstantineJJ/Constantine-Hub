using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Reflection;
using ConstantineHub.Core;

namespace ConstantineHub.SmokeTests;

internal static class TunnelLifecycleTests
{
    internal static int Serve(string name, string? healthFile = null)
    {
        var profile = TunnelProfile.Load(name);
        var listener = new TcpListener(IPAddress.Loopback, healthFile is null ? profile.HealthPort : 0);
        listener.Start();
        if (healthFile is not null)
        {
            var port = ((IPEndPoint)listener.LocalEndpoint).Port;
            profile = profile with { HealthPort = port, ListenAddress = $"127.0.0.1:{port}" };
            File.WriteAllText(healthFile, $"http://{profile.ListenAddress}\n");
        }
        File.AppendAllText(profile.ProfilePath + ".launches.jsonl", JsonSerializer.Serialize(new
        {
            pid = Environment.ProcessId,
            arguments = Environment.GetCommandLineArgs().Skip(1).ToArray()
        }) + Environment.NewLine);
        while (true)
        {
            using var client = listener.AcceptTcpClient();
            try
            {
                using var stream = client.GetStream();
                using var reader = new StreamReader(stream, leaveOpen: true);
                var request = reader.ReadLine();
                if (request is null) continue; // A TCP-only readiness probe.
                var fault = File.Exists(profile.ProfilePath + ".fault") ? File.ReadAllText(profile.ProfilePath + ".fault") : "";
                if (fault is "terminal" or "tool-error" && !File.Exists(profile.ProfilePath + ".emitted"))
                {
                    File.WriteAllText(profile.ProfilePath + ".emitted", "");
                    Console.WriteLine(JsonSerializer.Serialize(new
                    {
                        component = fault == "terminal" ? "mcpclient" : "tool",
                        transport = "stdio",
                        msg = "stdio MCP command exited; tunnel-client remains running in degraded mode"
                    }));
                }
                var body = request.Contains("/api/status") ? JsonSerializer.Serialize(new
                {
                    control_plane_tunnel_id = profile.TunnelId,
                    health_listen_addr = profile.ListenAddress,
                    channels = new[] { new { name = "main", enabled = fault != "disabled", transport_kind = "stdio", probe_status = fault == "probe" ? "failed" : "ok",
                        details = new[] { new { key = "command", value = profile.McpCommand },
                            new { key = "pid", value = fault == "missing-pid" ? "" : File.Exists(profile.ProfilePath + ".dead") ? "2147483647" : Environment.ProcessId.ToString() } } } }
                }) : "{}";
                var code = fault == "not-ready" && request.Contains("/readyz") ? "503 Unavailable" : "200 OK";
                var response = Encoding.UTF8.GetBytes("HTTP/1.1 " + code + "\r\nContent-Type: application/json\r\nContent-Length: " +
                    Encoding.UTF8.GetByteCount(body) + "\r\nConnection: close\r\n\r\n" + body);
                stream.Write(response);
            }
            catch (IOException) { }
        }
    }

    internal static void Run()
    {
        var budget = new StdioRecoveryBudget();
        Require(budget.TryTake(0) && !budget.TryTake(14_999) && budget.TryTake(15_000) &&
            budget.TryTake(30_000) && !budget.TryTake(299_999) && budget.TryTake(300_000),
            "automatic recovery enforces cooldown and a rolling five-minute limit");
        var fixture = Path.Combine(Path.GetTempPath(), "hub-tunnel-test-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(fixture);
        var names = new[] { "TUNNEL_CLIENT_PROFILE_DIR", "TUNNEL_CLIENT_PROFILE_FILE", "CONSTANTINE_TUNNEL_CLIENT", "CONTROL_PLANE_API_KEY" };
        var old = names.ToDictionary(n => n, Environment.GetEnvironmentVariable);
        Process? external = null;
        try
        {
            Environment.SetEnvironmentVariable(names[0], fixture);
            Environment.SetEnvironmentVariable(names[1], null);
            Environment.SetEnvironmentVariable(names[2], Environment.ProcessPath);
            Environment.SetEnvironmentVariable(names[3], "isolated-smoke-fixture");
            var probe = new TcpListener(IPAddress.Loopback, 0);
            probe.Start();
            var port = ((IPEndPoint)probe.LocalEndpoint).Port;
            probe.Stop();
            var profilePath = Path.Combine(fixture, "smoke-tunnel.yaml");
            var yaml = $"tunnel_id: smoke_tunnel\ncommand: fake-mcp.cmd\nlisten_addr: 127.0.0.1:{port}\n";
            File.WriteAllText(profilePath, yaml);
            var start = new ProcessStartInfo(Environment.ProcessPath!) { UseShellExecute = false, CreateNoWindow = true };
            start.ArgumentList.Add("run");
            start.ArgumentList.Add("--profile");
            start.ArgumentList.Add("smoke-tunnel");
            external = Process.Start(start)!;
            using var adapter = new TestAdapter();
            Require(adapter.Arguments.SequenceEqual(new[] { "run", "--profile", "smoke-tunnel" }),
                "default tunnel launch arguments remain unchanged");
            WaitReady();
            Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.External, "pre-existing tunnel remains external");
            adapter.StartAsync().GetAwaiter().GetResult();
            Require(adapter.Pid is null, "Start adopts health without taking external process ownership");
            try { adapter.RestartAsync().GetAwaiter().GetResult(); throw new Exception("External restart unexpectedly succeeded"); }
            catch (ExternalTunnelControlException ex) { Require(ex.Message.Contains("app or terminal"), "external restart returns expected launcher guidance"); }
            adapter.StopAsync().GetAwaiter().GetResult();
            Require(!external.HasExited && adapter.Pid is null, "Stop and Restart do not kill or replace the external process");
            File.WriteAllText(profilePath + ".dead", "");
            Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Degraded,
                "readyz and stale probe_status cannot hide an exited MCP child");
            adapter.CheckExitedStdioAsync().GetAwaiter().GetResult();
            Require(!external.HasExited && adapter.Pid is null, "automatic recovery leaves external tunnels alone");
            try { adapter.StartAsync().GetAwaiter().GetResult(); throw new Exception("Dead external MCP Start unexpectedly succeeded"); }
            catch (ExternalTunnelControlException) { Require(!external.HasExited, "Start protects an external tunnel with a dead MCP child"); }
            try { adapter.RestartAsync().GetAwaiter().GetResult(); throw new Exception("Dead external MCP Restart unexpectedly succeeded"); }
            catch (ExternalTunnelControlException) { Require(!external.HasExited, "Restart protects an external tunnel with a dead MCP child"); }
            File.Delete(profilePath + ".dead");
            foreach (var fault in new[] { "disabled", "probe", "missing-pid", "not-ready" })
            {
                File.WriteAllText(profilePath + ".fault", fault);
                Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Degraded,
                    "unavailable MCP channel is degraded: " + fault);
            }
            File.Delete(profilePath + ".fault");
            File.WriteAllText(profilePath, yaml.Replace("smoke_tunnel", "different_tunnel"));
            try { adapter.RestartAsync().GetAwaiter().GetResult(); throw new Exception("Occupied port restart unexpectedly succeeded"); }
            catch (InvalidOperationException) { Require(!external.HasExited, "mismatched tunnel is a real error and remains untouched"); }
            File.WriteAllText(profilePath, yaml);
            external.Kill();
            external.WaitForExit(3000);
            using (var canceledStart = new TestAdapter())
            using (var cancel = new CancellationTokenSource())
            {
                cancel.Cancel();
                try { canceledStart.StartAsync(cancel.Token).GetAwaiter().GetResult(); throw new Exception("Canceled Start succeeded"); }
                catch (OperationCanceledException) { }
                Require(canceledStart.Pid is null, "pre-canceled Start does not create an owned tunnel");
            }
            adapter.StartAsync().GetAwaiter().GetResult();
            var firstPid = adapter.Pid;
            Require(firstPid is not null && adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Running, "Hub-owned Start reaches readiness");
            File.WriteAllText(profilePath + ".fault", "tool-error");
            adapter.GetStatusAsync().GetAwaiter().GetResult();
            Thread.Sleep(80);
            adapter.CheckExitedStdioAsync().GetAwaiter().GetResult();
            Require(adapter.Pid == firstPid, "ordinary tool errors never trigger automatic recovery");
            Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Running,
                "tool text resembling a terminal event cannot degrade a healthy tunnel");
            File.Delete(profilePath + ".emitted");
            File.WriteAllText(profilePath + ".fault", "terminal");
            var failureDeadline = DateTime.UtcNow.AddSeconds(2);
            while (adapter.GetStatusAsync().GetAwaiter().GetResult().State != AdapterState.Degraded && DateTime.UtcNow < failureDeadline)
                Thread.Sleep(20);
            Require(adapter.Pid == firstPid && adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Degraded,
                "authoritative stdio exit overrides a live wrapper PID and stale green health");
            File.Delete(profilePath + ".fault");
            Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Degraded,
                "terminal failure stays degraded until the owned process is replaced");
            var managed = (ManagedProcess)typeof(TunnelProfileAdapterBase).GetField("_ownedTunnel", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(adapter)!;
            var oldProcess = (Process)typeof(ManagedProcess).GetField("_process", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(managed)!;
            var starts = adapter.ManualStarts;
            Task.WhenAll(adapter.CheckExitedStdioAsync(), adapter.CheckExitedStdioAsync()).GetAwaiter().GetResult();
            Require(adapter.ManualStarts == starts && File.ReadAllLines(profilePath + ".launches.jsonl").Length == 3,
                "overlapping ticks replace the tunnel once without launching the application");
            Require(adapter.Pid != firstPid && adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Running,
                "fresh owned process clears the prior terminal failure and restores readiness");
            typeof(ManagedProcess).GetMethod("ForwardOutput", BindingFlags.Instance | BindingFlags.NonPublic)!.Invoke(managed,
                [oldProcess, "{\"component\":\"mcpclient\",\"transport\":\"stdio\",\"msg\":\"stdio MCP command exited; tunnel-client remains running in degraded mode\"}", ""]);
            Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Running,
                "late terminal output from the previous process cannot degrade its replacement");
            firstPid = adapter.Pid;
            File.WriteAllText(profilePath + ".dead", "");
            Require(adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Degraded,
                "Hub-owned tunnel reports a dead MCP child as degraded");
            adapter.CheckExitedStdioAsync().GetAwaiter().GetResult();
            Require(adapter.Pid == firstPid, "probe failures alone do not trigger recovery");
            // The replacement fixture represents a fresh child process.
            adapter.LogLine += line => { if (line.Contains("Stopped Hub-owned tunnel")) File.Delete(profilePath + ".dead"); };
            adapter.StartAsync().GetAwaiter().GetResult();
            Require(adapter.Pid is not null && adapter.Pid != firstPid && adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Running,
                "Start recovers a Hub-owned tunnel whose MCP child exited");
            firstPid = adapter.Pid;
            adapter.RestartAsync().GetAwaiter().GetResult();
            Require(adapter.Pid is not null && adapter.Pid != firstPid && adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Running,
                "Hub-owned Restart replaces its process and reaches readiness");
            adapter.StopAsync().GetAwaiter().GetResult();
            adapter.CheckExitedStdioAsync().GetAwaiter().GetResult();
            Require(adapter.Pid is null && adapter.GetStatusAsync().GetAwaiter().GetResult().State == AdapterState.Stopped, "Hub-owned Stop releases its process and listener");
        }
        finally
        {
            if (external is not null) { if (!external.HasExited) { external.Kill(); external.WaitForExit(3000); } external.Dispose(); }
            foreach (var name in names) Environment.SetEnvironmentVariable(name, old[name]);
            Directory.Delete(fixture, recursive: true);
        }
    }

    private static void WaitReady()
    {
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed < TimeSpan.FromSeconds(5))
        {
            if (TunnelRuntimeProbe.ProbeAsync("smoke-tunnel").GetAwaiter().GetResult().State == TunnelRuntimeState.RunningExpected) return;
            Thread.Sleep(50);
        }
        throw new TimeoutException("Fixture tunnel failed to become ready.");
    }

    private static void Require(bool condition, string description)
    {
        if (!condition) throw new Exception("FAIL: " + description);
        Console.WriteLine("PASS: " + description);
    }

    private sealed class TestAdapter() : TunnelProfileAdapterBase("smoke-tunnel")
    {
        public override string Id => "smoke";
        public override string DisplayName => "Smoke tunnel";
        internal int? Pid => OwnedTunnelPid;
        internal int ManualStarts { get; private set; }
        public override Task StartAsync(CancellationToken cancellationToken = default)
        {
            ManualStarts++;
            return base.StartAsync(cancellationToken);
        }
        internal IReadOnlyList<string> Arguments => TunnelRunArguments;
    }
}
