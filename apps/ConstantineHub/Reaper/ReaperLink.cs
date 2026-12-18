using System.Diagnostics;
using System.Collections.Concurrent;
using System.Text.RegularExpressions;

namespace ConstantineHub.Reaper;

// An explicit diagnostic lease. No access to adapters, replies, files or the avatar.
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
    private string Progress => Receipt.Length > 0
        ? "Вызов получен. Сверь код с ответом в чате."
        : ListRequested ? "Список инструментов запрошен. Жду вызова."
        : "Опрос OpenAI успешен. Вызова пока нет.";

    internal ReaperLink(Action<string> notify) => _notify = notify;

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
            Receipt = "Код вызова " + parts[1] + "  ·  Метаданные " + parts[2] + "  ·  Источник не подтверждён";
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
