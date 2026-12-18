using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/settings")]
public class SettingsController(
    IFactorySettingsRepository settings,
    ILogger<SettingsController>? logger = null,
    ILocalRuntimeBridge? localRuntimeBridge = null,
    IPiSessionPool? sessionPool = null,
    IGitHubAppTokenProvider? tokenProvider = null,
    IConfiguration? configuration = null) : ControllerBase
{
    public const string WritebackEnabledKey = "tracker.writeback_enabled";
    public const string CloudRegionKey = "cloud.default_region";
    public const string OidcRoleArnKey = "cloud.oidc_role_arn";
    public const string DefaultSandboxModeKey = PlacementSettings.SandboxDefaultModeKey;
    public const string UseLocalForChatKey = "local_runtime.use_for_chat";
    public const string HelperProviderKey = "helper.provider";
    public const string ActionsTokenConfigKey = "FACTORY_GITHUB_ACTIONS_TOKEN";

    [HttpGet("platform")]
    public async Task<IActionResult> GetPlatform(CancellationToken ct = default)
    {
        logger?.LogInformation("GET /api/settings/platform");
        var all = await settings.GetAllAsync(ct);
        return Ok(SettingsMapper.BuildPlatformResponse(all));
    }

    [HttpPut("platform")]
    public async Task<IActionResult> PutPlatform(
        [FromBody] PlatformSettingsRequest req, CancellationToken ct = default)
    {
        logger?.LogInformation(
            "PUT /api/settings/platform writebackEnabled={WritebackEnabled} cloudRegion={CloudRegion} defaultSandboxMode={DefaultSandboxMode}",
            req.WritebackEnabled, req.CloudRegion, req.DefaultSandboxMode);
        var refusal = SettingsMapper.ValidateDefaultEngines(req.DefaultEngines, await settings.GetAllAsync(ct));
        if (refusal is not null)
            return BadRequest(new { error = refusal });
        await PersistPlatformSettingsAsync(req, ct);
        return Ok(SettingsMapper.BuildPlatformResponse(await settings.GetAllAsync(ct)));
    }

    [HttpGet("local-runtime")]
    public async Task<IActionResult> GetLocalRuntime(CancellationToken ct = default)
    {
        logger?.LogInformation("GET /api/settings/local-runtime");
        var all = await settings.GetAllAsync(ct);
        var health = await ProbeLocalRuntimeAsync(ct);
        return Ok(SettingsMapper.BuildLocalRuntimeResponse(all, health));
    }

    [HttpPut("local-runtime")]
    public async Task<IActionResult> PutLocalRuntime(
        [FromBody] LocalRuntimeSettingsRequest req, CancellationToken ct = default)
    {
        var enabled = req.UseLocalCliForChat ?? req.UseLocalClaudeForChat ?? false;
        logger?.LogInformation("PUT /api/settings/local-runtime useLocalCliForChat={UseLocalCliForChat}", enabled);
        await PersistLocalRuntimeAsync(enabled, ct);
        if (sessionPool is not null)
            await sessionPool.EvictWhereAsync(_ => true);
        return Ok(SettingsMapper.BuildLocalRuntimeResponse(await settings.GetAllAsync(ct), await ProbeLocalRuntimeAsync(ct)));
    }

    // Read-only on purpose: the orchestrator's GitHub identity is env config, so Studio can show it
    // but never set a PAT or swap modes (F-08).
    [HttpGet("github-auth")]
    public IActionResult GetGitHubAuth()
    {
        logger?.LogInformation("GET /api/settings/github-auth");
        return tokenProvider is null
            ? Ok(new GitHubAuthSettingsResponse("auto", "unconfigured", false, false))
            : Ok(SettingsMapper.BuildGitHubAuthResponse(tokenProvider));
    }

    private async Task PersistLocalRuntimeAsync(bool enabled, CancellationToken ct)
    {
        await settings.SetAsync(UseLocalForChatKey, enabled ? "true" : "false", ct);
        if (enabled)
        {
            await settings.SetAsync(HelperProviderKey, "claude-code", ct);
            return;
        }

        if (SettingsMapper.IsLocalHelperProvider(await settings.GetAsync(HelperProviderKey, ct)))
            await settings.SetAsync(HelperProviderKey, "", ct);
    }

    private Task<LocalRuntimeHealth> ProbeLocalRuntimeAsync(CancellationToken ct) =>
        localRuntimeBridge is not null
            ? localRuntimeBridge.GetHealthAsync(ct)
            : Task.FromResult(new LocalRuntimeHealth(false, false, null, HttpLocalRuntimeBridge.DefaultBridgeUrl));

    private async Task PersistPlatformSettingsAsync(PlatformSettingsRequest req, CancellationToken ct)
    {
        if (req.WritebackEnabled.HasValue)
            await settings.SetAsync(WritebackEnabledKey, req.WritebackEnabled.Value ? "true" : "false", ct);
        if (req.CloudRegion is not null)
            await settings.SetAsync(CloudRegionKey, SettingsMapper.NonEmptyOrDefault(req.CloudRegion, "us-east-1"), ct);
        if (req.OidcRoleArn is not null)
            await settings.SetAsync(OidcRoleArnKey, req.OidcRoleArn.Trim(), ct);
        if (req.DefaultSandboxMode is not null)
            await settings.SetAsync(DefaultSandboxModeKey, SettingsMapper.NonEmptyOrDefault(req.DefaultSandboxMode, "Docker"), ct);
        foreach (var (mode, engine) in SettingsMapper.RequestedByMode(req.DefaultEngines))
            await settings.SetAsync(PlacementSettings.EngineDefaultKey(mode), engine, ct);
    }

    [HttpGet("github-actions")]
    public async Task<IActionResult> GetGitHubActions(CancellationToken ct)
    {
        logger?.LogInformation("GET /api/settings/github-actions");
        var all = await settings.GetAllAsync(ct);
        return Ok(new
        {
            factoryUrl = all.GetValueOrDefault("github.factory_url", ""),
            factoryTokenSet = !string.IsNullOrEmpty(configuration?[ActionsTokenConfigKey]),
            runnerLabel = all.GetValueOrDefault("github.runner_label", "self-hosted"),
        });
    }

    [HttpGet("helper")]
    public async Task<IActionResult> GetHelper(CancellationToken ct)
    {
        logger?.LogInformation("GET /api/settings/helper");
        var all = await settings.GetAllAsync(ct);
        return Ok(new
        {
            provider = all.GetValueOrDefault(HelperProviderKey, ""),
            model    = all.GetValueOrDefault("helper.model", ""),
        });
    }

    [HttpPut("helper")]
    public async Task<IActionResult> PutHelper([FromBody] HelperSettingsRequest req, CancellationToken ct)
    {
        logger?.LogInformation("PUT /api/settings/helper provider={Provider} model={Model}", req.Provider, req.Model);
        await settings.SetAsync(HelperProviderKey, req.Provider?.Trim() ?? "", ct);
        await settings.SetAsync("helper.model", req.Model?.Trim() ?? "", ct);
        return NoContent();
    }

    // A token sent here used to be stored in the database. Refusing loudly beats ignoring it: the
    // caller would otherwise believe the token was saved.
    [HttpPut("github-actions")]
    public async Task<IActionResult> PutGitHubActions([FromBody] GitHubActionsSettingsRequest req, CancellationToken ct)
    {
        logger?.LogInformation("PUT /api/settings/github-actions runnerLabel={RunnerLabel}", req.RunnerLabel);
        if (!string.IsNullOrWhiteSpace(req.FactoryToken))
            return BadRequest(new { error = $"the Actions token is set in the orchestrator environment ({ActionsTokenConfigKey}), not through this API" });
        if (!string.IsNullOrWhiteSpace(req.FactoryUrl))
            await settings.SetAsync("github.factory_url", req.FactoryUrl.Trim(), ct);
        if (!string.IsNullOrWhiteSpace(req.RunnerLabel))
            await settings.SetAsync("github.runner_label", req.RunnerLabel.Trim(), ct);
        return NoContent();
    }
}
