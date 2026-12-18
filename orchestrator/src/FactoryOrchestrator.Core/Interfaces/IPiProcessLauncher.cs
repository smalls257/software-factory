namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Launches a single pi subprocess. Real impl applies system prompt, MCP config,
/// and Docker wrapping at launch time — PiSession above this stays I/O-only.
/// </summary>
public interface IPiProcessLauncher
{
    Task<IPiProcessHandle> LaunchAsync(PiLaunchRequest request, CancellationToken ct);
}

/// <summary>Everything the launcher needs to spawn a pi process for one role.
/// Provider/Model are resolved values (role config + caller override merged upstream)
/// — the launcher forwards them verbatim, it does not consult the role registry for
/// what to pass on the command line. RoleConfig is carried separately, only so the
/// launcher can regenerate pi's provider-registry JSON (models.json, tracker #25) —
/// the DB stays the sole source of that file, matching the terminal/PTY path.</summary>
public sealed record PiLaunchRequest(
    Guid ProjectId,
    string Role,
    string SystemPrompt,
    string McpJson,
    string OrchestratorUrl,
    string? Provider,
    string? Model,
    AgentRoleConfig? RoleConfig = null,
    Guid? ConversationId = null);
