namespace ConstantineHub.Reaper;

[Flags]
internal enum Attention { Normal = 0, Dnd = 1, Focus = 2, Playtest = 4 }

// This controller is UI-thread confined. Demo traffic cannot enter a real transport.
internal sealed class OfficeSession(Func<long> now)
{
    internal const string Blocked = "C0 · Источник команд и подписка не подтверждены";
    internal bool Demo { get; private set; }
    internal bool Connected => false;
    internal bool Showing { get; private set; }
    internal bool Interactive { get; private set; }
    internal Attention Restrictions { get; set; }
    internal bool AllowQuestions { get; private set; } = true;
    internal bool Initiative { get; set; } = true;
    internal bool CanPrompt => Demo && Initiative && AllowQuestions && Restrictions == Attention.Normal;
    internal Guid? Pending { get; private set; }
    private long _deadline;
    private readonly Queue<string> _history = new();
    internal IEnumerable<string> History => _history.Reverse();

    private void Add(string entry)
    {
        if (_history.Count >= 12) _history.Dequeue();
        _history.Enqueue($"{DateTime.Now:HH:mm:ss}     {entry}");
    }

    internal void CheckConnection() => Add(Blocked);

    internal void StartDemo()
    {
        if (Demo) return;
        Demo = true;
        Add("Открыта локальная сессия DEMO");
    }

    internal void Disconnect()
    {
        Hide();
        Demo = false;
        Pending = null;
        _history.Clear();
    }

    internal bool Materialize()
    {
        if (!Demo || Showing) return false;
        Showing = true;
        Add("Аватар показан · PASSIVE");
        return true;
    }

    internal void Hide()
    {
        if (Showing) Add("Аватар скрыт");
        Interactive = Showing = false;
    }

    internal void SetQuestions(bool enabled)
    {
        AllowQuestions = enabled;
        if (!enabled && Pending.HasValue) Finish("Разрешение на вопросы отозвано");
    }

    internal bool Request()
    {
        Expire();
        if (!Demo || !AllowQuestions || Pending.HasValue) return false;
        Pending = Guid.NewGuid();
        _deadline = now() + 120000;
        Add(CanPrompt ? "Тестовый вопрос добавлен" : "Тихий режим · вопрос в очереди");
        return true;
    }

    internal bool Open()
    {
        Expire();
        if (!Showing || !Pending.HasValue) return false;
        Interactive = true;
        return true;
    }

    internal bool Resolve(Guid id, bool? choice)
    {
        Expire();
        if (!Interactive || id != Pending) return false;
        Finish(choice.HasValue ? "Ответ принят локально · без отправки" : "Вопрос закрыт без ответа");
        return true;
    }

    internal void Expire()
    {
        if (Pending.HasValue && now() >= _deadline) Finish("Время ответа истекло");
    }

    private void Finish(string entry)
    {
        Pending = null;
        Interactive = false;
        Add(entry);
    }
}
