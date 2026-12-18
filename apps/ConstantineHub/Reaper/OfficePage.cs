using System.Drawing.Drawing2D;

namespace ConstantineHub.Reaper;

internal sealed class OfficePage : UserControl
{
    internal OfficeSession Session { get; } = new(() => Environment.TickCount64);
    private readonly Form _owner;
    private readonly Action _changed;
    private readonly Bitmap? _portrait = Portrait.Load();
    private readonly System.Windows.Forms.Timer _expiry = new() { Interval = 500 };
    private readonly Label _presence, _attention, _diagnostics, _question, _journal, _mode;
    private readonly Button _demo, _connect, _show, _hide, _request, _open, _yes, _no, _cancel;
    private ReaperBody? _body;
    private Guid? _selected;
    private string? _error;
    private string? _result;
    private static readonly Color Ink = Color.FromArgb(240, 238, 251);
    private static readonly Color MutedText = Color.FromArgb(190, 195, 212);
    private static readonly Color Purple = Color.FromArgb(207, 183, 255);
    private static readonly Color Slate = Color.FromArgb(27, 35, 46);
    private static readonly Color Amber = Color.FromArgb(255, 193, 108);

    internal OfficePage(Form owner, Action changed)
    {
        _owner = owner;
        _changed = changed;
        Name = "ReaperOffice";
        Dock = DockStyle.Fill;
        AutoScaleMode = AutoScaleMode.None;
        BackColor = Color.FromArgb(12, 18, 24);
        Font = new Font("Segoe UI", 10);
        AutoScroll = true;
        int S(int n) => n * owner.DeviceDpi / 96;
        var col = new TableLayoutPanel
        {
            ColumnCount = 1, RowCount = 0, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Dock = DockStyle.Top, Padding = new Padding(S(14), S(12), S(12), S(12))
        };
        col.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        Controls.Add(col);

        Label Line(Control parent, string text, Color color, float size = 10, bool bold = false)
        {
            var label = new Label
            {
                AutoSize = true, ForeColor = color, Text = text, UseMnemonic = false, BackColor = Color.Transparent,
                Font = new Font(bold ? "Segoe UI Semibold" : "Segoe UI", size),
                Margin = new Padding(0, 0, 0, S(5))
            };
            parent.Controls.Add(label);
            return label;
        }

        FlowLayoutPanel Section(Color color, bool hero = false)
        {
            var box = new FlowLayoutPanel
            {
                BackColor = color, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
                Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false,
                Margin = new Padding(0, 0, 0, S(9)), Padding = new Padding(S(18), S(13), hero ? S(180) : S(14), S(10))
            };
            col.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            col.Controls.Add(box, 0, col.RowCount++);
            return box;
        }

        FlowLayoutPanel Row(Control parent)
        {
            var row = new FlowLayoutPanel { AutoSize = true, WrapContents = true, Margin = Padding.Empty,
                BackColor = Color.Transparent, AutoSizeMode = AutoSizeMode.GrowAndShrink };
            parent.Controls.Add(row);
            return row;
        }

        Button ActionButton(Control parent, string name, string text, Action run, bool primary = false)
        {
            var b = new Button
            {
                Name = name, Text = text, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
                FlatStyle = FlatStyle.Flat, BackColor = primary ? Color.FromArgb(186, 157, 248) : Color.FromArgb(46, 57, 72),
                ForeColor = primary ? Color.FromArgb(27, 19, 42) : Ink, Cursor = Cursors.Hand,
                Margin = new Padding(0, S(3), S(7), S(3)), Padding = new Padding(S(9), S(3), S(9), S(3)),
                Font = new Font("Segoe UI Semibold", 9.5f)
            };
            b.FlatAppearance.BorderSize = 0;
            b.Click += (_, _) => { run(); Render(); };
            parent.Controls.Add(b);
            return b;
        }

        void Toggle(Control parent, string name, string text, bool initial, Action<bool> update)
        {
            var check = new CheckBox { Name = name, Text = text, Checked = initial, AutoSize = true,
                ForeColor = Ink, Margin = new Padding(0, S(4), S(19), S(5)) };
            check.CheckedChanged += (_, _) => { update(check.Checked); Render(); };
            parent.Controls.Add(check);
        }

        var hero = Section(Color.FromArgb(37, 32, 54), true);
        hero.MinimumSize = new Size(0, S(166));
        hero.Resize += (_, _) => hero.Invalidate();
        hero.Paint += (_, e) =>
        {
            var side = Math.Min(S(184), hero.Height);
            var area = new Rectangle(hero.Width - side - S(6), (hero.Height - side) / 2, side, side);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using var brush = new LinearGradientBrush(area, Color.FromArgb(114, 88, 153), Color.FromArgb(52, 48, 80), 75f);
            var ring = Rectangle.Inflate(area, -S(21), -S(21));
            e.Graphics.FillEllipse(brush, ring);
            using var rim = new Pen(Color.FromArgb(124, 101, 156));
            e.Graphics.DrawEllipse(rim, Rectangle.Inflate(ring, S(6), S(6)));
            Portrait.Draw(e.Graphics, _portrait, area);
        };
        _mode = Line(hero, "", Purple, 9, true);
        Line(hero, "Кабинет Жнеца", Ink, 19, true);
        _presence = Line(hero, "", Amber, 10, true);
        _attention = Line(hero, "", MutedText);
        var actions = Row(hero);
        _connect = ActionButton(actions, "ReaperConnect", "Connect", Session.CheckConnection);
        _demo = ActionButton(actions, "ReaperDemo", "Начать демо", () =>
        {
            if (Session.Demo) Disconnect(); else Session.StartDemo();
        }, true);
        _show = ActionButton(actions, "ReaperShow", "&Показать", ShowBody);
        _hide = ActionButton(actions, "ReaperDismiss", "Скрыть", Dismiss);

        var queue = Section(Slate);
        Line(queue, "ВОПРОСЫ", Purple, 9, true);
        _question = Line(queue, "", Ink, 11, true);
        var replies = Row(queue);
        _request = ActionButton(replies, "ReaperRequest", "Тестовый вопрос", () => { _result = null; Session.Request(); });
        _open = ActionButton(replies, "ReaperOpen", "&Ответить", () =>
        {
            ShowBody();
            if (Session.Open()) _selected = Session.Pending;
        }, true);
        _yes = ActionButton(replies, "ReaperYes", "Продолжить", () => Answer(true), true);
        _no = ActionButton(replies, "ReaperNo", "Отложить", () => Answer(false));
        _cancel = ActionButton(replies, "ReaperCancel", "Закрыть вопрос", () => Answer(null));

        var limits = Section(Slate);
        Line(limits, "ВНИМАНИЕ И РАЗРЕШЕНИЯ", Purple, 9, true);
        var flags = Row(limits);
        foreach (var (flag, text) in new[] { (Attention.Dnd, "DND"), (Attention.Focus, "FOCUS"), (Attention.Playtest, "PLAYTEST") })
            Toggle(flags, "Reaper" + text, text, false, value => Session.Restrictions =
                value ? Session.Restrictions | flag : Session.Restrictions & ~flag);
        Toggle(flags, "ReaperQuestions", "Вопросы", true, Session.SetQuestions);
        Toggle(flags, "ReaperInitiative", "Инициатива", true, value => Session.Initiative = value);
        Line(limits, "Esc   Скрыть аватар и ответы       Ctrl + Shift + F12   Отключить в ConHub", MutedText, 9);

        var info = Section(Slate);
        Line(info, "СВЯЗЬ С CHATGPT", Purple, 9, true);
        _diagnostics = Line(info, OfficeSession.Blocked, Amber);
        Line(info, "Клиент и права неизвестны   ·   Транспорт отключён   ·   Успешных обменов нет", MutedText, 9);
        Line(info, "ЖУРНАЛ СЕССИИ", Purple, 9, true);
        _journal = Line(info, "", MutedText, 9);

        void Fit()
        {
            var width = Math.Max(S(300), ClientSize.Width - col.Padding.Horizontal - SystemInformation.VerticalScrollBarWidth);
            foreach (Control box in col.Controls)
                foreach (Control item in box.Controls)
                    item.MaximumSize = new Size(Math.Max(S(120), width - box.Padding.Horizontal), 0);
        }
        SizeChanged += (_, _) => Fit();
        _expiry.Tick += (_, _) => { Session.Expire(); if (!Session.Pending.HasValue) Render(); };
        Fit();
        Render();
    }

    private void ShowBody()
    {
        if (!Session.Demo || Session.Showing) return;
        try
        {
            _body = new ReaperBody();
            _body.Present(_owner, _portrait);
            Session.Materialize();
            _error = null;
        }
        catch (Exception)
        {
            CloseBody();
            _error = "Не удалось показать аватар. Повторите показ.";
        }
    }

    private void Answer(bool? choice)
    {
        if (_selected is Guid id && Session.Resolve(id, choice))
            _result = choice switch
            {
                true => "Проверка продолжена · локальный ответ",
                false => "Проверка отложена · локальный ответ",
                null => "Вопрос закрыт без ответа"
            };
    }

    private void CloseBody()
    {
        _body?.Dispose();
        _body = null;
        _selected = null;
    }

    internal void Dismiss()
    {
        Session.Hide();
        CloseBody();
        Render();
    }

    internal void Disconnect()
    {
        Session.Disconnect();
        _result = null;
        CloseBody();
        _error = null;
        Render();
    }

    private void Render()
    {
        var demo = Session.Demo;
        if (!Session.Interactive) _selected = null;
        _mode.Text = demo ? "REAPER   /   DEMO   •   Без отправки" : "REAPER    /    ЛОКАЛЬНЫЙ ПРОСМОТР";
        _presence.Text = "Связь отключена     •     " + (Session.Showing ? "Аватар на экране" : "Аватар скрыт");
        _attention.Text = (Session.Interactive ? "INTERACTIVE" : "PASSIVE") + "    /    " +
            (Session.Restrictions == Attention.Normal ? "Обычный режим" : Session.Restrictions.ToString().ToUpperInvariant());
        _diagnostics.Text = _error ?? OfficeSession.Blocked;
        _demo.Text = demo ? "Disconnect" : "Начать демо";
        _connect.Visible = !demo;
        _show.Visible = demo && !Session.Showing;
        _hide.Visible = demo && Session.Showing;
        var pending = Session.Pending.HasValue;
        _expiry.Enabled = pending;
        _request.Visible = demo && !pending && Session.AllowQuestions;
        _open.Visible = pending && !Session.Interactive;
        _yes.Visible = _no.Visible = _cancel.Visible = Session.Interactive;
        _question.Text = !Session.AllowQuestions ? "Приём вопросов отключён" :
            !pending ? _result ?? "Нет вопросов, ожидающих ответа" :
            Session.Interactive || Session.CanPrompt ? "Продолжить проверку Кабинета?" : "Один вопрос в очереди · тихий режим";
        _journal.Text = Session.History.Any() ? string.Join(Environment.NewLine, Session.History.Take(4)) : "Событий пока нет";
        _changed();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _expiry.Dispose();
            CloseBody();
            _portrait?.Dispose();
        }
        base.Dispose(disposing);
    }
}
