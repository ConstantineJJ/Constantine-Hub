using ConstantineHub.Adapters.Godot;
using ConstantineHub.Updater;
using HubUpdaterProgram = ConstantineHub.Updater.Program;

namespace ConstantineHub.SmokeTests;

// C4: the updater must detect a delivered Godot adapter that is older than the
// installed one (the 0.7.1 regression) and restore the previous files.
internal static class GodotAdapterGuardTests
{
    internal static void Run(string python)
    {
        var source = GodotSettingsStore.RepositoryAdapterRoot;
        var fixture = Path.Combine(Path.GetTempPath(), "hub-adapter-guard-" + Guid.NewGuid().ToString("N"));
        var previousConfig = Environment.GetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG");
        var previousToolsC = Environment.GetEnvironmentVariable("TOOLS_C_ROOT");
        try
        {
            var current = Path.Combine(fixture, "current", GodotAdapterGuard.AdapterRelative);
            CopyAdapter(source, current);
            var currentRoot = Path.Combine(fixture, "current");
            Check(GodotAdapterGuard.IsGuarded(currentRoot), "bundled adapter ships verify_install.py");
            Environment.SetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG", Path.Combine(fixture, "absent.json"));
            Environment.SetEnvironmentVariable("TOOLS_C_ROOT", null);
            var ok = GodotAdapterGuard.Check(currentRoot, wasGuarded: true, pythonOverride: python);
            Check(ok.Verdict == AdapterVerdict.NotVerifiable && ok.ExitCode == 3,
                $"current adapter passes its own checks; unconfigured Tools_C is reported apart from a rollback ({ok.Verdict}, {ok.ExitCode})");

            // Payload that carries the old 0.7.1 adapter code (no capability markers).
            var payload = Path.Combine(fixture, "payload");
            var payloadAdapter = Path.Combine(payload, GodotAdapterGuard.AdapterRelative);
            CopyAdapter(source, payloadAdapter);
            File.WriteAllText(Path.Combine(payloadAdapter, "src", "godot_mcp", "__init__.py"), "__all__ = []\n");
            var target = Path.Combine(fixture, "installation");
            CopyAdapter(source, Path.Combine(target, GodotAdapterGuard.AdapterRelative));
            var before = File.ReadAllText(Path.Combine(target, GodotAdapterGuard.AdapterRelative, "src", "godot_mcp", "__init__.py"));
            var guarded = GodotAdapterGuard.IsGuarded(target);
            var backup = Path.Combine(fixture, "backup");
            var replaced = new List<string>(); var created = new List<string>();
            HubUpdaterProgram.ApplyFiles(payload, target, backup, replaced, created, TimeSpan.FromSeconds(3));
            var stale = GodotAdapterGuard.Check(target, guarded, pythonOverride: python);
            Check(stale.Verdict == AdapterVerdict.Regression && stale.Detail.Contains("features", StringComparison.Ordinal),
                $"old adapter code in the payload is detected as a regression ({stale.Verdict})");
            Check(HubUpdaterProgram.RestoreBackup(target, backup, replaced, created, Path.Combine(fixture, "updater.log")) &&
                  File.ReadAllText(Path.Combine(target, GodotAdapterGuard.AdapterRelative, "src", "godot_mcp", "__init__.py")) == before,
                "rollback restores the previously installed adapter");

            // Payload whose adapter predates the guard while the installation already has it.
            var unguarded = Path.Combine(fixture, "unguarded");
            CopyAdapter(source, Path.Combine(unguarded, GodotAdapterGuard.AdapterRelative));
            File.Delete(Path.Combine(unguarded, GodotAdapterGuard.AdapterRelative, "verify_install.py"));
            var removed = GodotAdapterGuard.Check(unguarded, wasGuarded: true, pythonOverride: python);
            Check(removed.Verdict == AdapterVerdict.Regression, "losing the installed-copy check itself is a regression");
            var missingVenv = GodotAdapterGuard.Check(currentRoot, wasGuarded: true);
            Check(missingVenv.Verdict == AdapterVerdict.NotVerifiable, "a not yet created adapter .venv defers the check instead of failing");
        }
        finally
        {
            Environment.SetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG", previousConfig);
            Environment.SetEnvironmentVariable("TOOLS_C_ROOT", previousToolsC);
            try { Directory.Delete(fixture, recursive: true); } catch { }
        }
    }

    // Real release replay: upgrade an installed previous release (e.g. 0.7.1) to the
    // candidate, then re-apply the previous payload over it, which is what happened when
    // the 0.7.1 release replaced a newer adapter. The guard must stop that downgrade.
    internal static void RunUpgrade(string previous, string candidate, string python)
    {
        var fixture = Path.Combine(Path.GetTempPath(), "hub-adapter-upgrade-" + Guid.NewGuid().ToString("N"));
        var previousConfig = Environment.GetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG");
        try
        {
            var target = Path.Combine(fixture, "installation");
            CopyAdapter(previous, target);
            Environment.SetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG", Path.Combine(fixture, "absent.json"));
            var guardedBefore = GodotAdapterGuard.IsGuarded(target);
            Check(!guardedBefore, "previous release adapter has no installed-copy check yet");
            var replaced = new List<string>(); var created = new List<string>();
            HubUpdaterProgram.ApplyFiles(candidate, target, Path.Combine(fixture, "backup-1"), replaced, created, TimeSpan.FromSeconds(5));
            var upgraded = GodotAdapterGuard.Check(target, guardedBefore, pythonOverride: python);
            Check(upgraded.Verdict != AdapterVerdict.Regression && upgraded.ExitCode is 0 or 3,
                $"upgraded installation passes the adapter check ({upgraded.Verdict}, exit {upgraded.ExitCode})");
            var current = File.ReadAllBytes(Path.Combine(target, GodotAdapterGuard.AdapterRelative, "src", "godot_mcp", "skills_service.py"));
            replaced.Clear(); created.Clear();
            var backup = Path.Combine(fixture, "backup-2");
            HubUpdaterProgram.ApplyFiles(previous, target, backup, replaced, created, TimeSpan.FromSeconds(5));
            var downgraded = GodotAdapterGuard.Check(target, wasGuarded: true, pythonOverride: python);
            Check(downgraded.Verdict == AdapterVerdict.Regression, "re-applying the previous release adapter is detected as a regression");
            Check(HubUpdaterProgram.RestoreBackup(target, backup, replaced, created, Path.Combine(fixture, "updater.log")) &&
                  File.ReadAllBytes(Path.Combine(target, GodotAdapterGuard.AdapterRelative, "src", "godot_mcp", "skills_service.py")).SequenceEqual(current) &&
                  GodotAdapterGuard.Check(target, wasGuarded: true, pythonOverride: python).Verdict != AdapterVerdict.Regression,
                "rollback restores the current adapter and it passes again");
        }
        finally
        {
            Environment.SetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG", previousConfig);
            try { Directory.Delete(fixture, recursive: true); } catch { }
        }
    }

    private static void CopyAdapter(string source, string target)
    {
        foreach (var file in Directory.GetFiles(source, "*", SearchOption.AllDirectories))
        {
            var relative = Path.GetRelativePath(source, file);
            if (relative.Split(Path.DirectorySeparatorChar).Any(p => p is ".venv" or "__pycache__")) continue;
            var destination = Path.Combine(target, relative);
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Copy(file, destination, overwrite: true);
        }
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new Exception("FAILED: " + message);
        Console.WriteLine("PASS: " + message);
    }
}
