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
