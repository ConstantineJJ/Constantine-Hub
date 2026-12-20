using System.Text.Json;

namespace ConstantineHub.Core;

internal abstract class TunnelProfileAdapterBase : IHubAdapter, IDisposable
{
    private readonly ManagedProcess _ownedTunnel;
    private int _stdioExited;
    private int _recovering;
    private readonly StdioRecoveryBudget _recoveryBudget = new();

    protected TunnelProfileAdapterBase(string profileName)
    {
        ProfileName = profileName;
        _ownedTunnel = new ManagedProcess(ObserveTunnelLog);
        _ownedTunnel.Started += () => Interlocked.Exchange(ref _stdioExited, 0);
    }

    protected string ProfileName { get; }
    protected virtual IReadOnlyList<string> TunnelRunArguments => ["run", "--profile", ProfileName];
    protected bool OwnsRunningTunnel => _ownedTunnel.IsRunning;
    protected int? OwnedTunnelPid => _ownedTunnel.ProcessId;

    public abstract string Id { get; }
    public abstract string DisplayName { get; }

    internal event Action<string>? LogLine;

    protected void Log(string message)
        => LogLine?.Invoke($"[{DateTime.Now:HH:mm:ss}] {DisplayName}: {message}");

    private void ObserveTunnelLog(string message)
    {
        // Only the current process's structured terminal event is authoritative.
        // Tool errors and transient network failures must not poison readiness.
        if (message.StartsWith('{'))
        {
            try
            {
                using var document = JsonDocument.Parse(message);
                var root = document.RootElement;
                if (root.ValueKind == JsonValueKind.Object &&
                    root.TryGetProperty("component", out var component) && component.ValueKind == JsonValueKind.String && component.ValueEquals("mcpclient") &&
                    root.TryGetProperty("transport", out var transport) && transport.ValueKind == JsonValueKind.String && transport.ValueEquals("stdio") &&
                    root.TryGetProperty("msg", out var msg) && msg.ValueKind == JsonValueKind.String &&
                    msg.ValueEquals("stdio MCP command exited; tunnel-client remains running in degraded mode"))
                    Interlocked.Exchange(ref _stdioExited, 1);
            }
            catch (JsonException) { }
        }
        Log(message);
    }

    private string? _healthFile;
    private bool UsesTemporaryListener => _healthFile is not null;

    private IReadOnlyList<string> LaunchArguments(TunnelRuntimeStatus initial)
    {
        ClearEndpoint();
        if (initial.State != TunnelRuntimeState.ForeignListener) return TunnelRunArguments;
        Log(initial.Message);
        _healthFile = Path.Combine(Path.GetTempPath(), $"conhub-{Id}-{Guid.NewGuid():N}.url");
        return [.. TunnelRunArguments, "--health.listen-addr", "127.0.0.1:0", "--health.url-file", _healthFile];
    }

    protected Task<TunnelRuntimeStatus> ProbeTunnelAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        TunnelProfile profile;
        try { profile = TunnelProfile.Load(ProfileName); }
        catch (Exception ex) { return Task.FromResult(new TunnelRuntimeStatus(TunnelRuntimeState.InvalidProfile, ex.Message)); }

        if (_healthFile is { } file && OwnedTunnelPid is int pid)
        {
            // The child binds port 0 itself. Never follow an arbitrary URL from a file.
            var port = HealthListener.ReadPort(file);
            if (port == 0)
                return Task.FromResult(new TunnelRuntimeStatus(TunnelRuntimeState.Stopped, "Waiting for health endpoint.", profile));
            if (HealthListener.Owner(port) != pid)
                return Task.FromResult(new TunnelRuntimeStatus(TunnelRuntimeState.Occupied,
                    $"Health port {port} is not owned by the launched tunnel.", profile));
            profile = profile with { ListenAddress = $"127.0.0.1:{port}", HealthPort = port };
        }
        else if (!OwnsRunningTunnel && HealthListener.KnownConflict(profile.HealthPort) is { } owner)
        {
            return Task.FromResult(new TunnelRuntimeStatus(TunnelRuntimeState.ForeignListener,
                $"Port {profile.HealthPort} belongs to {owner}. Start will use a temporary loopback port.", profile));
        }
        return TunnelRuntimeProbe.ProbeAsync(profile, token);
    }

    private void ClearEndpoint()
    {
        if (_healthFile is not { } path) return;
        _healthFile = null;
        try { File.Delete(path); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        { Log("Could not remove temporary health file: " + ex.Message); }
    }

    private async Task<TunnelRuntimeStatus> ProbeRuntimeAsync(CancellationToken token)
    {
        var runtime = await ProbeTunnelAsync(token);
        return runtime.State == TunnelRuntimeState.RunningExpected && _ownedTunnel.IsRunning && Volatile.Read(ref _stdioExited) != 0
            ? runtime with { State = TunnelRuntimeState.McpUnavailable,
                Message = "Tunnel is running, but its current stdio MCP command reported exit. Restart the tunnel to restore MCP calls." }
            : runtime;
    }

    public virtual async Task<AdapterStatus> GetStatusAsync(CancellationToken cancellationToken = default)
    {
        var runtime = await ProbeRuntimeAsync(cancellationToken);
        var details = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["Profile"] = ProfileName,
            ["Owned PID"] = OwnedTunnelPid?.ToString() ?? "—"
        };
        if (runtime.Profile is not null)
        {
            details["Tunnel"] = runtime.Profile.TunnelId;
            details["Health"] = runtime.Profile.ListenAddress;
            details["MCP"] = runtime.Profile.McpCommand;
        }

        foreach (var pair in await GetAdditionalDetailsAsync(cancellationToken))
            details[pair.Key] = pair.Value;

        return runtime.State switch
        {
            TunnelRuntimeState.InvalidProfile => new(
                Id, DisplayName, AdapterState.NotConfigured, runtime.Message, details),
            TunnelRuntimeState.ForeignListener => new(
                Id, DisplayName, AdapterState.Stopped, runtime.Message, details),
            TunnelRuntimeState.Stopped when _ownedTunnel.IsRunning => new(
                Id, DisplayName, AdapterState.Starting, "Owned tunnel process is starting.", details),
            TunnelRuntimeState.Stopped => new(
                Id, DisplayName, AdapterState.Stopped, "Tunnel stopped.", details),
            TunnelRuntimeState.RunningExpected when _ownedTunnel.IsRunning => new(
                Id, DisplayName, AdapterState.Running, "Tunnel ready (Hub-owned).", details),
            TunnelRuntimeState.RunningExpected => new(
                Id, DisplayName, AdapterState.External, "Tunnel ready (managed outside Hub).", details),
            TunnelRuntimeState.Occupied or TunnelRuntimeState.McpUnavailable => new(
                Id, DisplayName, AdapterState.Degraded, runtime.Message, details),
            _ => new(Id, DisplayName, AdapterState.Failed, runtime.Message, details)
        };
    }

    // Called by the Blender timer only. Never invoke an adapter's application launcher.
    internal async Task CheckExitedStdioAsync()
    {
        if (Volatile.Read(ref _stdioExited) == 0 || OwnedTunnelPid is not int pid ||
            Interlocked.Exchange(ref _recovering, 1) != 0) return;
        try
        {
            await StartTunnelAsync(CancellationToken.None, pid);
        }
        catch (Exception ex) { Log("Automatic stdio recovery failed: " + ex.Message); }
        finally { Volatile.Write(ref _recovering, 0); }
    }

    public virtual Task StartAsync(CancellationToken cancellationToken = default)
        => StartTunnelAsync(cancellationToken, null);

    private async Task StartTunnelAsync(CancellationToken cancellationToken, int? recoveryPid)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var initial = await ProbeRuntimeAsync(cancellationToken);
        cancellationToken.ThrowIfCancellationRequested();
        if (recoveryPid.HasValue)
        {
            // A manual stop or replacement during the probe takes precedence.
            if (OwnedTunnelPid != recoveryPid || Volatile.Read(ref _stdioExited) == 0 ||
                initial.State != TunnelRuntimeState.McpUnavailable ||
                !_recoveryBudget.TryTake(Environment.TickCount64)) return;
            Log($"Automatic stdio recovery for owned PID {recoveryPid} (limit 3 per 5 minutes).");
        }
        if (initial.State == TunnelRuntimeState.RunningExpected)
        {
            Log(_ownedTunnel.IsRunning
                ? "Tunnel is already ready and Hub-owned."
                : "Compatible external tunnel detected; adopting status without taking process ownership.");
            return;
        }

        if (initial.State == TunnelRuntimeState.InvalidProfile)
            throw new InvalidOperationException(initial.Message);
        if (initial.State == TunnelRuntimeState.Occupied)
            throw new InvalidOperationException(initial.Message);
        if (initial.State == TunnelRuntimeState.McpUnavailable)
        {
            if (!_ownedTunnel.IsRunning) throw new ExternalTunnelControlException(DisplayName);
            Log("MCP server exited or became unavailable; restarting the Hub-owned tunnel.");
            await StopOwnedTunnelAsync(cancellationToken);
            // Re-evaluate the configured port after releasing this generation's endpoint.
            initial = await ProbeRuntimeAsync(cancellationToken);
            if (initial.State is not (TunnelRuntimeState.Stopped or TunnelRuntimeState.ForeignListener))
                throw new InvalidOperationException(initial.Message);
        }
        if (_ownedTunnel.IsRunning)
        {
            Log("Owned tunnel process is already running; waiting for readiness.");
        }
        else
        {
            var apiKey = Environment.GetEnvironmentVariable("CONTROL_PLANE_API_KEY");
            if (string.IsNullOrWhiteSpace(apiKey))
                throw new InvalidOperationException(
                    "CONTROL_PLANE_API_KEY is missing. Set it in Windows and restart ConHub..");

            var executable = ExecutableLocator.FindTunnelClient()
                ?? throw new FileNotFoundException(
                    "tunnel-client.exe was not found. Set CONSTANTINE_TUNNEL_CLIENT or install it in the known local path.");

            cancellationToken.ThrowIfCancellationRequested();
            if (!_ownedTunnel.Start(executable, LaunchArguments(initial)))
                throw new InvalidOperationException("tunnel-client process could not be started.");
        }

        var deadline = DateTime.UtcNow + TimeSpan.FromSeconds(12);
        TunnelRuntimeStatus? last = null;
        while (DateTime.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            await Task.Delay(350, cancellationToken);
            last = await ProbeRuntimeAsync(cancellationToken);
            if (last.State == TunnelRuntimeState.RunningExpected)
            {
                Log(UsesTemporaryListener ? $"Tunnel reached ready state on {last.Profile?.ListenAddress}." : "Tunnel reached ready state.");
                return;
            }

            if (!_ownedTunnel.IsRunning)
                throw new InvalidOperationException(
                    "tunnel-client exited before readiness. Last probe: " + last.Message);
            if (last.State == TunnelRuntimeState.InvalidProfile)
                throw new InvalidOperationException(last.Message);
        }

        throw new TimeoutException(
            "tunnel-client is still running but readiness was not confirmed within 12 seconds. Last probe: " +
            (last?.Message ?? "no result"));
    }

    public virtual Task StopAsync(CancellationToken cancellationToken = default)
        => StopOwnedTunnelAsync(cancellationToken);

    private Task StopOwnedTunnelAsync(CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (_ownedTunnel.IsRunning)
        {
            _ownedTunnel.Stop();
            Log("Stopped Hub-owned tunnel.");
        }
        else
        {
            Log("No Hub-owned tunnel to stop. Any compatible external tunnel is left untouched.");
        }
        ClearEndpoint();
        return Task.CompletedTask;
    }

    public virtual async Task RestartAsync(CancellationToken cancellationToken = default)
    {
        if (_ownedTunnel.IsRunning)
            await StopAsync(cancellationToken);
        else
        {
            var current = await ProbeTunnelAsync(cancellationToken);
            if (current.State is TunnelRuntimeState.RunningExpected or TunnelRuntimeState.McpUnavailable)
                throw new ExternalTunnelControlException(DisplayName);
        }

        await StartAsync(cancellationToken);
    }

    public virtual async Task<string> DoctorAsync(CancellationToken cancellationToken = default)
    {
        var executable = ExecutableLocator.FindTunnelClient()
            ?? throw new FileNotFoundException("tunnel-client.exe was not found.");

        var current = await ProbeTunnelAsync(cancellationToken);
        var arguments = new List<string> { "doctor", "--profile", ProfileName, "--explain" };
        if (current.State is TunnelRuntimeState.RunningExpected or TunnelRuntimeState.McpUnavailable or TunnelRuntimeState.ForeignListener)
            arguments.AddRange(["--health.listen-addr", "127.0.0.1:0"]);

        var result = await ProcessCapture.RunAsync(executable, arguments, cancellationToken);
        var note = current.State == TunnelRuntimeState.ForeignListener ? current.Message + Environment.NewLine : "";
        return $"{note}Exit code: {result.ExitCode}{Environment.NewLine}{result.Output}";
    }

    protected virtual Task<IReadOnlyDictionary<string, string>> GetAdditionalDetailsAsync(
        CancellationToken cancellationToken)
        => Task.FromResult<IReadOnlyDictionary<string, string>>(
            new Dictionary<string, string>());

    public virtual void Dispose()
    {
        _ownedTunnel.Dispose();
        if (!OwnsRunningTunnel) ClearEndpoint();
    }
}

internal sealed class StdioRecoveryBudget
{
    private readonly Queue<long> _attempts = new();
    private long _nextAttempt;

    internal bool TryTake(long now)
    {
        if (now < _nextAttempt) return false;
        while (_attempts.TryPeek(out var oldest) && now - oldest >= 300_000)
            _attempts.Dequeue();
        if (_attempts.Count >= 3) return false;
        _attempts.Enqueue(now);
        _nextAttempt = now + 15_000;
        return true;
    }
}
