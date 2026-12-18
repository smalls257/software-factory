namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// One model entry from a provider's registry-declared catalog (context-service
/// `providers.available_models`). ContextWindow is model-specific — a provider-wide
/// value would understate every model but one — so it travels per entry, never as a
/// single provider-level default.
/// </summary>
public record ProviderModelInfo(string Id, int? ContextWindow);

/// <summary>
/// Resolved provider configuration embedded in an agent role config.
/// Carries the agent backend provider identifier and any env vars to inject into the subprocess.
/// AvailableModels defaults empty for callers that construct this without the DB's model
/// catalog (e.g. existing unit tests) — it is only required by callers that generate a
/// pi provider registry (see PiModelsJsonBuilder).
/// </summary>
public record ProviderConfig(
    string Id,
    string AgentProvider,
    Dictionary<string, string> EnvVars,
    List<ProviderModelInfo> AvailableModels = null!)
{
    public List<ProviderModelInfo> AvailableModels { get; init; } = AvailableModels ?? [];
}

/// <summary>
/// Role configuration fetched from the context service. Defines execution parameters
/// and trigger conditions for each agent role.
/// </summary>
public record AgentRoleConfig(
    string Role,
    string DisplayName,
    string SystemPrompt,
    List<string> AllowedMcpServers,
    string Model,
    int MaxTokens,
    int TimeoutSeconds,
    bool IsActive,
    Dictionary<string, bool> TriggerConfig,
    ProviderConfig? Provider = null);

/// <summary>
/// Fetches agent role definitions from the context service.
/// The context service is the single source of truth for role configuration.
/// </summary>
public interface IAgentConfigClient
{
    Task<AgentRoleConfig?> GetRoleConfigAsync(string role, CancellationToken ct = default);
    Task<IReadOnlyList<AgentRoleConfig>> ListRoleConfigsAsync(CancellationToken ct = default);
}
