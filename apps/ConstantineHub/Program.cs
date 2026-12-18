namespace ConstantineHub;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) => Core.ErrorReporter.Show(e.Exception, "ConHub. — unexpected error");
        AppDomain.CurrentDomain.UnhandledException += (_, e) =>
            Core.ErrorReporter.Show(e.ExceptionObject as Exception ?? new Exception(e.ExceptionObject?.ToString()),
                "ConHub. — fatal error");
        try
        {
            Run(args);
        }
        catch (Exception ex)
        {
            Core.ErrorReporter.Show(ex, "ConHub. — startup or application error");
            Environment.ExitCode = 1;
        }
    }

    private static void Run(string[] args)
    {
        if (args is ["--reaper-preview"])
        {
            ApplicationConfiguration.Initialize();
            var temp = Reaper.OfficePreview.Isolate();
            try
            {
                using var preview = Reaper.OfficePreview.Create();
                Application.Run(preview);
            }
            finally
            {
                try { temp.Delete(true); }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
            }
            return;
        }
        Core.TrayIdentity.Initialize();
        ApplicationConfiguration.Initialize();

        var options = ParseArgs(args);
        using var instance = options.ContainsKey("isolated-instance") ? null : new Core.HubInstance();
        if (instance?.ActivateExisting() == true) return;
        var enableTray = Core.TrayIdentity.ShouldEnableTray(options);
        using var form = new MainForm(enableTray: enableTray, closeToTray: enableTray);
        instance?.Listen(form);
        UiPass.Apply(form);
        UiAcceptancePass.Apply(form);
        form.Shown += (_, _) =>
        {
            if (options.TryGetValue("update-ok-file", out var marker) && !string.IsNullOrWhiteSpace(marker))
            {
                try
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(marker))!);
                    File.WriteAllText(marker, DateTimeOffset.Now.ToString("O"));
                }
                catch
                {
                    // The updater will time out and rollback if the startup marker cannot be written.
                }
            }

            if (options.TryGetValue("updated-from", out var from) &&
                options.TryGetValue("updated-to", out var to))
            {
                MessageBox.Show(
                    form,
                    $"ConHub. updated successfully: {from} → {to}",
                    "Update complete",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
            }

            if (options.TryGetValue("rollback-notice", out var rollback))
            {
                MessageBox.Show(
                    form,
                    rollback,
                    "Update not installed",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning);
            }
        };

        Application.Run(form);
    }

    private static Dictionary<string, string> ParseArgs(string[] args)
    {
        var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (var i = 0; i < args.Length; i++)
        {
            if (!args[i].StartsWith("--", StringComparison.Ordinal))
                continue;

            var key = args[i][2..];
            var value = i + 1 < args.Length && !args[i + 1].StartsWith("--", StringComparison.Ordinal)
                ? args[++i]
                : "true";
            result[key] = value;
        }
        return result;
    }
}
