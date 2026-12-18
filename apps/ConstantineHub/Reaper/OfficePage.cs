namespace ConstantineHub.Reaper;

internal sealed class OfficePage : UserControl
{
    internal OfficeSession Session { get; } = new(() => Environment.TickCount64);
    private readonly Form _owner;
    private readonly Action _changed;
    private readonly Bitmap? _portrait = Portrait.Load();
    private readonly PictureBox _badge;
    private readonly Image? _icon;
    private Portrait.ClipImage? _clip;
    private int _clipMode;
    private readonly System.Windows.Forms.Timer _expiry = new() { Interval = 500 };
    private readonly Label _presence, _question, _journal, _mode, _tip;
    private readonly FlowLayoutPanel _stack, _details;
    private readonly Button _logButton;
    private readonly TextBox _code;
    private readonly Button _bind, _unlink, _deadline, _pickA, _pickB, _decline;
    private readonly Label _diagnostics;
    private readonly ReaperLink _link;
    internal bool Checking => _link.Running;
    private bool _expanded;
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
        _link = new ReaperLink(message =>
        {
            if (IsDisposed || Disposing) return;
            if (message.Length != 0) _result = null;
            Session.Diagnostic(message);
            Render();
        });
        Name = "ReaperOffice";
        Dock = DockStyle.None;
        Margin = new Padding(0, 0, 0, 10 * owner.DeviceDpi / 96);
        AutoScaleMode = AutoScaleMode.None;
        BackColor = Color.FromArgb(36, 31, 51);
        Font = new Font("Segoe UI", 10);
        AutoScroll = false;
        int S(int n) => n * owner.DeviceDpi / 96;
        _stack = new FlowLayoutPanel
        {
            AutoSize = true, Dock = DockStyle.Top, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = Padding.Empty,
            Padding = new Padding(S(16), S(10), S(12), S(11))
        };
        Controls.Add(_stack);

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
            check.CheckedChanged += (_, _) => { update(check.Checked); _link.Flags(Session); Render(); };
            parent.Controls.Add(check);
        }

        var header = Row(_stack);
        _badge = new PictureBox
        {
            Name = "ReaperPortrait", Size = new Size(S(70), S(70)), SizeMode = PictureBoxSizeMode.Zoom,
            Margin = new Padding(0, 0, S(13), 0), Image = UiPass.LoadAsset("reaper_avatar_5.png")
        };
        _icon = _badge.Image;
        header.Controls.Add(_badge);
        var title = Row(header);
        title.FlowDirection = FlowDirection.TopDown;
        title.WrapContents = false;
        _mode = Line(title, "", Purple, 9, true);
        Line(title, "Кабинет Жнеца", Ink, 16, true);
        _presence = Line(title, "", MutedText, 9.5f);

        _question = Line(_stack, "", Ink, 10.5f, true);
        var actions = Row(_stack);
        _demo = ActionButton(actions, "ReaperDemo", "Тест аватара", () =>
        {
            if (Session.Demo) Disconnect();
            else if (!Checking) { _result = null; _link.Reset(); Session.StartDemo(); }
        }, true);
        _show = ActionButton(actions, "ReaperShow", "&Показать аватар", ShowBody);
        _hide = ActionButton(actions, "ReaperDismiss", "Скрыть", Dismiss);
        _request = ActionButton(actions, "ReaperRequest", "Задать тестовый вопрос", () =>
        {
            _result = null;
            Session.Request();
        });
        _open = ActionButton(actions, "ReaperOpen", "&Ответить", () =>
        {
            ShowBody();
            if (Session.Open()) _selected = Session.Pending;
        }, true);
        _yes = ActionButton(actions, "ReaperYes", "Оставить", () => Answer(true), true);
        _no = ActionButton(actions, "ReaperNo", "Скрыть аватар", () => Answer(false));
        _cancel = ActionButton(actions, "ReaperCancel", "Без ответа", () => Answer(null));
        _connect = ActionButton(actions, "ReaperConnect", "Проверить туннель", () =>
        {
            if (Checking) { Disconnect(); return; }
            _result = _error = null;
            _expanded = true;
            _link.Start();
            _link.Flags(Session);
        }, true);
        _logButton = ActionButton(actions, "ReaperLog", "Журнал", () => _expanded = !_expanded);
        _tip = Line(_stack, "", Amber, 9);
        _tip.Margin = new Padding(0, S(4), 0, S(3));
        var pair = Row(_stack);
        _code = new TextBox { Name = "ReaperCode", PlaceholderText = "Код из чата", Width = S(119),
            MaxLength = 8, CharacterCasing = CharacterCasing.Upper, Margin = new Padding(0, S(7), S(8), S(4)) };
        pair.Controls.Add(_code);
        _bind = ActionButton(pair, "ReaperPair", "Привязать чат", () =>
        {
            _link.Bind(_code.Text.Trim());
            _code.Clear();
        }, true);
        _pickA = ActionButton(pair, "ReaperPickA", "Выбрать A", () => _link.Send("A " + _link.Question), true);
        _pickB = ActionButton(pair, "ReaperPickB", "Выбрать B", () => _link.Send("B " + _link.Question), true);
        _decline = ActionButton(pair, "ReaperDecline", "Без ответа", () => _link.Send("CANCEL"));
        _deadline = ActionButton(pair, "ReaperDeadline", "Тест срока", () => _link.Send("DEADLINE"));
        _unlink = ActionButton(pair, "ReaperUnlink", "Отвязать", () => _link.Send("UNLINK"));
        var flags = Row(_stack);
        var tips = new ToolTip();
        Disposed += (_, _) => tips.Dispose();
        foreach (var (flag, text, hint) in new[]
        {
            (Attention.Dnd, "DND", "Не беспокоить"),
            (Attention.Focus, "FOCUS", "Сосредоточенная работа"),
            (Attention.Playtest, "PLAYTEST", "Тестирование игры")
        })
        {
            Toggle(flags, "Reaper" + text, text, false, value => Session.Restrictions =
                value ? Session.Restrictions | flag : Session.Restrictions & ~flag);
            tips.SetToolTip(flags.Controls[flags.Controls.Count - 1], hint + ". Только сводка в Кабинете.");
        }
        Toggle(flags, "ReaperQuestions", "Вопросы", true, Session.SetQuestions);
        Toggle(flags, "ReaperInitiative", "Инициатива", true, value => Session.Initiative = value);
        _details = Row(_stack);
        _details.FlowDirection = FlowDirection.TopDown;
        _details.WrapContents = false;
        Line(_details, "Диагностика подключения", Purple, 10, true);
        _diagnostics = Line(_details, "", MutedText, 9);
        Line(_details, "Локальный журнал очищается при отключении. Текст ответов не записывается.", MutedText, 9);
        _journal = Line(_details, "", Ink, 9);
        ActionButton(_details, "ReaperExport", "Сохранить отчёт…", ExportReport);

        void Fit()
        {
            var width = Math.Max(S(300), ClientSize.Width - _stack.Padding.Horizontal);
            foreach (Control item in _stack.Controls)
                item.MaximumSize = new Size(width, 0);
            title.MaximumSize = new Size(width - S(95), 0);
            foreach (Control item in _details.Controls) item.MaximumSize = new Size(width, 0);
        }
        _stack.SizeChanged += (_, _) => Height = _stack.Height;
        SizeChanged += (_, _) => Fit();
        _expiry.Tick += (_, _) =>
        {
            if (Checking) { _link.Pump(); return; }
            Session.Expire();
            if (!Session.Pending.HasValue) _result = "Время ответа истекло. Можно повторить тест.";
            Render();
        };
        Fit();
        Render();
    }

    private void ExportReport()
    {
        using var dialog = new SaveFileDialog { Filter = "Text (*.txt)|*.txt",
            FileName = $"Reaper-{(Session.Demo ? "demo" : "C0")}-{DateTime.Now:yyyyMMdd-HHmmss}.txt", AddExtension = true };
        if (dialog.ShowDialog(_owner) != DialogResult.OK) return;
        try
        {
            File.WriteAllText(dialog.FileName, Session.Report());
            _result = "Технический отчёт сохранён.";
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _result = "Не удалось записать файл. Выберите другую папку.";
        }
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
        if (_selected is not Guid id || !Session.Resolve(id, choice)) return;
        if (choice == false) { Session.Hide(); CloseBody(); }
        _result = choice switch
        {
            true => "Аватар остался на экране.",
            false => "Аватар скрыт по твоему ответу.",
            null => "Вопрос закрыт без ответа."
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
        var checking = Checking;
        _link.Reset();
        Session.Disconnect();
        _expanded = false;
        _result = checking ? "Туннель Жнеца остановлен. Журнал очищен." : "Локальный тест завершён. Журнал очищен.";
        CloseBody();
        _error = null;
        Render();
    }

    private void Render()
    {
        var demo = Session.Demo;
        if (!Session.Interactive) _selected = null;
        var pending = Session.Pending.HasValue;
        var clipMode = !demo ? 0 : Session.Interactive ? 2 : 1;
        if (_clipMode != clipMode)
        {
            _clipMode = clipMode;
            _badge.Image = _icon;
            _clip?.Dispose();
            _clip = demo ? Portrait.Clip(Session.Interactive) : null;
            if (_clip != null) _badge.Image = _clip.Image;
        }
        _expiry.Enabled = pending || Checking;
        _mode.Text = demo ? "DEMO    /    ТОЛЬКО НА ЭТОМ ПК" : "REAPER    /    ДИАГНОСТИКА C0";
        _presence.Text = (_link.Polling ? (_link.Paired ? "Чат привязан · тест" : "Туннель активен") : "Туннель не подтверждён") + "     •     " + (Session.Showing ? "Аватар виден" : "Аватар скрыт") +
            "     •     " + (Session.Restrictions == Attention.Normal ? "Обычный режим" : Session.Restrictions.ToString().ToUpperInvariant());
        _demo.Text = demo ? "Завершить тест" : "Тест аватара";
        _demo.Visible = !Session.Interactive && !Checking;
        _connect.Visible = !demo;
        _connect.Text = Checking ? "Остановить туннель" : "Проверить туннель";
        _diagnostics.Text = demo ? "Демо работает локально." :
            (_link.Local ? "Локальный MCP ответил" : "Локальный MCP пока не проверен") +
            "   ·   Доступ к ПК закрыт" +
            (_link.Paired ? Environment.NewLine + "user.reply " + (_link.Reply ? "✓" : "—") +
                "   ·   test.deadline_reached " + (_link.Deadline ? "✓" : "—") : "   ·   Чат не привязан") +
            (_link.Local ? Environment.NewLine + "За эту проверку   ·   tools/list " + (_link.ListRequested ? "получен" : "не поступал") +
                "   ·   reaper_tunnel_probe " + (_link.Receipt.Length > 0 ? "вызван" : "не вызван") : "") +
            (_link.Paired && _link.Receipt.Length > 0 ? Environment.NewLine + _link.Receipt : "");
        _code.Visible = _bind.Visible = Checking && _link.Polling && !_link.Paired;
        if (!Checking || _link.Paired) _code.Clear();
        _unlink.Visible = Checking;
        var ready = Checking && _link.Polling && _link.Paired && Session.Restrictions == Attention.Normal;
        _deadline.Visible = _link.Deadline;
        _deadline.Enabled = ready && Session.Initiative;
        _pickA.Visible = _pickB.Visible = _decline.Visible = ready && _link.Question != null && Session.AllowQuestions;
        _show.Visible = demo && !Session.Showing && !pending;
        _hide.Visible = demo && Session.Showing && !Session.Interactive;
        _request.Visible = demo && !pending && Session.AllowQuestions;
        _open.Visible = pending && !Session.Interactive;
        _yes.Visible = _no.Visible = _cancel.Visible = Session.Interactive;
        _question.Text = _error ?? (pending ?
            Session.Interactive || Session.CanPrompt ? "Оставить Жнеца на рабочем столе?" : "Один вопрос ждёт ответа в тихом режиме." :
            _result ?? (!demo ? _link.Status :
                !Session.AllowQuestions ? "Включи «Вопросы», чтобы проверить ответ." :
                Session.Showing ? "Теперь задай тестовый вопрос и выбери, оставить ли аватар." :
                "Покажи аватар или сразу задай тестовый вопрос."));
        _tip.Text = pending ? $"Осталось {Session.SecondsLeft} с   ·   Esc скрывает аватар и сохраняет вопрос" :
            demo ? "Ответы остаются на ПК. Esc — скрыть. Ctrl + Shift + F12 — отключить." :
            Checking && _link.Polling && !_link.Paired ? "Введи receipt из чата Жнеца после reaper_tunnel_probe. Код действует 2 минуты." :
            Checking && _link.Question != null ? "Тест Жнеца. Какой вариант отправить в привязанный чат? Ответить можно один раз." :
            Checking && _link.Paired ? "Только тестовые события. «Отвязать» удалит локальные ключи. Останови наблюдение также в чате." :
            Checking ? "До 15 минут. Сохрани отчёт до остановки." :
            "«Проверить туннель» запустит Reaper MCP на 15 минут. Тест аватара работает локально.";
        _logButton.Text = _expanded ? "Свернуть журнал" : "Журнал";
        _details.Visible = _expanded;
        _journal.Text = Session.History.Any() ? string.Join(Environment.NewLine, Session.History.Take(8)) : "Событий пока нет";
        _changed();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && !IsDisposed)
        {
            _link.Dispose();
            _badge.Image = null;
            _clip?.Dispose();
            _icon?.Dispose();
            _expiry.Dispose();
            CloseBody();
            _portrait?.Dispose();
        }
        base.Dispose(disposing);
    }
}
