using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using ConstantineHub.Adapters.LocalFiles;
using ConstantineHub.Core;

namespace ConstantineHub.SmokeTests;

internal static class LocalFilesTunnelTests
{
    internal static void Run()
    {
        var fixture = Path.Combine(Path.GetTempPath(), "hub-local-files-tunnel-" + Guid.NewGuid().ToString("N"));
        var allowed = Path.Combine(fixture, "allowed");
        Directory.CreateDirectory(allowed);
        var names = new[] { "TUNNEL_CLIENT_PROFILE_DIR", "TUNNEL_CLIENT_PROFILE_FILE", "CONSTANTINE_TUNNEL_CLIENT",
            "CONTROL_PLANE_API_KEY", "CONSTANTINE_FILES_CONFIG" };
        var old = names.ToDictionary(n => n, Environment.GetEnvironmentVariable);
        try
        {
            var configPath = Path.Combine(fixture, "files.json");
            var config = JsonSerializer.Serialize(new
            {
                schema_version = 1,
                allowed_roots = new[] { new { path = allowed, permissions = new[] { "read" } } }
            });
            File.WriteAllText(configPath, config);
            Environment.SetEnvironmentVariable(names[0], fixture);
            Environment.SetEnvironmentVariable(names[1], null);
            Environment.SetEnvironmentVariable(names[2], Environment.ProcessPath);
            Environment.SetEnvironmentVariable(names[3], "isolated-smoke-fixture");
            Environment.SetEnvironmentVariable(names[4], configPath);

            using var listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            var port = ((IPEndPoint)listener.LocalEndpoint).Port;
            listener.Stop();
            var profilePath = Path.Combine(fixture, "constantine-files.yaml");
            var yaml = $"tunnel_id: smoke_files\ncommand: existing-files-launcher.cmd\nlisten_addr: 127.0.0.1:{port}\n";
            File.WriteAllText(profilePath, yaml);
            using var adapter = new LocalFilesAdapter();
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));

            adapter.StartAsync(deadline.Token).GetAwaiter().GetResult();
            var firstPid = CheckLaunch(adapter, profilePath, 1, "Start");
            adapter.StartAsync(deadline.Token).GetAwaiter().GetResult();
            Check(CheckLaunch(adapter, profilePath, 1, "already-running Start") == firstPid,
                "Local Files Start retains a healthy owned tunnel");

            adapter.RestartAsync(deadline.Token).GetAwaiter().GetResult();
            var secondPid = CheckLaunch(adapter, profilePath, 2, "Restart");
            Check(secondPid != firstPid, "Local Files Restart replaces its owned process");

            var deadPath = profilePath + ".dead";
            File.WriteAllText(deadPath, "");
            var degraded = adapter.GetStatusAsync(deadline.Token).GetAwaiter().GetResult();
            Check(degraded.State == AdapterState.Degraded && degraded.Summary.Contains("advertised command PID"),
                "Local Files reports a dead MCP child even when its tunnel health stays green");
            // Only the old fixture has a dead child; its replacement starts healthy.
            adapter.LogLine += line => { if (line.Contains("Stopped Hub-owned tunnel")) File.Delete(deadPath); };
            adapter.StartAsync(deadline.Token).GetAwaiter().GetResult();
            Check(CheckLaunch(adapter, profilePath, 3, "dead-child recovery") != secondPid,
                "Local Files recovery replaces its owned tunnel with the serialized launch policy");

            adapter.StopAsync(deadline.Token).GetAwaiter().GetResult();
            Check(adapter.GetStatusAsync(deadline.Token).GetAwaiter().GetResult().State == AdapterState.Stopped,
                "Local Files Stop releases the isolated tunnel");
            Check(File.ReadAllText(profilePath) == yaml && File.ReadAllText(configPath) == config,
                "Local Files launch policy preserves the existing profile target and allowlist");
        }
        finally
        {
            foreach (var name in names) Environment.SetEnvironmentVariable(name, old[name]);
            Directory.Delete(fixture, recursive: true);
        }
    }

    private static int CheckLaunch(LocalFilesAdapter adapter, string profilePath, int expectedCount, string operation)
    {
        var launches = File.ReadAllLines(profilePath + ".launches.jsonl");
        Check(launches.Length == expectedCount, $"Local Files {operation} creates only the expected tunnel process");
        using var launch = JsonDocument.Parse(launches[^1]);
        var arguments = launch.RootElement.GetProperty("arguments").EnumerateArray().Select(value => value.GetString());
        Check(arguments.SequenceEqual(new[] { "run", "--profile", "constantine-files", "--mcp.max-concurrent-requests", "1" }),
            $"Local Files {operation} passes the single-worker policy to the actual child process");
        var pid = launch.RootElement.GetProperty("pid").GetInt32();
        var status = adapter.GetStatusAsync().GetAwaiter().GetResult();
        Check(status.State == AdapterState.Running && status.Details?["Owned PID"] == pid.ToString(),
            $"Local Files {operation} reaches readiness for that owned process");
        return pid;
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new Exception("FAIL: " + message);
        Console.WriteLine("PASS: " + message);
    }
}
