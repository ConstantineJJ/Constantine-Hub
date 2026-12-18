namespace ConstantineHub.Reaper;

// Use the actual dashboard while preventing any live adapter operations.
internal static class OfficePreview
{
    // Called only by the dedicated preview process, before any adapter is constructed.
    internal static DirectoryInfo Isolate()
    {
        var dir = Directory.CreateTempSubdirectory("conhub-reaper-review-");
        Adapters.Blender.BlenderSettingsStore.ConfigPath = Path.Combine(dir.FullName, "blender.json");
        Adapters.Blender.BlenderSettingsStore.Save(Adapters.Blender.BlenderSettings.Default with { AutoLaunchBlender = false });
        Environment.SetEnvironmentVariable("CONSTANTINE_GODOT_MCP_CONFIG", Path.Combine(dir.FullName, "godot.json"));
        Environment.SetEnvironmentVariable("CONSTANTINE_FILES_CONFIG", Path.Combine(dir.FullName, "files.json"));
        Environment.SetEnvironmentVariable("CONSTANTINE_HELPER_SETTINGS", Path.Combine(dir.FullName, "helper.json"));
        Environment.SetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_DIR", dir.FullName);
        Environment.SetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_FILE", null);
        return dir;
    }

    internal static MainForm Create()
    {
        var preview = new MainForm(enableTray: false, closeToTray: false, officeReview: true);
        UiPass.Apply(preview);
        UiAcceptancePass.Apply(preview);
        DisableServices(preview);
        return preview;
    }

    private static void DisableServices(Control root)
    {
        foreach (Control child in root.Controls)
        {
            if (child is OfficePage || child.Name is "HideReaper" or "StopReaper") continue;
            if (child is Button or ComboBox or CheckBox or LinkLabel) child.Enabled = false;
            if (child.ContextMenuStrip != null) child.ContextMenuStrip = null;
            DisableServices(child);
        }
    }
}
