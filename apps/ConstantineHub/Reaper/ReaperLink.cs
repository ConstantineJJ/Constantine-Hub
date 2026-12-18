using System.Diagnostics;
using System.Collections.Concurrent;
using System.Text.RegularExpressions;

namespace ConstantineHub.Reaper;

// The parent pipe is the only authority for pairing, test choices and revocation.
internal sealed class ReaperLink : IDisposable
{
    private Process? _process;
    private readonly ConcurrentQueue<(Process Sender, string? Message)> _updates = new();
    private readonly Action<string> _notify;
    internal bool Running => _process != null;
    internal string Status { get; private set; } = "Проверка не запускалась";
    internal string Receipt { get; private set; } = "";
    internal bool Polling { get; private set; }
    internal bool Local { get; private set; }
    internal bool ListRequested { get; private set; }
    internal bool Paired { get; private set; }
    internal bool Reply { get; private set; }
    internal bool Deadline { get; private set; }
    internal string? Question { get; private set; }
    private string Progress => Paired ? "Чат привязан на время проверки." : Receipt.Length > 0
        ? "Вызов получен. Сверь код с ответом в чате."
        : ListRequested ? "Список инструментов запрошен. Жду вызова."
        : "Опрос OpenAI успешен. Вызова пока нет.";

    internal ReaperLink(Action<string> notify) => _notify = notify;

    internal void Send(string command)
    {
        if (_process == null) return;
        try
        {
            _process.StandardInput.WriteLine(command);
            _process.StandardInput.Flush();
        }
        catch (Exception ex) when (ex is IOException or InvalidOperationException)
        {
            Dispose();
            Apply("EXIT");
        }
    }

    internal void Flags(OfficeSession session) => Send("FLAGS " +
        (session.AllowQuestions ? "1" : "0") + (session.Initiative ? "1" : "0") +
        (session.Restrictions != Attention.Normal ? "1" : "0"));

    internal void Bind(string code)
    {
        if (Polling && !Paired && Regex.IsMatch(code, @"\A[0-9A-F]{8}\z")) Send("BIND " + code);
        else Apply("REJECT");
    }

    internal static string? ReadId(string path)
    {
        if (!File.Exists(path) || new FileInfo(path).Length > 80) return null;
        var id = File.ReadAllText(path).Trim();
        return Regex.IsMatch(id, @"\Atunnel_[a-f0-9]{32}\z") ? id : null;
    }

    private static string? FindPython()
    {
        var root = Path.GetPathRoot(Environment.SystemDirectory)!;
        var programs = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Python");
        foreach (var version in new[] { "314", "313", "312", "311", "310" })
        foreach (var folder in new[] { root, programs, Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles) })
        {
            var path = Path.Combine(folder, "Python" + version, "python.exe");
            if (File.Exists(path)) return path;
        }
        return null;
    }

    internal void Start()
    {
        if (Running) return;
        Reset();
        try
        {
            var app = AppContext.BaseDirectory;
            var id = ReadId(Path.Combine(app, "reaper-tunnel.id"));
            if (id == null) { Apply("CONFIG"); return; }
            var executable = Environment.GetEnvironmentVariable("CONSTANTINE_TUNNEL_CLIENT");
            if (string.IsNullOrWhiteSpace(executable))
                executable = Path.Combine(Environment.GetEnvironmentVariable("USERPROFILE") ??
                    Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                    "chatgpt-blender-mcp", "tunnel-client.exe");
            if (!Path.IsPathFullyQualified(executable) || !File.Exists(executable) ||
                new Uri(Path.GetFullPath(executable)).IsUnc) { Apply("CLIENT"); return; }
            var python = FindPython();
            if (python == null) { Apply("PYTHON"); return; }
            var gateway = Path.Combine(app, "adapters", "Reapers-office", "gateway.py");
            if (!File.Exists(gateway)) { Apply("FAILED"); return; }
            var info = new ProcessStartInfo(python)
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardInput = true, RedirectStandardError = true,
                WorkingDirectory = app
            };
            foreach (var arg in new[] { "-I", "-B", gateway, executable, id }) info.ArgumentList.Add(arg);
            // Do not pass unrelated credentials, global MCP targets or tunnel profiles.
            info.Environment.Clear();
            foreach (var name in new[] { "SystemRoot", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "PATH" })
                if (Environment.GetEnvironmentVariable(name) is { } value) info.Environment[name] = value;
            var key = Environment.GetEnvironmentVariable("REAPER_CONTROL_PLANE_API_KEY");
            if (string.IsNullOrWhiteSpace(key)) key = Environment.GetEnvironmentVariable("CONTROL_PLANE_API_KEY");
            if (!string.IsNullOrWhiteSpace(key)) info.Environment["CONTROL_PLANE_API_KEY"] = key;
            var child = Process.Start(info) ?? throw new IOException();
            _process = child;
            child.BeginErrorReadLine();
            child.OutputDataReceived += (_, e) => _updates.Enqueue((child, e.Data));
            child.BeginOutputReadLine();
            Apply("START");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            Dispose();
            Apply("FAILED");
        }
    }

    // Called only by the UI timer. A late line from an older lease cannot change the UI.
    internal void Pump()
    {
        while (_updates.TryDequeue(out var item))
        {
            if (_process != item.Sender) continue;
            if (item.Message != "STOP" && !Apply(item.Message ?? "EXIT")) continue;
            Dispose();
            _notify("");
        }
    }

    internal bool Apply(string line)
    {
        if (Regex.IsMatch(line, @"\ACALL [0-9A-F]{8} [01]{3}\z"))
        {
            var parts = line.Split(' ');
            Receipt = "Код вызова " + parts[1] + "  ·  Метаданные " + parts[2];
            if (Polling) Status = Progress;
            _notify("Получен вызов инструмента. Метаданные " + parts[2] + " (аккаунт, организация, чат)");
            return false;
        }
        if (line == "LIST")
        {
            ListRequested = true;
            if (Polling) Status = Progress;
            _notify("Получен запрос списка инструментов (tools/list)");
            return false;
        }
        if (line == "BOUND") Paired = true;
        if (line == "CLEAR") Question = null;
        if (Paired && Regex.IsMatch(line, @"\ASUB [01]{2}\z"))
        {
            Reply = line[4] == '1';
            Deadline = line[5] == '1';
            if (!Reply) Question = null;
            line = "SUB";
        }
        if (Reply && Regex.IsMatch(line, @"\AQUESTION [a-zA-Z0-9_-]{1,64}\z"))
        {
            Question = line[9..];
            line = "QUESTION";
        }
        var update = line switch
        {
            "CATALOG" => "Получен запрос каталога MCP Events",
            "BOUND" => "Чат привязан. Запроси подписки в том же чате.",
            "REJECT" => "Действие отклонено. Проверь код, срок и разрешения.",
            "CONFLICT" => "Есть другая привязка. Для смены чата сначала отвяжи её.",
            "DENIED" => "Запрос отклонён. Источник или маршрут не совпал.",
            "ROUTEFAIL" => "Подписка отклонена. Проверь чат и фильтр route.",
            "SUB" => $"Подписки обновлены · ответ {(Reply ? "да" : "нет")} · срок {(Deadline ? "да" : "нет")}",
            "QUESTION" => "Получен тестовый вопрос. Выбери один вариант.",
            "CLEAR" => "Тестовый вопрос закрыт",
            "QUEUED" => "Событие принято для отправки",
            "CANCELLED" => "Отправка остановлена",
            "ACCEPTED 0" => "Сервер принял ответ. Жду подтверждения чата.",
            "ACCEPTED 1" => "Сервер принял сигнал срока. Жду подтверждения чата.",
            "ACK 0" => "Привязанный чат подтвердил получение ответа",
            "ACK 1" => "Привязанный чат подтвердил получение сигнала срока",
            "URLFAIL" => "Адрес доставки не разрешён",
            "VERIFYFAIL" => "Проверка адреса доставки не пройдена",
            "SENDFAIL" => "Доставка не подтверждена. Проверь подписку.",
            "STOREFAIL" => "Не удалось обновить защищённое хранилище Windows",
            _ => null
        };
        if (update != null)
        {
            Status = update;
            _notify(update);
            return false;
        }
        var message = line switch
        {
            "CONFIG" => "Нет корректного reaper-tunnel.id рядом с ConHub",
            "PYTHON" => "Не найден Python 3.10–3.14",
            "START" => "Запускаю локальный Reaper MCP…",
            "LOCAL" => "Reaper MCP ответил. Проверяю туннель…",
            "CLIENT" => "Не найден tunnel-client.exe",
            "KEY" => "Не настроен ключ клиента туннеля",
            "LOCAL_FAIL" => "Не отвечает локальный Reaper MCP",
            "WAIT" => "Ожидаю успешный опрос OpenAI…",
            "POLL" => Progress,
            "PROBE" => "Клиент не смог проверить локальный MCP",
            "HEALTH" => "Клиент туннеля не отвечает на проверку состояния",
            "MISMATCH" => "Не совпали туннель или адрес MCP. Проверка остановлена",
            "BLOCKED" => "Windows запретила выход к api.openai.com:443",
            "AUTH" => "OpenAI отклонил доступ. Проверь права ключа на туннель",
            "UNKNOWN" => "Туннель не найден или недоступен для этого аккаунта",
            "TLS" => "Не удалось проверить TLS-соединение с OpenAI",
            "NETWORK" => "Сеть недоступна. Повторяю проверку…",
            "EXPIRED" => "15 минут истекли. Диагностика отключена",
            "UNLINKED" => "Привязка удалена. Останови наблюдение и в чате.",
            "EXIT" => "Клиент завершился до окончания проверки",
            _ => "Не удалось запустить диагностику Reaper"
        };
        if (line == "LOCAL") Local = true;
        Polling = line == "POLL";
        Status = message;
        _notify(message);
        return line is not ("START" or "LOCAL" or "WAIT" or "POLL" or "PROBE" or "NETWORK");
    }

    internal void Reset()
    {
        Dispose();
        Local = false;
        ListRequested = false;
        Receipt = "";
        Status = "Проверка не запускалась";
    }

    public void Dispose()
    {
        Polling = false;
        Paired = Reply = Deadline = false;
        Question = null;
        Receipt = "";
        var process = _process;
        _process = null;
        if (process == null) return;
        try
        {
            if (process.HasExited) return;
            try { process.StandardInput.Close(); } catch (IOException) { }
            if (!process.WaitForExit(350)) process.Kill(entireProcessTree: true);
        }
        catch (Exception ex) when (ex is IOException or InvalidOperationException or System.ComponentModel.Win32Exception) { }
        finally { process.Dispose(); }
    }
}
