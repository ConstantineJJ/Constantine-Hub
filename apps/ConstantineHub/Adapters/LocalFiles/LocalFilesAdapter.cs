using ConstantineHub.Core;

namespace ConstantineHub.Adapters.LocalFiles;

internal sealed class LocalFilesAdapter : TunnelProfileAdapterBase
{
    internal LocalFilesAdapter() : base("constantine-files")
    {
    }

    public override string Id => "local-files";
    public override string DisplayName => "Local Files MCP";

    // tunnel-client main stdio shares one reader. Concurrent workers can consume
    // another request's response and close the shared pipe, as with Godot.
    protected override IReadOnlyList<string> TunnelRunArguments =>
        [.. base.TunnelRunArguments, "--mcp.max-concurrent-requests", "1"];

    private string? _healthFile;
    protected override bool UsesTemporaryListener => _healthFile is not null;

    protected override IReadOnlyList<string> LaunchArguments(TunnelRuntimeStatus initial)
    {
        ClearEndpoint();
        if (initial.State != TunnelRuntimeState.ForeignListener) return TunnelRunArguments;
        Log(initial.Message);
        _healthFile = Path.Combine(Path.GetTempPath(), $"conhub-files-{Guid.NewGuid():N}.url");
        return [.. TunnelRunArguments, "--health.listen-addr", "127.0.0.1:0", "--health.url-file", _healthFile];
    }

    protected override Task<TunnelRuntimeStatus> ProbeTunnelAsync(CancellationToken token)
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

    public override async Task StopAsync(CancellationToken cancellationToken = default)
    {
        await base.StopAsync(cancellationToken);
        ClearEndpoint();
    }

    public override void Dispose()
    {
        base.Dispose();
        if (!OwnsRunningTunnel) ClearEndpoint();
    }

    private void ClearEndpoint()
    {
        if (_healthFile is not { } path) return;
        _healthFile = null;
        try { File.Delete(path); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        { Log("Could not remove temporary health file: " + ex.Message); }
    }

    internal LocalFilesSummary SettingsSummary => LocalFilesSettingsStore.GetSummary();

    public override async Task StartAsync(CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        _ = LocalFilesSettingsStore.LoadRules();
        await base.StartAsync(cancellationToken);
    }

    protected override Task<IReadOnlyDictionary<string, string>> GetAdditionalDetailsAsync(
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var summary = SettingsSummary;
        IReadOnlyDictionary<string, string> details = new Dictionary<string, string>
        {
            ["Config"] = LocalFilesSettingsStore.ConfigPath,
            ["Config valid"] = summary.ConfigValid ? "yes" : "no",
            ["Allowed roots"] = summary.RootCount.ToString(),
            ["Write enabled"] = summary.AnyWrite ? "yes" : "no",
            ["Delete enabled"] = summary.AnyDelete ? "yes" : "no"
        };
        return Task.FromResult(details);
    }
}
