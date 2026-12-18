using ConstantineHub.Reaper;

namespace ConstantineHub.SmokeTests;

internal static class ReaperOfficeTests
{
    internal static void Diagnose(MainForm form)
    {
        var page = (OfficePage)form.Controls.Find("ReaperOffice", true).Single();
        ((Button)page.Controls.Find("ReaperConnect", true).Single()).PerformClick();
        var timer = System.Diagnostics.Stopwatch.StartNew();
        while (page.Checking && timer.Elapsed.TotalSeconds < 18)
        {
            Application.DoEvents();
            Thread.Sleep(20);
        }
        Application.DoEvents();
        Console.WriteLine(page.Session.Report());
        var button = (Button)page.Controls.Find("ReaperConnect", true).Single();
        Console.WriteLine($"checking={page.Checking} button={button.Text} log={page.Controls.Find("ReaperLog", true).Single().Bounds}");
        Check(page.Checking == (button.Text == "Остановить туннель"), "button follows client lifetime");
        Check(page.Session.Report().Contains("Reaper MCP ответил"), "HTTP initialize across the actual supervisor pipe");
        Check(!page.Session.Connected && !page.Session.Demo, "no desktop grant during diagnosis");
        Capture(form, "link");
        page.Disconnect();
        Check(!page.Checking && !page.Session.History.Any(), "gateway stopped and diagnostic log cleared");
    }

    internal static void Run(MainForm form)
    {
        long time = 0;
        var state = new OfficeSession(() => time);
        using var link = new ReaperLink(state.Diagnostic);
        link.Apply("LOCAL");
        Check(link.Local && !link.Polling, "local MCP does not assert cloud access");
        link.Apply("POLL");
        Check(link.Polling && !link.ListRequested && link.Status.Contains("Вызова пока нет") && !link.Status.Contains("Доступен"), "polling does not assert tool discovery");
        link.Apply("LIST");
        Check(link.ListRequested && link.Status.Contains("Жду вызова") && link.Receipt == "", "list request is not a call");
        link.Apply("CALL 12AB45CD 101");
        link.Apply("LIST");
        link.Apply("POLL");
        Check(link.Status.Contains("Сверь код") && !state.Connected, "repeated discovery cannot erase a call or authenticate it");
        Check(link.Polling && link.Receipt.Contains("12AB45CD") && !state.Report().Contains("12AB45CD"), "diagnostic receipt stays out of logs");
        link.Apply("BLOCKED");
        Check(!link.Polling && !state.Connected && state.Report().Contains("443"), "network denied loses readiness");
        link.Reset();
        Check(!link.Local && link.Receipt == "", "receipt cleared at lease end");
        Check(!link.ListRequested, "new lease clears discovery");
        link.Apply("CALL AB12AB12 000");
        link.Apply("POLL");
        Check(!link.ListRequested && link.Status.Contains("Сверь код"), "cached tool can be called before poll status without a new list");
        link.Apply("BOUND");
        link.Apply("SUB 11");
        link.Apply("QUESTION synthetic_9");
        Check(link.Paired && link.Deadline && link.Reply && link.Question == "synthetic_9", "bound test has two independent routes");
        link.Apply("DENIED");
        Check(link.Question == "synthetic_9" && !state.Report().Contains("synthetic_9"), "rejection does not displace or log the question");
        link.Apply("SUB 01");
        Check(link.Question == null && !link.Reply && link.Deadline, "revocation closes the question only");
        link.Apply("ACCEPTED 1");
        Check(link.Status.Contains("Жду") && !state.Connected, "HTTP delivery is not an acknowledgement");
        link.Apply("ACK 1");
        Check(link.Status.Contains("подтвердил") && !state.Connected, "test acknowledgement never grants desktop access");
        link.Reset();
        Check(!link.Paired && !link.Reply && !link.Deadline, "disconnect revokes local pairing");
        foreach (bool question in new[] { false, true })
        {
            using var clip = Portrait.Clip(question);
            if (clip == null) continue;
            var dim = System.Drawing.Imaging.FrameDimension.Time;
            var count = clip.Image.GetFrameCount(dim);
            for (int i = 0; i < count; i++) clip.Image.SelectActiveFrame(dim, i);
            Check(count > 1, $"all {count} GIF frames remain readable after file close");
        }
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
        var page = (OfficePage)form.Controls.Find("ReaperOffice", true).Single();
        Check(page.Visible && page.Parent is FlowLayoutPanel panel && panel.Controls.Cast<Control>().First(c => c.Visible && c.Name != "AllowlistRecoveryNotice") == page, "Office first on Home");
        Check(form.Controls.Find("ReaperTab", true).Length == 0, "no separate tab");
        Check(Button("OpenFileInbox").Image != null && ((PictureBox)page.Controls.Find("ReaperPortrait", true).Single()).Image != null, "bundled icons");
        var picker = form.Controls.Find("GodotProjectPicker", true).Single();
        var homeHost = form.Controls.Find("TopNavigationHost", true).Single();
        Check(picker.Visible && picker.Width > 80 && homeHost.Height < form.DeviceDpi, $"header fits {homeHost.Bounds} {picker.Bounds}");
        var header = homeHost.Parent!;
        int originalWidth = header.Width;
        header.Dock = DockStyle.None;
        header.Width = 768 * form.DeviceDpi / 96;
        Check(picker.Visible && picker.Width >= form.DeviceDpi && Button("OpenFileInbox").Visible,
            $"narrow header retains picker and files {picker.Bounds}");
        header.Width = originalWidth;
        header.Dock = DockStyle.Fill;
        Capture(form, "home");
        Check(ReaperLink.ReadId(Path.Combine(AppContext.BaseDirectory, "missing-" + Guid.NewGuid())) == null,
            "missing local config cannot start client");
        Click("ReaperLog");
        Capture(form, "diagnostic");
        Click("ReaperLog");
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
        Console.WriteLine($"compact page {page.Bounds} in {page.Parent!.ClientSize} scroll {((FlowLayoutPanel)page.Parent).DisplayRectangle}");
        Check(!page.HorizontalScroll.Visible && page.Height >= 120 && page.Height < form.ClientSize.Height * 0.65, "compact office fits");
        form.Size = original;
        var home = form.Controls.Find("TopNavigationHost", true).Single().Controls.OfType<Button>().Single(b => b.Text == "Home");
        home.PerformClick();
        Application.DoEvents();
        Check(page.Visible && page.Session.Showing, "Home preserves demo");
        Click("HideReaper");
        Check(!Application.OpenForms.OfType<ReaperBody>().Any() && page.Session.Pending.HasValue, "emergency hide");
        Click("ReaperOpen");
        Click("ReaperYes");
        Check(!page.Session.Pending.HasValue && !page.Session.Interactive, "manual reply consumed once");
        Click("ReaperRequest");
        Click("ReaperOpen");
        Click("ReaperNo");
        Check(!page.Session.Showing && !page.Session.Pending.HasValue, "second choice hides the body");
        Check(!page.Session.Report().Contains("Аватар скрыт по твоему ответу") && !page.Session.Report().Contains("Оставить Жнеца"), "no payload in report");
        Click("StopReaper");
        Check(!page.Session.Demo && !Application.OpenForms.OfType<ReaperBody>().Any(), "independent stop");
        home.PerformClick();
        Application.DoEvents();
        WorkspaceHeaderTests.Layout(form);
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
        using var preview = OfficePreview.Create();
        var previewPage = (OfficePage)preview.Controls.Find("ReaperOffice", true).Single();
        preview.Show();
        Application.DoEvents();
        ((Button)preview.Controls.Find("ReaperDemo", true).Single()).PerformClick();
        ((Button)preview.Controls.Find("ReaperShow", true).Single()).PerformClick();
        Check(previewPage.Session.Showing, "ConHub preview uses the same local page");
        preview.Size = preview.MinimumSize;
        Application.DoEvents();
        Capture(preview, "preview");
        Check(!previewPage.HorizontalScroll.Visible, "minimum preview width");
        Check(!previewPage.Session.Connected, "preview cannot authorize real calls");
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
