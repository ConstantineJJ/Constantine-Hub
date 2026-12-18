namespace ConstantineHub.Reaper;

internal sealed class OfficePage : UserControl
{
    internal OfficeSession Session { get; } = new(() => Environment.TickCount64);
    private readonly Form _owner;
    private readonly Action _changed;
    private readonly Bitmap? _portrait = Portrait.Load();
    private readonly System.Windows.Forms.Timer _expiry = new() { Interval = 500 };
    private readonly Label _presence, _question, _journal, _mode, _tip;
    private readonly FlowLayoutPanel _stack, _details;
    private readonly Button _logButton;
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
            check.CheckedChanged += (_, _) => { update(check.Checked); Render(); };
            parent.Controls.Add(check);
        }

        var header = Row(_stack);
        var badge = new PictureBox
        {
            Name = "ReaperPortrait", Size = new Size(S(70), S(70)), SizeMode = PictureBoxSizeMode.Zoom,
            Margin = new Padding(0, 0, S(13), 0), Image = UiPass.LoadAsset("reaper_avatar_5.png")
        };
        badge.Disposed += (_, _) => badge.Image?.Dispose();
        header.Controls.Add(badge);
        var title = Row(header);
        title.FlowDirection = FlowDirection.TopDown;
        title.WrapContents = false;
        _mode = Line(title, "", Purple, 9, true);
        Line(title, "Кабинет Жнеца", Ink, 16, true);
        _presence = Line(title, "", MutedText, 9.5f);

        _question = Line(_stack, "", Ink, 10.5f, true);
        var actions = Row(_stack);
        _demo = ActionButton(actions, "ReaperDemo", "Начать тест", () =>
        {
            if (Session.Demo) Disconnect();
            else { _result = null; Session.StartDemo(); }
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
        _connect = ActionButton(actions, "ReaperConnect", "Проверить связь", () =>
        {
            Session.CheckConnection();
            _expanded = true;
        });
        _logButton = ActionButton(actions, "ReaperLog", "Журнал", () => _expanded = !_expanded);
        _tip = Line(_stack, "", Amber, 9);
        _tip.Margin = new Padding(0, S(4), 0, S(3));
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
        Line(_details, "Клиент и права не проверены. Успешных обменов с Жнецом нет.", MutedText, 9);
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
            FileName = $"Reaper-demo-{DateTime.Now:yyyyMMdd-HHmmss}.txt", AddExtension = true };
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
        Session.Disconnect();
        _expanded = false;
        _result = "Локальный тест завершён. Журнал очищен.";
        CloseBody();
        _error = null;
        Render();
    }

    private void Render()
    {
        var demo = Session.Demo;
        if (!Session.Interactive) _selected = null;
        var pending = Session.Pending.HasValue;
        _expiry.Enabled = pending;
        _mode.Text = demo ? "DEMO    /    ТОЛЬКО НА ЭТОМ ПК" : "REAPER    /    ЛОКАЛЬНАЯ ПРОВЕРКА";
        _presence.Text = "Связь отключена     •     " + (Session.Showing ? "Аватар виден" : "Аватар скрыт") +
            "     •     " + (Session.Restrictions == Attention.Normal ? "Обычный режим" : Session.Restrictions.ToString().ToUpperInvariant());
        _demo.Text = demo ? "Завершить тест" : "Начать тест";
        _demo.Visible = !Session.Interactive;
        _connect.Visible = !demo;
        _show.Visible = demo && !Session.Showing && !pending;
        _hide.Visible = demo && Session.Showing && !Session.Interactive;
        _request.Visible = demo && !pending && Session.AllowQuestions;
        _open.Visible = pending && !Session.Interactive;
        _yes.Visible = _no.Visible = _cancel.Visible = Session.Interactive;
        _question.Text = _error ?? (pending ?
            Session.Interactive || Session.CanPrompt ? "Оставить Жнеца на рабочем столе?" : "Один вопрос ждёт ответа в тихом режиме." :
            _result ?? (!demo ? "Проверь, как Жнец появится на рабочем столе и отреагирует на ответ." :
                !Session.AllowQuestions ? "Включи «Вопросы», чтобы проверить ответ." :
                Session.Showing ? "Теперь задай тестовый вопрос и выбери, оставить ли аватар." :
                "Покажи аватар или сразу задай тестовый вопрос."));
        _tip.Text = pending ? $"Осталось {Session.SecondsLeft} с   ·   Esc скрывает аватар и сохраняет вопрос" :
            demo ? "Ответы остаются на ПК. Esc — скрыть. Ctrl + Shift + F12 — отключить." :
            "У Жнеца пока нет подтверждённого канала. Тест не отправляет сообщения в чат.";
        _logButton.Text = _expanded ? "Свернуть журнал" : "Журнал";
        _details.Visible = _expanded;
        _journal.Text = Session.History.Any() ? string.Join(Environment.NewLine, Session.History.Take(8)) : "Событий пока нет";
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
