using ConstantineHub.Core;

namespace ConstantineHub.SmokeTests;

internal static class WorkspaceHeaderTests
{
    internal static void Run(MainForm form)
    {
        ProfileScalars(); Layout(form);
        var original = form.Size;
        form.Size = form.MinimumSize; Application.DoEvents(); Layout(form);
        var reconnect = Descendants<ReconnectButton>(form).Single();
        foreach (var state in new[] { ReconnectState.Observing, ReconnectState.Recovering, ReconnectState.Waiting })
        {
            reconnect.SetState(true, state, state == ReconnectState.Waiting ? 9 : 0);
            Application.DoEvents(); Capture(form, state.ToString());
        }
        reconnect.SetState(false, ReconnectState.Observing, 0);
        form.Size = original; Application.DoEvents();
    }

    private static void ProfileScalars()
    {
        var fixture = Path.Combine(Path.GetTempPath(), "conhub-header-yaml-" + Guid.NewGuid().ToString("N") + ".yaml");
        var oldFile = Environment.GetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_FILE");
        var relay = @"C:\Test Folder\relay.exe".Replace('\\', '/');
        var quotedRelay = '"' + relay + '"';
        try
        {
            Environment.SetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_FILE", fixture);
            foreach (var (scalar, expected) in new[] {
                (System.Text.Json.JsonSerializer.Serialize(quotedRelay, new System.Text.Json.JsonSerializerOptions {
                    Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }), quotedRelay),
                (System.Text.Json.JsonSerializer.Serialize(quotedRelay), quotedRelay),
                (System.Text.Json.JsonSerializer.Serialize(@"C:\Test Folder\relay.exe"), @"C:\Test Folder\relay.exe"),
                ("'" + relay + "'", relay), (relay, relay),
                ("'C:/Agent''s folder/relay.exe'", "C:/Agent's folder/relay.exe"),
                ("'C:/Agent#1/relay.exe'", "C:/Agent#1/relay.exe"),
                ("C:/Agent#1/relay.exe # trailing comment", "C:/Agent#1/relay.exe") })
            {
                File.WriteAllText(fixture, "tunnel_id: 'fixture_id' # retained comment\r\nchannels:\r\n  main:\r\n    command: " + scalar +
                    "\r\nhealth:\r\n  listen_addr: \"127.0.0.1:8083\" # listener\r\n");
                var profile = TunnelProfile.Load("header-fixture");
                Check(profile.McpCommand == expected && profile.TunnelId == "fixture_id" && profile.HealthPort == 8083,
                    "Tunnel profile preserves native or legacy YAML scalar: " + scalar);
            }
            foreach (var scalar in new[] { "\"unterminated", "'unterminated", "\"valid\" unexpected", "'valid' unexpected" })
            {
                File.WriteAllText(fixture, "tunnel_id: fixture\ncommand: " + scalar + "\nlisten_addr: 127.0.0.1:8083\n");
                try { TunnelProfile.Load("header-fixture"); throw new InvalidOperationException("Malformed YAML scalar accepted"); }
                catch (InvalidDataException) { Check(true, "Malformed quoted tunnel profile fails explicitly"); }
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("TUNNEL_CLIENT_PROFILE_FILE", oldFile);
            File.Delete(fixture);
        }
    }
    internal static void Layout(MainForm form)
    {
        var shell = form.Controls.OfType<TableLayoutPanel>().First(p => p.ColumnCount == 3);
        var nav = shell.GetControlFromPosition(0, 0)!;
        var top = shell.GetControlFromPosition(1, 0)!;
        var main = shell.GetControlFromPosition(1, 1)!;
        Check(Descendants<ConHubBrand>(nav).Single().Text == "ConHub.", "ConHub. appears on one line below the logo");
        Check(ConHubBrand.ConColor.ToArgb() == Color.FromArgb(252, 96, 100).ToArgb() &&
            ConHubBrand.HubColor.ToArgb() == Color.FromArgb(191, 252, 164).ToArgb(), "ConHub. brand uses exact requested colors");
        Check(!Descendants<Label>(form).Any(l => l.Text == "Dashboard"), "Dashboard label removed");
        Check(Descendants<Button>(top).Any(b => b.Text == "Home") && !Descendants<Button>(nav).Any(b => b.Text == "Home"),
            "Home navigation moved into top bar");
        Check(Descendants<ComboBox>(top).Any(p => p.Name == "GodotProjectPicker"), "Real Godot project selector moved to top bar");
        var reconnect = Descendants<ReconnectButton>(main).Single();
        Check(reconnect.Visible && reconnect.Parent is TableLayoutPanel && reconnect.Right <= reconnect.Parent.ClientSize.Width,
            "ReConnect stays visible in the collapsed Godot header");
        var logo = Descendants<PictureBox>(nav).Single(p => p.Name == "ConHubLogo");
        Check(logo.Height >= 156 * form.DeviceDpi / 96, "Logo is at least three times its previous 52px size");
        foreach (var control in Descendants<Button>(top).Cast<Control>().Concat(Descendants<ComboBox>(top)))
            Check(control.Right <= control.Parent!.ClientSize.Width && control.Bottom <= control.Parent.ClientSize.Height,
                "Top action fits: " + control.Name + " " + control.Text);
        Capture(form, "off");
    }

    private static void Capture(MainForm form, string state)
    {
        var evidence = Environment.GetEnvironmentVariable("HUB_UI_EVIDENCE");
        if (!string.IsNullOrWhiteSpace(evidence))
        {
            Directory.CreateDirectory(evidence);
            using var bitmap = new Bitmap(form.Width, form.Height);
            form.DrawToBitmap(bitmap, new Rectangle(Point.Empty, form.Size));
            bitmap.Save(Path.Combine(evidence, $"conhub-{form.Width}x{form.Height}-{state}.png"));
        }
    }

    private static IEnumerable<T> Descendants<T>(Control root) where T : Control
    {
        foreach (Control child in root.Controls)
        {
            if (child is T value) yield return value;
            foreach (var nested in Descendants<T>(child)) yield return nested;
        }
    }
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
        Console.WriteLine("PASS: " + message);
    }
}
