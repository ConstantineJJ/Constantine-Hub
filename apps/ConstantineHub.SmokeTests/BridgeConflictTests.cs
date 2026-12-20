using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using ConstantineHub.Adapters.Blender;
using ConstantineHub.Adapters.Godot;
using ConstantineHub.Adapters.LocalFiles;
using ConstantineHub.Core;

namespace ConstantineHub.SmokeTests;

internal static class BridgeConflictTests
{
    internal static async Task Run()
    {
        var root = Directory.CreateTempSubdirectory("conhub-conflicts-").FullName;
        var blenderConfig = BlenderSettingsStore.ConfigPath;
        var env = new Dictionary<string, string?>
        {
            ["TUNNEL_CLIENT_PROFILE_DIR"] = root, ["TUNNEL_CLIENT_PROFILE_FILE"] = null,
            ["CONTROL_PLANE_API_KEY"] = "isolated-smoke-fixture",
            ["CONSTANTINE_TUNNEL_CLIENT"] = Environment.ProcessPath,
            ["CONSTANTINE_FILES_CONFIG"] = Path.Combine(root, "files.json"),
            ["CONSTANTINE_GODOT_MCP_CONFIG"] = Path.Combine(root, "godot.json"),
            ["TOOLS_C_ROOT"] = root
        };
        var old = env.Keys.ToDictionary(key => key, Environment.GetEnvironmentVariable);
        try
        {
            foreach (var pair in env) Environment.SetEnvironmentVariable(pair.Key, pair.Value);
            BlenderSettingsStore.ConfigPath = Path.Combine(root, "blender.json");
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(55));
            await Exercise(root, deadline.Token);
        }
        finally
        {
            foreach (var pair in old) Environment.SetEnvironmentVariable(pair.Key, pair.Value);
            BlenderSettingsStore.ConfigPath = blenderConfig;
            Directory.Delete(root, true);
        }
    }

    private static async Task Exercise(string root, CancellationToken token)
    {
        string Write(string relative, string data)
        {
            var path = Path.GetFullPath(relative, root);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(path, data);
            return path;
        }

        // CI stages the actual addon and an isolated Python environment under the smoke output.
        Check(GodotSettingsStore.RepositoryAdapterRoot.StartsWith(AppContext.BaseDirectory, StringComparison.OrdinalIgnoreCase)
            && File.Exists(Path.Combine(GodotSettingsStore.RepositoryAdapterRoot, ".venv", "Scripts", "python.exe")),
            "Godot test uses only staged adapter files");
        Write("files.json", JsonSerializer.Serialize(new { schema_version = 1,
            allowed_roots = new[] { new { path = root, permissions = new[] { "read" } } } }));
        Write("manifest.json", "{}");
        Write("docs/foundation.md", "fixture");
        Write(".tooling/config.json", "{}");
        foreach (var skill in new[] { "godot-project", "godot-asset-integration", "verification" })
        {
            Write($"skills/{skill}/SKILL.md", skill);
            Write($"server/skills/{skill}/SKILL.md", skill);
        }
        foreach (var project in new[] { "one", "two" })
            Write($"{project}/project.godot", "[application]\nconfig/name=\"Fixture\"\n");

        using var godotPort = Listen();
        using var blenderPort = Listen();
        using var filesPort = Listen();
        using var bridge = Listen();
        using var editor = Listen();
        using var runtime = Listen();
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(token);
        var serve = ServeEditor(editor, stop.Token);
        var profiles = new Dictionary<string, string>();
        void Profile(string name, string command, TcpListener busy)
        {
            var yaml = $"tunnel_id: tunnel_{name}\ncommand: {command.Replace('\\', '/')}\nlisten_addr: 127.0.0.1:{Port(busy)}\n";
            profiles[Write(name + ".yaml", yaml)] = yaml;
        }
        Profile("godot-local", GodotSettingsStore.McpCommand, godotPort);
        Profile("blender-local", Write("server/blender.cmd", ""), blenderPort);
        Profile("constantine-files", "existing-files-launcher.cmd", filesPort);
        GodotSettingsStore.Save(new GodotSettings(Path.Combine(root, "one"), "godot-local", "tunnel_godot-local",
            Port(godotPort), "127.0.0.1", Port(editor), "127.0.0.1", Port(runtime), null, root, false));
        BlenderSettingsStore.Save(BlenderSettings.Default with { AutoLaunchBlender = false, BridgePort = Port(bridge) });
        using var godot = new GodotAdapter();
        using var blender = new BlenderAdapter();
        using var files = new LocalFilesAdapter();

        async Task<string> Ready(TunnelProfileAdapterBase adapter, TcpListener conflict)
        {
            var status = await adapter.GetStatusAsync(token);
            Check(status.State == AdapterState.Running, adapter.Id + " ready: " + status.Summary);
            var pid = status.Details!["Owned PID"];
            var port = int.Parse(status.Details["Health"].Split(':').Last());
            Check(port != Port(conflict) && HealthListener.Owner(port)?.ToString() == pid,
                adapter.Id + " uses its own temporary listener");
            return pid;
        }

        try
        {
            var diagnosis = await godot.DoctorAsync(token);
            Check(diagnosis.Contains("Isolated doctor godot-local") && diagnosis.Contains("Selected project editor: connected"),
                "Doctor bypasses the known conflict and verifies a slow editor response");
            await Task.WhenAll(blender.StartAsync(token), files.StartAsync(token), godot.StartAsync(token));
            var blenderPid = await Ready(blender, blenderPort);
            var filesPid = await Ready(files, filesPort);
            var godotPid = await Ready(godot, godotPort);
            await godot.StartAsync(token);
            Check(await Ready(godot, godotPort) == godotPid, "Start retains the running Godot tunnel");
            await godot.RestartAsync(token);
            Check(await Ready(godot, godotPort) != godotPid, "Restart replaces the Godot child");
            await godot.SelectProjectAsync(Path.Combine(root, "two"), token);
            Check(godot.Settings.ProjectRoot == Path.Combine(root, "two"), "Godot selected the second project");
            await Ready(godot, godotPort);
            var fault = Write("godot-local.yaml.dead", "");
            godot.LogLine += line => { if (line.Contains("Stopped Hub-owned tunnel")) File.Delete(fault); };
            await godot.RecoverAsync(true, token);
            await Ready(godot, godotPort);
            Check(await Ready(blender, blenderPort) == blenderPid && await Ready(files, filesPort) == filesPid,
                "Godot recovery leaves Blender and Local Files connected to the same processes");
            await godot.StopAsync(token);
            foreach (var busy in new[] { filesPort, blenderPort, godotPort })
                Check(!busy.Pending() && HealthListener.Owner(Port(busy)) == Environment.ProcessId,
                    "no traffic or termination on the unrelated listener");
            godotPort.Stop();
            await godot.StartAsync(token);
            Check((await godot.GetStatusAsync(token)).Details!["Health"] == $"127.0.0.1:{godot.Settings.HealthPort}",
                "Godot returns to the configured port after release");
            Check(profiles.All(p => File.ReadAllText(p.Key) == p.Value), "all three profiles are unchanged");
        }
        finally
        {
            stop.Cancel();
            try { await serve; } catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
        }
    }

    private static async Task ServeEditor(TcpListener editor, CancellationToken token)
    {
        var first = true;
        while (true)
        {
            using var client = await editor.AcceptTcpClientAsync(token);
            using var stream = client.GetStream();
            using var reader = new StreamReader(stream, leaveOpen: true);
            using var request = JsonDocument.Parse((await reader.ReadLineAsync(token))!);
            if (first) { await Task.Delay(1050, token); first = false; }
            var json = JsonSerializer.Serialize(new { id = request.RootElement.GetProperty("id").GetString(),
                ok = true, result = new { project_path = GodotSettingsStore.Load().ProjectRoot } });
            await stream.WriteAsync(Encoding.UTF8.GetBytes(json + "\n"), token);
        }
    }

    private static TcpListener Listen()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        return listener;
    }

    private static int Port(TcpListener listener) => ((IPEndPoint)listener.LocalEndpoint).Port;

    private static void Check(bool ok, string description)
    {
        if (!ok) throw new Exception("FAIL: " + description);
        Console.WriteLine("PASS: " + description);
    }
}
