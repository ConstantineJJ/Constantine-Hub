using ConstantineHub;
using System.Diagnostics;
using ConstantineHub.Adapters.Godot;
using ConstantineHub.Adapters.Blender;
using ConstantineHub.Core;
using Tomlyn;
using Tomlyn.Model;
using HubUpdater = ConstantineHub.Updater.Program;
using ConstantineHub.Updater;

namespace ConstantineHub.SmokeTests;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args is ["codex", "plugin", "export", "--dir", var exportDirectory])
            return ExportFixture(exportDirectory);
        if (args is ["run", "--profile", var profile])
            return TunnelLifecycleTests.Serve(profile);
        if (args is ["run", "--profile", var serializedProfile, "--mcp.max-concurrent-requests", "1"])
            return TunnelLifecycleTests.Serve(serializedProfile);
        if (args is ["run", "--profile", var dynamicProfile, "--mcp.max-concurrent-requests", "1",
            "--health.listen-addr", "127.0.0.1:0", "--health.url-file", var healthFile])
            return TunnelLifecycleTests.Serve(dynamicProfile, healthFile);
        if (args is ["run", "--profile", var plainProfile,
            "--health.listen-addr", "127.0.0.1:0", "--health.url-file", var plainFile])
            return TunnelLifecycleTests.Serve(plainProfile, plainFile);
        if (args is ["doctor", "--profile", var doctorProfile, "--explain", "--health.listen-addr", "127.0.0.1:0"])
        {
            Console.WriteLine("Isolated doctor " + doctorProfile);
            return 0;
        }
        if (args is ["doctor", ..]) return 2;
        if (args is ["--bridge-conflicts"])
        {
            BridgeConflictTests.Run().GetAwaiter().GetResult();
            return 0;
        }
        if (args is ["--files-tunnel"])
        {
            LocalFilesTunnelTests.Run();
            return 0;
        }
        if (args is ["run", ..])
        {
            Console.Error.WriteLine("Unsupported fixture tunnel arguments.");
            return 2;
        }
        if (args is ["--tunnel-lifecycle"])
        {
            TunnelLifecycleTests.Run();
            return 0;
        }
        if (args is ["--helper-package", var package])
        {
            HelperLifecycleTests.Run(package).GetAwaiter().GetResult();
            return 0;
        }
        if (args is ["--adapter-upgrade", var previousRelease, var candidateRelease, var upgradePython])
        {
            GodotAdapterGuardTests.RunUpgrade(previousRelease, candidateRelease, upgradePython);
            return 0;
        }
        if (args is ["--adapter-guard", var python])
        {
            GodotAdapterGuardTests.Run(python);
            return 0;
        }
        if (args is ["--upgrade-fixture", var previous, var candidate])
        {
            ReleaseUpgradeTests.Run(previous, candidate).GetAwaiter().GetResult();
            return 0;
        }
        if (args is ["--update-discovery", var previousAssembly, var expectedTag])
        {
            UpdateDiscoveryTests.Run(previousAssembly, expectedTag).GetAwaiter().GetResult();
            return 0;
        }
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (args is ["--replay-logs", var firstLog, var secondLog])
        {
            LogReplayDiagnostics.Run([firstLog, secondLog]);
            return 0;
        }
        try
        {
            using var watchdog = new System.Threading.Timer(_ =>
            {
                Console.Error.WriteLine("FAIL: UI regression timed out after 60 seconds.");
                Environment.Exit(1);
            }, null, TimeSpan.FromSeconds(60), Timeout.InfiniteTimeSpan);
            if (args is ["--reaper-link"])
            {
                // Explicit local opt-in only. Never invoked by normal or hosted smoke runs.
                var temp = Reaper.OfficePreview.Isolate();
                try
                {
                    using var review = Reaper.OfficePreview.Create();
                    review.Show();
                    Pump();
                    ReaperOfficeTests.Diagnose(review);
                    return 0;
                }
                finally { temp.Delete(true); }
            }
            if (args is ["--reaper"])
            {
                var temp = Reaper.OfficePreview.Isolate();
                using var review = new MainForm(officeReview: true);
                UiPass.Apply(review);
                UiAcceptancePass.Apply(review);
                review.Show();
                Pump();
                WorkspaceHeaderTests.Run(review);
                ReaperOfficeTests.Run(review);
                review.RequestExit();
                temp.Delete(true);
                return 0;
            }
            TestConnections();
            ReconnectTests.Run();
            GodotRecoveryTests.Run();
            TrayIdentityTests.Run();
            TestUpdater();
            PackageRetirementTests.Run();
            TunnelLifecycleTests.Run();
            LocalFilesTunnelTests.Run();
            TestPluginInstaller(args.Length == 2 && args[0] == "--plugin-client" ? args[1] : null);
            // A hosted CI runner has no workstation Godot project/configuration.
            var fixture = Path.Combine(AppContext.BaseDirectory, "smoke-fixture-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(fixture);
            File.WriteAllText(Path.Combine(fixture, "project.godot"), "[application]\nconfig/name=\"Hub smoke tests\"\n");
            Environment.SetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG", Path.Combine(fixture, "godot.json"));
            BlenderSettingsStore.ConfigPath = Path.Combine(fixture, "blender.json");
            BlenderSettingsStore.Save(BlenderSettings.Default with { AutoLaunchBlender = false });
            Environment.SetEnvironmentVariable("CONSTANTINE_FILES_CONFIG", Path.Combine(fixture, "files.json"));
            Environment.SetEnvironmentVariable("CONSTANTINE_HELPER_SETTINGS", Path.Combine(fixture, "helper.json"));
            Environment.SetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_DIR", fixture);
            Environment.SetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_FILE", null);
            GodotSettingsStore.Save(new GodotSettings(fixture, "smoke-godot", "tunnel_smoke", 8082,
                "127.0.0.1", 6262, "127.0.0.1", 6263, null, fixture, false));
            ClaudiusTests.Run(fixture);
            TestCanonicalKnowledge(fixture);
            GodotProjectTests.Run(fixture);
            WorkspaceFeaturesTests.FileHandling(fixture);
            LocalFilesRecoveryTests.Run(fixture);
            GodotStartupTests.Run(fixture);
            LogViewTests.Run();
            Console.WriteLine("Constructing UI");
            using var form = new MainForm(enableTray: false);
            UiPass.Apply(form);
            UiAcceptancePass.Apply(form);
            Console.WriteLine("Showing UI");
            form.Show();
            Pump();
            WorkspaceHeaderTests.Run(form);
            ReaperOfficeTests.Run(form);
            GodotRecoveryTests.Ui(form);
            WorkspaceFeaturesTests.WindowBehavior(form);
            WorkspaceFeaturesTests.PreviewExit();
            WorkspaceFeaturesTests.Dashboard(form);
            ClaudiusTests.Ui(form);
            WorkspaceFeaturesTests.FileWindow(form, fixture);
            Check(Descendants<Label>(form).Any(l => l.Text == "MCP CONNECTIONS"), "semantic connection card present");
            Check(!Descendants<Label>(form).Any(l => l.Text == "Needs attention"), "inactive bridges do not show generic program error");
            var shortcuts = Descendants<Button>(form).Where(b => b.Text is "Skills" or "Contracts").ToArray();
            Check(shortcuts.Length == 2 && shortcuts.All(b => b.Visible && b.Tag is null && b.ContextMenuStrip is null),
                "two visible direct canonical actions with no legacy proxy or menu");
            var originalSize = form.Size;
            form.Size = form.MinimumSize;
            Pump();
            Check(shortcuts.All(b => b.Right <= b.Parent!.ClientSize.Width && b.Bottom <= b.Parent.ClientSize.Height),
                "compact canonical buttons fit the minimum window size: " + string.Join("; ", shortcuts.Select(b =>
                    $"{b.Text} {b.Bounds} in {b.Parent!.ClientSize}, DPI {form.DeviceDpi}, window {form.Size}")));
            form.Size = originalSize;
            Pump();

            var starts = Descendants<Button>(form).Where(b => b.Text == "Start").ToArray();
            var legacy = starts.Where(b => b.Tag is EventHandler).ToArray();
            var headers = starts.Where(b => b.Tag is null).ToArray();
            Check(legacy.Length == 4 && headers.Length == 4, "four adapter Start actions including Claudius");
            for (var i = 0; i < headers.Length; i++)
            {
                var calls = 0;
                legacy[i].Tag = new EventHandler((_, _) => calls++);
                Check(!legacy[i].Visible, "legacy Start hidden");
                headers[i].PerformClick();
                Check(calls == 1, "collapsed Start dispatches once");
                var toggle = headers[i].Parent!.Controls.OfType<Button>().Single(b => b.Text is "⌄" or "⌃");
                toggle.PerformClick();
                Pump();
                var actions = (FlowLayoutPanel)legacy[i].Parent!;
                Check(actions.Controls.OfType<Button>().Where(b => b.Visible)
                    .All(b => b.Bottom <= actions.ClientSize.Height), "expanded actions are not clipped");
                headers[i].PerformClick();
                Check(calls == 2, "expanded Start dispatches once");
                toggle.PerformClick();
                Pump();
            }
            HelperUiTests.Run(form);
            foreach (var action in Descendants<Button>(form).Where(b => b.Text is "Stop" or "Restart" && !b.Name.StartsWith("rail-")))
            {
                var calls = 0;
                action.Tag = new EventHandler((_, _) => calls++);
                MainForm.InvokeButtonAction(action);
                Check(calls == 1, action.Text + " still dispatches once");
            }

            foreach (var id in new[] { "local-files", "blender", "godot" })
                form.UpdateTunnelActions(id, AdapterState.External);
            var protectedActions = Descendants<Button>(form).Where(b => b.Text is "Stop" or "Restart" && !b.Name.StartsWith("rail-") &&
                !b.Name.StartsWith("claudius-")).ToArray();
            Check(protectedActions.Length == 6 && protectedActions.All(b => !b.Enabled), "external tunnels disable Stop/Restart in all adapter cards");
            Check(Descendants<Button>(form).Where(b => b.Name is "claudius-stop" or "claudius-restart").Count(b => b.Enabled) == 2,
                "Claudius channel controls stay independent of external Jarvis tunnels");
            Check(Descendants<Label>(form).Count(l => l.Tag is string hint && hint == ExternalTunnelControlException.Guidance) == 3,
                "each external tunnel has launcher/restart guidance");
            foreach (var action in protectedActions)
            {
                action.Tag = new EventHandler((_, _) => throw new Exception("Protected control dispatched."));
                MainForm.InvokeButtonAction(action);
            }
            foreach (var id in new[] { "local-files", "blender", "godot" })
                form.UpdateTunnelActions(id, AdapterState.Running);
            Check(protectedActions.All(b => b.Enabled), "Hub-owned tunnel controls re-enable after ownership changes");
            form.RunAdapterActionQuietAsync("Restart Blender MCP", _ => Task.FromException(new ExternalTunnelControlException("Blender MCP"))).GetAwaiter().GetResult();
            Check(form.Connections.Title != "Service error", "expected external-control restriction does not become global service error");
            form.RunAdapterActionQuietAsync("Restart Blender MCP", _ => Task.FromException(new IOException("Test actual failure"))).GetAwaiter().GetResult();
            Check(form.Connections.Title == "Service error", "actual restart failures still become service errors");
            form.RunAdapterActionQuietAsync("Restart Blender MCP", _ => Task.FromException(new ExternalTunnelControlException("Blender MCP"))).GetAwaiter().GetResult();
            Check(form.Connections.Title != "Service error", "expected restriction clears the stale operation failure");

            var settings = Descendants<Button>(form).Single(b => b.Text == "Settings" && b.ContextMenuStrip is not null);
            var menu = settings.ContextMenuStrip!;
            var allowlist = Descendants<Button>(form).Single(b => b.Text == "Allowlist");
            var selected = 0;
            allowlist.Tag = new EventHandler((_, _) => selected++);
            for (var i = 0; i < 15; i++)
            {
                settings.PerformClick();
                Pump();
                Check(menu.Visible, "Settings menu opens");
                menu.Close();
                Pump();
                Check(!menu.IsDisposed && form.Visible, "closing Settings preserves menu and form");
            }
            settings.PerformClick();
            Pump();
            ((ToolStripMenuItem)menu.Items[0]).PerformClick();
            menu.Close();
            Pump();
            Check(selected == 1, "Settings allowlist action works in collapsed card after rename");

            var localInstall = Descendants<Button>(form).Single(b => b.Text == "Install Plugin" &&
                b.FindForm() == form && !HasGodotTitle(b));
            Check(localInstall.Tag is EventHandler, "Local Files install button is wired");
            var dispatched = 0;
            localInstall.Tag = new EventHandler((_, _) => dispatched++);
            MainForm.InvokeButtonAction(localInstall);
            Check(dispatched == 1, "plugin install action dispatches");
            form.RequestExit();
            Pump();
            Check(menu.IsDisposed, "Settings menu disposed with owner");
            Console.WriteLine("PASS: all UI regressions");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex);
            return 1;
        }
    }

    private static void TestUpdater()
    {
        var fixture = Path.Combine(Path.GetTempPath(), "hub-updater-test-" + Guid.NewGuid().ToString("N"));
        var source = Path.Combine(fixture, "source");
        var target = Path.Combine(fixture, "target");
        var backup = Path.Combine(fixture, "backup");
        var log = Path.Combine(fixture, "updater.log");
        Directory.CreateDirectory(source);
        Directory.CreateDirectory(target);
        var replaced = new List<string>();
        var created = new List<string>();
        var shortWait = TimeSpan.FromMilliseconds(150);
        try
        {
            foreach (var name in new[] { "a.deps.json", "z.dll" })
            {
                File.WriteAllText(Path.Combine(source, name), "new " + name);
                File.WriteAllText(Path.Combine(target, name), "old " + name);
            }
            File.WriteAllText(Path.Combine(source, "new.txt"), "new file");
            var lockedPath = Path.Combine(target, "z.dll");
            using (var locked = new FileStream(lockedPath, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                try { HubUpdater.ApplyFiles(source, target, backup, replaced, created, shortWait); throw new Exception("Locked update unexpectedly succeeded."); }
                catch (IOException ex) { Check(ex.Message.Contains(lockedPath), "lock error identifies the installation file"); }
                Check(replaced.Count == 0 && created.Count == 0 && !File.Exists(Path.Combine(target, "new.txt")),
                    "locked preflight changes no installation files or rollback journal");
                Check(File.ReadAllText(Path.Combine(target, "a.deps.json")) == "old a.deps.json", "earlier dependency file remains unchanged");
                try { UpdateFiles.Replace(Path.Combine(source, "z.dll"), lockedPath, Path.Combine(backup, "z.dll"), shortWait); throw new Exception("Locked replacement unexpectedly succeeded."); }
                catch (IOException) { }
                Check(File.ReadAllText(lockedPath) == "old z.dll", "failed atomic replacement does not truncate the original");
                Check(!Directory.GetFiles(target, "*.tmp").Any(), "failed replacement removes its temporary file");
            }
            var transient = new FileStream(lockedPath, FileMode.Open, FileAccess.Read, FileShare.Read);
            var release = Task.Run(async () => { await Task.Delay(250); transient.Dispose(); });
            try { HubUpdater.ApplyFiles(source, target, backup, replaced, created, TimeSpan.FromSeconds(3)); }
            finally { transient.Dispose(); release.GetAwaiter().GetResult(); }
            Check(replaced.Count == 2 && created.SequenceEqual(new[] { "new.txt" }), "successful replacements alone are journaled");
            Check(File.ReadAllText(lockedPath) == "new z.dll" && File.ReadAllText(Path.Combine(backup, "z.dll")) == "old z.dll",
                "transient lock is retried and original bytes backed up");
            using (var locked = new FileStream(lockedPath, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                Check(!HubUpdater.RestoreBackup(target, backup, replaced, created, log, shortWait), "partial rollback reports failure");
                Check(File.ReadAllText(Path.Combine(target, "a.deps.json")) == "old a.deps.json" && !File.Exists(Path.Combine(target, "new.txt")),
                    "rollback continues restoring other files after a locked file");
                Check(File.ReadAllText(log).Contains("z.dll") && File.ReadAllText(log).Contains(backup), "partial rollback logs failed file and retained backup");
            }
            Check(HubUpdater.RestoreBackup(target, backup, replaced, created, log, shortWait) && File.ReadAllText(lockedPath) == "old z.dll",
                "rollback completes after lock release");
            var notice = HubUpdater.FailureNotice("0.2.6", "0.2.8", "File is still in use: " + lockedPath, false, false, log);
            Check(notice.Contains(lockedPath) && notice.Contains(log) && notice.Contains("files were not changed"), "failure notice explains reason and unchanged installation");
            Check(HubUpdater.FailureNotice("a", "b", "failure", false, true, log).Contains("Rollback is incomplete"), "incomplete rollback is never claimed as successful");
            Console.WriteLine("PASS: updater locks, atomic replacement, rollback continuation and failure notice");
        }
        finally { Directory.Delete(fixture, recursive: true); }
    }

    private static void TestCanonicalKnowledge(string fixture)
    {
        var root = Path.Combine(fixture, "canonical sources");
        Directory.CreateDirectory(Path.Combine(root, "skills"));
        Directory.CreateDirectory(Path.Combine(root, "docs"));
        Directory.CreateDirectory(Path.Combine(root, ".tooling"));
        File.WriteAllText(Path.Combine(root, "manifest.json"), "{}");
        File.WriteAllText(Path.Combine(root, "docs", "contracts.md"), "Contracts test fixture");
        File.WriteAllText(Path.Combine(root, "docs", "foundation.md"), "Foundation test fixture");
        File.WriteAllText(Path.Combine(root, ".tooling", "contracts.json"), "{}");
        var blenderProject = Path.Combine(fixture, "blender fixture");
        Directory.CreateDirectory(Path.Combine(blenderProject, "mcp-server"));
        Directory.CreateDirectory(Path.Combine(blenderProject, ".tooling"));
        File.WriteAllText(Path.Combine(blenderProject, ".tooling", "config.json"), "{\"tools_root\":\"../canonical sources\"}");
        var wrapper = Path.Combine(blenderProject, "mcp-server", "run.cmd");
        File.WriteAllText(wrapper, "@echo off");
        File.WriteAllText(Path.Combine(fixture, "canonical-blender.yaml"),
            $"tunnel_id: tunnel_fixture\ncommand: {wrapper}\nlisten_addr: 127.0.0.1:8081\n");
        var settings = GodotSettingsStore.Load() with { ToolsCRoot = root };
        var originalConfig = File.ReadAllText(GodotSettingsStore.ConfigPath);
        try
        {
            var document = System.Text.Json.Nodes.JsonNode.Parse(originalConfig)!;
            document["project_root"] = Path.Combine(fixture, "removed Godot project");
            document["tools_c_root"] = root;
            File.WriteAllText(GodotSettingsStore.ConfigPath, document.ToJsonString());
            Check(GodotSettingsStore.LoadToolsCRoot() == root,
                "canonical navigation reads the same config independently of a missing Godot project");
        }
        finally { File.WriteAllText(GodotSettingsStore.ConfigPath, originalConfig); }
        var previousOverride = Environment.GetEnvironmentVariable("TOOLS_C_ROOT");
        Environment.SetEnvironmentVariable("TOOLS_C_ROOT", null);
        try
        {
            Check(CanonicalKnowledge.ResolveFolder(true, "canonical-blender", settings.ToolsCRoot) == Path.Combine(root, "skills"),
                "Skills resolves configured canonical directory including relative paths and spaces");
            Check(CanonicalKnowledge.ResolveFolder(false, "canonical-blender", settings.ToolsCRoot) == root,
                "Contracts opens common canonical root for docs and declarative source");
            ExpectCanonicalFailure(() => CanonicalKnowledge.ResolveFolder(true, "canonical-blender",
                Path.Combine(root, "missing")));
            Directory.Move(Path.Combine(root, "skills"), Path.Combine(root, "skills-missing"));
            ExpectCanonicalFailure(() => CanonicalKnowledge.ResolveFolder(true, "canonical-blender", settings.ToolsCRoot));
            Directory.Move(Path.Combine(root, "skills-missing"), Path.Combine(root, "skills"));
            File.Move(Path.Combine(root, ".tooling", "contracts.json"), Path.Combine(root, ".tooling", "missing.json"));
            ExpectCanonicalFailure(() => CanonicalKnowledge.ResolveFolder(false, "canonical-blender", settings.ToolsCRoot));
            File.Move(Path.Combine(root, ".tooling", "missing.json"), Path.Combine(root, ".tooling", "contracts.json"));
            var alternate = Path.Combine(fixture, "alternate Tools_C");
            Directory.CreateDirectory(alternate);
            Directory.CreateDirectory(Path.Combine(alternate, "skills"));
            File.WriteAllText(Path.Combine(alternate, "manifest.json"), "{}");
            Environment.SetEnvironmentVariable("TOOLS_C_ROOT", alternate);
            ExpectCanonicalFailure(() => CanonicalKnowledge.ResolveFolder(true, "canonical-blender", settings.ToolsCRoot));
            Check(CanonicalKnowledge.ResolveFolder(true, "canonical-blender", alternate) ==
                Path.Combine(alternate, "skills"), "same Blender environment override and Godot configuration resolve relocated root");
        }
        finally { Environment.SetEnvironmentVariable("TOOLS_C_ROOT", previousOverride); }
    }

    private static void ExpectCanonicalFailure(Action action)
    {
        try { action(); }
        catch (Exception ex) when (ex is IOException or InvalidDataException)
        {
            Console.WriteLine("PASS: unavailable or conflicting canonical source fails explicitly: " + ex.Message);
            return;
        }
        throw new InvalidOperationException("Expected canonical resolution failure.");
    }

    private static void TestConnections()
    {
        ServiceConnection[] services = [new("Local Files", AdapterState.External),
            new("Blender", AdapterState.Stopped, false), new("Godot editor", AdapterState.Stopped, false)];
        var overview = ConnectionOverview.Build(services);
        Check(overview.Title == "Bridges offline" && overview.Tone == ConnectionTone.Pending &&
            overview.Detail.Contains("Blender") && overview.Detail.Contains("Godot editor"),
            "ready Local Files with inactive engine bridges is informational and names both bridges");
        var allStopped = services.Select(s => s with { Tunnel = AdapterState.Stopped }).ToArray();
        Check(ConnectionOverview.Build(allStopped).Title == "Tunnels stopped", "intentionally stopped tunnels are not errors");
        Check(ConnectionOverview.Build(services.Select(s => s with { Tunnel = AdapterState.Running, BridgeConnected = true }).ToArray())
            .Tone == ConnectionTone.Ready, "connected bridges and tunnels are ready");
        Check(ConnectionOverview.Build([new("Local Files", AdapterState.Degraded)]).Tone == ConnectionTone.Error,
            "occupied or failed tunnel remains a real error");
        Check(ConnectionOverview.Build(services, new Dictionary<string, string> { ["Install Tunnel MCP plugin"] = "export failed" })
            .Detail.Contains("Install Tunnel MCP plugin"), "action failure names the failed operation");
        Check(ConnectionOverview.Build([new("Godot editor", AdapterState.Stopped, false, "Plugin missing")])
            .Title == "Setup required", "missing configuration has a separate status");
    }

    private static void TestPluginInstaller(string? realClient)
    {
        var executable = Path.GetFullPath(realClient ?? Environment.ProcessPath!);
        var home = Path.Combine(AppContext.BaseDirectory, "plugin-fixture-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(home);
        var config = Path.Combine(home, "config.toml");
        const string original = "# keep workstation settings\nmodel = \"keep-model\"\n" +
            "[plugins.\"other@debug\"]\nenabled = false\n" +
            "[plugins.\"tunnel-mcp@debug\"]\nenabled = false # preserve comment\ncustom = \"keep-option\"\n" +
            "[plugins.\"tunnel-mcp@debug\".permissions]\nnetwork = false\n";
        File.WriteAllText(config, original);
        var target = Path.Combine(home, "plugins", "cache", "debug", "tunnel-mcp", "local");
        Directory.CreateDirectory(target);
        File.WriteAllText(Path.Combine(target, "previous.txt"), "old installation");
        for (var attempt = 0; attempt < 2; attempt++)
        {
            TunnelPluginInstaller.InstallAsync(executable, home).GetAwaiter().GetResult();
            Check(File.ReadAllText(Path.Combine(target, ".tunnel-client-bin")).Trim() == executable,
                "Windows installer writes executable hint on attempt " + (attempt + 1));
            var text = File.ReadAllText(config);
            var model = Toml.ToModel(text);
            var plugins = (TomlTable)model["plugins"];
            var plugin = (TomlTable)plugins["tunnel-mcp@debug"];
            Check((bool)plugin["enabled"] && (string)plugin["custom"] == "keep-option" &&
                !(bool)((TomlTable)plugin["permissions"])["network"] &&
                !(bool)((TomlTable)plugins["other@debug"])["enabled"] &&
                (string)model["model"] == "keep-model" && text.Contains("keep workstation settings"),
                "install enables plugin and preserves unrelated settings, plugin options and permissions");
        }
        File.WriteAllText(Path.Combine(target, "previous.txt"), "keep installed plugin");
        var before = File.ReadAllText(config);
        if (realClient is null)
        {
            Environment.SetEnvironmentVariable("HUB_SMOKE_EXPORT_FAILURE", "1");
            try { ExpectInstallFailure(executable, home); }
            finally { Environment.SetEnvironmentVariable("HUB_SMOKE_EXPORT_FAILURE", null); }
            Check(File.ReadAllText(config) == before && File.Exists(Path.Combine(target, "previous.txt")),
                "unrelated export failure is not suppressed and preserves previous install");
        }
        // A blocked settings replacement must roll back the plugin directory too.
        using (var locked = File.Open(config, FileMode.Open, FileAccess.Read, FileShare.Read))
            ExpectInstallFailure(executable, home);
        Check(File.ReadAllText(config) == before && File.Exists(Path.Combine(target, "previous.txt")),
            "settings write failure restores previous plugin and leaves config untouched");
        File.WriteAllText(config, "invalid = [");
        ExpectInstallFailure(executable, home);
        Check(File.ReadAllText(config) == "invalid = [" && File.Exists(Path.Combine(target, "previous.txt")),
            "invalid TOML is reported without replacing existing files");
        Directory.Delete(home, recursive: true);
    }

    private static void ExpectInstallFailure(string executable, string home)
    {
        try { TunnelPluginInstaller.InstallAsync(executable, home).GetAwaiter().GetResult(); }
        catch { return; }
        throw new InvalidOperationException("Expected plugin installation failure.");
    }

    private static int ExportFixture(string directory)
    {
        if (Environment.GetEnvironmentVariable("HUB_SMOKE_EXPORT_FAILURE") == "1")
        {
            Console.Error.WriteLine("A different export error");
            return 2;
        }
        Directory.CreateDirectory(Path.Combine(directory, ".codex-plugin"));
        Directory.CreateDirectory(Path.Combine(directory, "mcp"));
        File.WriteAllText(Path.Combine(directory, ".codex-plugin", "plugin.json"), "{\"name\":\"tunnel-mcp\"}");
        File.WriteAllText(Path.Combine(directory, ".mcp.json"), "{\"mcpServers\":{\"tunnelMcp\":{}}}");
        File.WriteAllText(Path.Combine(directory, "mcp", "server.cjs"), "// Export test fixture");
        Console.Error.WriteLine("tunnel-client binary is not executable: " + Environment.ProcessPath);
        return 1;
    }

    private static bool HasGodotTitle(Control control)
    {
        for (var parent = control.Parent; parent is not null; parent = parent.Parent)
        {
            if (parent is not Panel) continue;
            var title = Descendants<Label>(parent).FirstOrDefault(l => l.Text is "GODOT MCP" or "LOCAL FILES MCP");
            if (title is not null) return title.Text == "GODOT MCP";
        }
        return false;
    }

    private static IEnumerable<T> Descendants<T>(Control root) where T : Control
    {
        foreach (Control child in root.Controls)
        {
            if (child is T match) yield return match;
            foreach (var nested in Descendants<T>(child)) yield return nested;
        }
    }

    private static void Pump()
    {
        var timer = Stopwatch.StartNew();
        while (timer.ElapsedMilliseconds < 80)
        {
            Application.DoEvents();
            Thread.Sleep(5);
        }
    }

    private static void Check(bool condition, string description)
    {
        if (!condition) throw new InvalidOperationException("FAIL: " + description);
        Console.WriteLine("PASS: " + description);
    }
}
