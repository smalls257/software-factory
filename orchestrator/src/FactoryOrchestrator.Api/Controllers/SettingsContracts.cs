using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;

namespace FactoryOrchestrator.Api.Controllers;

public record GitHubActionsSettingsRequest(string? FactoryUrl, string? FactoryToken, string? RunnerLabel);
public record HelperSettingsRequest(string? Provider, string? Model);
public record PlatformSettingsRequest(
    bool? WritebackEnabled = null, string? CloudRegion = null,
    string? OidcRoleArn = null, string? DefaultSandboxMode = null, DefaultEngines? DefaultEngines = null);
public record PlatformSettingsResponse(
    bool WritebackEnabled, string CloudRegion, string OidcRoleArn, string DefaultSandboxMode,
    DefaultEngines DefaultEngines, IReadOnlyList<EngineOption> Engines);
/// The platform default engine per sandbox mode; null on a request means "leave that mode alone".
public record DefaultEngines(string? Docker = null, string? Local = null, string? Codespaces = null);
public record EngineOption(string Id, string Label);
public record LocalRuntimeSettingsRequest(bool? UseLocalCliForChat = null, bool? UseLocalClaudeForChat = null);
public record LocalRuntimeSettingsResponse(
    bool BridgeReachable, bool CliInstalled, string? Version, string BridgeUrl,
    bool UseLocalClaudeForChat, bool UseLocalCliForChat);
public record GitHubAuthSettingsResponse(
    string ConfiguredMode,
    string ActiveMode,
    bool HasEnvPat,
    bool HasAppCredentials);

public static class SettingsMapper
{
    public static PlatformSettingsResponse BuildPlatformResponse(Dictionary<string, string> all)
    {
        var writebackEnabled = !all.TryGetValue(SettingsController.WritebackEnabledKey, out var wb)
            || !bool.TryParse(wb, out var parsedWb)
            || parsedWb;
        var cloudRegion = NonEmptyOrDefault(all.GetValueOrDefault(SettingsController.CloudRegionKey), "us-east-1");
        var oidcRoleArn = all.GetValueOrDefault(SettingsController.OidcRoleArnKey, "");
        var defaultSandboxMode = NonEmptyOrDefault(all.GetValueOrDefault(SettingsController.DefaultSandboxModeKey), "Docker");
        return new PlatformSettingsResponse(
            writebackEnabled, cloudRegion, oidcRoleArn, defaultSandboxMode,
            BuildDefaultEngines(all), BuildEngineOptions(all));
    }

    // Empty when a row is missing: the response reports what is stored, never a code default.
    private static DefaultEngines BuildDefaultEngines(Dictionary<string, string> all) => new(
        all.GetValueOrDefault(PlacementSettings.EngineDefaultKey("docker"), ""),
        all.GetValueOrDefault(PlacementSettings.EngineDefaultKey("local"), ""),
        all.GetValueOrDefault(PlacementSettings.EngineDefaultKey("codespaces"), ""));

    public static IReadOnlyList<EngineOption> BuildEngineOptions(IReadOnlyDictionary<string, string> all) =>
        PlacementSettings.EngineLabels(all).OrderBy(kv => kv.Key).Select(kv => new EngineOption(kv.Key, kv.Value)).ToList();

    /// Each named mode's engine must be one the platform offers; a typo here would otherwise
    /// refuse every later run on that mode.
    public static string? ValidateDefaultEngines(DefaultEngines? requested, IReadOnlyDictionary<string, string> all)
    {
        var offered = PlacementSettings.EngineLabels(all).Keys;
        var unknown = RequestedByMode(requested).Where(pair => !offered.Contains(pair.Engine)).ToList();
        return unknown.Count == 0
            ? null
            : $"unknown engine '{unknown[0].Engine}' for {unknown[0].Mode}; expected one of [{string.Join(", ", offered.Order())}]";
    }

    public static IEnumerable<(string Mode, string Engine)> RequestedByMode(DefaultEngines? requested)
    {
        if (requested is null) yield break;
        var byMode = new (string Mode, string? Engine)[]
        {
            ("docker", requested.Docker), ("local", requested.Local), ("codespaces", requested.Codespaces),
        };
        foreach (var (mode, engine) in byMode)
            if (!string.IsNullOrWhiteSpace(engine))
                yield return (mode, engine.Trim().ToLowerInvariant());
    }

    public static LocalRuntimeSettingsResponse BuildLocalRuntimeResponse(
        Dictionary<string, string> all, LocalRuntimeHealth health)
    {
        var useLocal = all.TryGetValue(SettingsController.UseLocalForChatKey, out var raw) && bool.TryParse(raw, out var flag)
            ? flag
            : IsLocalHelperProvider(all.GetValueOrDefault(SettingsController.HelperProviderKey));
        return new LocalRuntimeSettingsResponse(
            health.BridgeReachable, health.CliInstalled, health.Version, health.BridgeUrl, useLocal, useLocal);
    }

    public static bool IsLocalHelperProvider(string? provider) =>
        provider?.Trim().ToLowerInvariant() is "claude-code" or "claude_code" or "local_cli" or "local-cli";

    public static string NonEmptyOrDefault(string? value, string fallback) =>
        string.IsNullOrWhiteSpace(value) ? fallback : value.Trim();

    public static GitHubAuthSettingsResponse BuildGitHubAuthResponse(IGitHubAppTokenProvider tokenProvider) =>
        new(
            ConfiguredMode: tokenProvider.ConfiguredAuthMode,
            ActiveMode: tokenProvider.GetAuthMode(),
            HasEnvPat: tokenProvider.HasEnvPat,
            HasAppCredentials: tokenProvider.HasAppCredentials);
}
