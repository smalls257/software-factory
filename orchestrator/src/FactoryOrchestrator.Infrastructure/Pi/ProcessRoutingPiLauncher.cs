using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// Routes <see cref="IPiProcessLauncher"/> launches to the host-local CLI bridge launcher
/// when the provider is declared a host-CLI provider, or when <c>local_runtime.use_for_chat</c>
/// is enabled for default sessions or declared chat providers; delegates everything else to the
/// fallback <see cref="ProcessPiLauncher"/>. Which provider ids count as host-CLI or chat providers
/// is registry-side data (factory settings), never a vendor list in this class, so a new provider
/// routes correctly without a code change.
/// </summary>
public sealed class ProcessRoutingPiLauncher(
    IPiProcessLauncher fallbackLauncher,
    IPiProcessLauncher hostCliLauncher,
    IFactorySettingsRepository settings,
    ILogger<ProcessRoutingPiLauncher> logger) : IPiProcessLauncher
{
    public const string UseLocalForChatKey = "local_runtime.use_for_chat";
    public const string HostCliProvidersKey = "local_runtime.host_cli_providers";
    public const string ChatProvidersKey = "local_runtime.chat_providers";

    // The engine-neutral ids that always mean "the host CLI"; vendor ids are configured, not coded.
    private static readonly string[] BuiltInHostCliProviders = ["local_cli", "local-cli"];

    public async Task<IPiProcessHandle> LaunchAsync(PiLaunchRequest request, CancellationToken ct)
    {
        var routing = await DecideRouteAsync(request, ct);
        if (!routing.IsSuccess)
            throw new InvalidOperationException(routing.Error);
        logger.LogDebug(
            "Routing chat session launch for project={ProjectId} role={Role} provider={Provider} useHostBridge={UseHostBridge}",
            request.ProjectId, request.Role, request.Provider ?? "default", routing.Value);

        return routing.Value
            ? await hostCliLauncher.LaunchAsync(request, ct)
            : await fallbackLauncher.LaunchAsync(request, ct);
    }

    private async Task<Result<bool>> DecideRouteAsync(PiLaunchRequest request, CancellationToken ct)
    {
        var providerRecord = request.RoleConfig?.Provider;
        if (providerRecord is not null && string.IsNullOrWhiteSpace(providerRecord.AgentProvider))
            return Result.Failure<bool>($"Provider '{providerRecord.Id}' declares no agent_provider; cannot route the launch.");

        var provider = Normalize(request.Provider);
        var roleProvider = Normalize(providerRecord?.AgentProvider);
        var hostCli = await ReadSetAsync(HostCliProvidersKey, ct);
        hostCli.UnionWith(BuiltInHostCliProviders);
        if (hostCli.Contains(provider) || hostCli.Contains(roleProvider))
            return Result.Success(true);

        return Result.Success(await RoutesChatToHostAsync(provider, ct));
    }

    private async Task<bool> RoutesChatToHostAsync(string provider, CancellationToken ct)
    {
        var rawSetting = await settings.GetAsync(UseLocalForChatKey, ct);
        if (!string.Equals(rawSetting, "true", StringComparison.OrdinalIgnoreCase))
            return false;
        if (provider.Length == 0)
            return true;
        return (await ReadSetAsync(ChatProvidersKey, ct)).Contains(provider);
    }

    private async Task<HashSet<string>> ReadSetAsync(string key, CancellationToken ct)
    {
        var raw = await settings.GetAsync(key, ct) ?? "";
        var entries = raw.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        return new HashSet<string>(entries.Select(Normalize), StringComparer.Ordinal);
    }

    private static string Normalize(string? provider) => provider?.Trim().ToLowerInvariant() ?? "";
}
