using System.Diagnostics;

namespace ConstantineHub.Updater;

internal enum AdapterVerdict { Verified, Regression, NotVerifiable }

internal sealed record AdapterCheck(AdapterVerdict Verdict, int? ExitCode, string Detail);

// Guards the delivered Godot MCP adapter. The 0.7.1 release rebuilt from Git and
// silently replaced a newer local adapter with the old three-skill copy; this check
// runs the adapter's own verify_install.py against the installed copy, locally,
// without network, Git or a test checkout. Only a detected adapter regression
// (exit 1) fails the update; an unconfigured machine or a broken Tools_C is logged.
internal static class GodotAdapterGuard
{
    internal static readonly string AdapterRelative = Path.Combine("adapters", "godot-mcp");
    private const string Script = "verify_install.py";
    private static readonly TimeSpan Timeout = TimeSpan.FromSeconds(60);

    internal static bool IsGuarded(string installRoot) =>
        File.Exists(Path.Combine(installRoot, AdapterRelative, Script));

    internal static AdapterCheck Check(string installRoot, bool wasGuarded, string? pythonOverride = null)
    {
        var adapter = Path.Combine(installRoot, AdapterRelative);
        if (!Directory.Exists(adapter))
            return wasGuarded
                ? new(AdapterVerdict.Regression, null, "Godot adapter directory is missing after the update.")
                : new(AdapterVerdict.NotVerifiable, null, "No Godot adapter in this installation.");
        var script = Path.Combine(adapter, Script);
        if (!File.Exists(script))
            return wasGuarded
                ? new(AdapterVerdict.Regression, null, "The update removed verify_install.py: the delivered Godot adapter is older than the installed one.")
                : new(AdapterVerdict.NotVerifiable, null, "The delivered Godot adapter has no installed-copy check.");
        var python = pythonOverride ?? Path.Combine(adapter, ".venv", "Scripts", "python.exe");
        if (pythonOverride is null && !File.Exists(python))
            return new(AdapterVerdict.NotVerifiable, null, "Godot adapter .venv is not created yet; the installed-copy check is deferred (run verify_install.py once the adapter has started).");

        var start = new ProcessStartInfo
        {
            FileName = python,
            WorkingDirectory = adapter,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        foreach (var argument in new[] { "-I", "-B", "-X", "utf8", script }) start.ArgumentList.Add(argument);
        start.StandardOutputEncoding = System.Text.Encoding.UTF8;
        start.StandardErrorEncoding = System.Text.Encoding.UTF8;
        try
        {
            using var process = Process.Start(start) ?? throw new InvalidOperationException("Python did not start.");
            var output = process.StandardOutput.ReadToEndAsync();
            var error = process.StandardError.ReadToEndAsync();
            if (!process.WaitForExit(Timeout))
            {
                try { process.Kill(entireProcessTree: true); } catch { }
                return new(AdapterVerdict.NotVerifiable, null, "verify_install.py timed out.");
            }
            var detail = Summarize(output.GetAwaiter().GetResult(), error.GetAwaiter().GetResult());
            return process.ExitCode switch
            {
                0 => new(AdapterVerdict.Verified, 0, detail),
                1 => new(AdapterVerdict.Regression, 1, detail),
                _ => new(AdapterVerdict.NotVerifiable, process.ExitCode, detail),
            };
        }
        catch (Exception ex) when (ex is System.ComponentModel.Win32Exception or InvalidOperationException or IOException)
        {
            return new(AdapterVerdict.NotVerifiable, null, "verify_install.py could not run: " + ex.Message);
        }
    }

    private static string Summarize(string stdout, string stderr)
    {
        var text = (stdout + "\n" + stderr).Trim();
        return text.Length <= 4000 ? text : text[..4000] + " ...";
    }
}
