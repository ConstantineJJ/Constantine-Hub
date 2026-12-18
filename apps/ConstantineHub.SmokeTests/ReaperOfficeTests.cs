using ConstantineHub.Reaper;

namespace ConstantineHub.SmokeTests;

internal static class ReaperOfficeTests
{
    internal static void Run(MainForm form)
    {
        long time = 0;
        var state = new OfficeSession(() => time);
        state.CheckConnection();
        Check(!state.Connected && !state.Materialize() && !state.Request(), "no unverified route");
        state.StartDemo();
        Check(!state.Showing && state.Materialize() && !state.Materialize(), "manual single body");
        Check(state.Request() && !state.Request(), "one pending question");
        var first = state.Pending!.Value;
        Check(!state.Resolve(first, true) && state.Open(), "no early reply");
        state.Hide();
        Check(!state.Resolve(first, false) && state.Pending == first, "hide retains question and revokes input");
        time = 120000;
        Check(state.Materialize() && !state.Open() && state.Pending == null, "exact expiry");
        state.Restrictions = Attention.Dnd | Attention.Focus | Attention.Playtest;
        Check(!state.CanPrompt && state.Request() && state.Open(), "combined quiet modes allow manual review");
        Check(!state.Resolve(first, true) && state.Resolve(state.Pending!.Value, null), "stale ID refused, dismiss distinct");
        Check(state.Request() && state.Open(), "second request");
        state.SetQuestions(false);
        Check(!state.Request() && !state.Interactive && state.Pending == null, "revocation clears pending");
        state.Disconnect();
        Check(!state.Demo && !state.Showing && !state.History.Any(), "disconnect wipes session");

        Button Button(string name) => (Button)form.Controls.Find(name, true).Single();
        void Click(string name)
        {
            var button = Button(name);
            Check(button.Visible && button.Enabled, name + " available");
            button.PerformClick();
            Application.DoEvents();
        }
        Check(Button("OpenFileInbox").AccessibleName == "Files / Файлы", "direct accessible inbox");
        Click("ReaperTab");
        var page = (OfficePage)form.Controls.Find("ReaperOffice", true).Single();
        Click("ReaperConnect");
        Check(!page.Session.Connected && !page.Session.Demo, "Connect cannot silently enter demo");
        Click("ReaperDemo");
        Click("ReaperRequest");
        Click("ReaperOpen");
        Check(Application.OpenForms.OfType<ReaperBody>().Count() == 1 && page.Session.Interactive, "one overlay");
        Capture(form, "question");
        var original = form.Size;
        form.Size = form.MinimumSize;
        Application.DoEvents();
        Capture(form, "compact");
        Check(!page.HorizontalScroll.Visible && !Button("ReaperTab").Bounds.IsEmpty, "compact office fits");
        form.Size = original;
        var home = Button("ReaperTab").Parent!.Controls.OfType<Button>().Single(b => b.Text == "Home");
        home.PerformClick();
        Application.DoEvents();
        Check(!page.Visible && page.Session.Showing, "Home preserves demo");
        Click("HideReaper");
        Check(!Application.OpenForms.OfType<ReaperBody>().Any() && page.Session.Pending.HasValue, "emergency hide");
        Click("ReaperTab");
        Click("ReaperOpen");
        Click("ReaperYes");
        Check(!page.Session.Pending.HasValue && !page.Session.Interactive, "manual reply consumed once");
        Click("StopReaper");
        Check(!page.Session.Demo && !Application.OpenForms.OfType<ReaperBody>().Any(), "independent stop");
        home.PerformClick();
        Application.DoEvents();
        WorkspaceHeaderTests.Layout(form);
        Click("ReaperTab");
        Click("ReaperDemo");
        Click("ReaperShow");
        form.WindowState = FormWindowState.Minimized;
        Application.DoEvents();
        Check(page.Session.Showing, "minimize preserves body");
        form.WindowState = FormWindowState.Normal;
        form.Close();
        Application.DoEvents();
        Check(!page.Session.Demo && !Application.OpenForms.OfType<ReaperBody>().Any(), "X revokes before tray");
        form.RestoreFromTray();
        Check(!page.Session.Demo && !page.Session.Showing, "restore stays disconnected");
        home.PerformClick();
        using var preview = new OfficePreview();
        preview.Show();
        Application.DoEvents();
        ((Button)preview.Controls.Find("ReaperDemo", true).Single()).PerformClick();
        ((Button)preview.Controls.Find("ReaperShow", true).Single()).PerformClick();
        Check(preview.Page.Session.Showing, "ConHub preview uses the same local page");
        preview.Size = preview.MinimumSize;
        Application.DoEvents();
        Capture(preview, "preview");
        Check(!preview.Page.HorizontalScroll.Visible, "minimum preview width");
        Check(!preview.Page.Session.Connected, "preview cannot authorize real calls");
        preview.Close();
        Check(!Application.OpenForms.OfType<ReaperBody>().Any(), "preview close releases overlay");
    }

    private static void Capture(Form form, string name)
    {
        if (Environment.GetEnvironmentVariable("HUB_UI_EVIDENCE") is not { Length: > 0 } dir) return;
        Directory.CreateDirectory(dir);
        using var bitmap = new Bitmap(form.Width, form.Height);
        form.DrawToBitmap(bitmap, new Rectangle(Point.Empty, form.Size));
        bitmap.Save(Path.Combine(dir, $"reaper-{name}.png"));
    }

    private static void Check(bool success, string message)
    {
        if (!success) throw new InvalidOperationException("Reaper: " + message);
        Console.WriteLine("PASS: Reaper " + message);
    }
}
