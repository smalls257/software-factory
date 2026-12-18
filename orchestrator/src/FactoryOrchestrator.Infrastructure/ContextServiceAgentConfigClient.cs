using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Caching.Memory;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure;

/// <summary>
/// Fetches agent role configurations from the context service REST API.
/// Results are cached for 60 seconds to avoid hammering the service on every invocation.
/// A 404 (role not configured) returns null; any other failure — a 5xx, a connection
/// error — throws, since that is context-service being broken, not the role being
/// unconfigured, and callers must not conflate the two (tracker #56).
/// </summary>
public class ContextServiceAgentConfigClient(
    HttpClient httpClient,
    IMemoryCache cache,
    ILogger<ContextServiceAgentConfigClient> logger) : IAgentConfigClient
{
    private static readonly TimeSpan CacheTtl = TimeSpan.FromSeconds(60);
    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        PropertyNameCaseInsensitive = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public async Task<AgentRoleConfig?> GetRoleConfigAsync(string role, CancellationToken ct = default)
    {
        var cacheKey = $"agent-config:{role}";
        if (cache.TryGetValue(cacheKey, out AgentRoleConfig? cached))
            return cached;

        var response = await httpClient.GetAsync($"/agents/{role}", ct);
        if (response.StatusCode == System.Net.HttpStatusCode.NotFound)
            return null;

        await ThrowIfRoleConfigFetchFailedAsync(role, response, ct);

        // A literal `null` body on a 200 is not the same as a 404: it means
        // context-service itself is misbehaving. Falling through as null here
        // would reintroduce the exact ambiguity tracker #56 removed, so this
        // throws rather than returning a value indistinguishable from
        // "role not configured".
        var dto = await response.Content.ReadFromJsonAsync<AgentProfileDto>(JsonOpts, ct)
            ?? throw new JsonException(
                $"context-service returned 200 with a literal null body fetching role config for '{role}'");

        if (dto.Provider is null)
            await AddModelBindingAsync(dto, ct);

        var config = dto.ToRoleConfig();
        cache.Set(cacheKey, config, CacheTtl);
        return config;
    }

    // Chat agents are started by the orchestrator, not the worker, so nothing else resolves their
    // model. A 404 here means the context-service predates the endpoint: the role stays unbound.
    private async Task AddModelBindingAsync(AgentProfileDto dto, CancellationToken ct)
    {
        var response = await httpClient.GetAsync($"/agents/{dto.Role}/model-binding", ct);
        if (response.StatusCode == System.Net.HttpStatusCode.NotFound)
        {
            logger.LogWarning("No model binding for chat role {Role}: context-service has no binding endpoint; the role stays unbound", dto.Role);
            return;
        }

        await ThrowIfRoleConfigFetchFailedAsync(dto.Role, response, ct);
        if (await response.Content.ReadFromJsonAsync<ModelBindingDto>(JsonOpts, ct) is not { } binding)
        {
            logger.LogWarning("No model binding for chat role {Role}: context-service returned an empty binding; the role stays unbound", dto.Role);
            return;
        }
        dto.Provider = binding.Provider;
        if (!string.IsNullOrEmpty(binding.Model)) dto.Model = binding.Model;
    }

    // A 404 means "role not configured" and must keep flowing as a null result —
    // that's the callers' existing contract. Any other non-success status (a 5xx,
    // most often) is context-service itself being broken, not the role being
    // unconfigured. Swallowing that distinction here previously sent an operator
    // chasing correct-but-unread config during a real context-service 500 outage;
    // this must surface loud, with the status and upstream body, so the caller's
    // "no provider configured" message is never asked to explain a server fault.
    private static async Task ThrowIfRoleConfigFetchFailedAsync(
        string role, HttpResponseMessage response, CancellationToken ct)
    {
        if (response.IsSuccessStatusCode) return;

        var upstreamDetail = await response.Content.ReadAsStringAsync(ct);
        throw new HttpRequestException(
            $"context-service returned {(int)response.StatusCode} fetching role config for " +
            $"'{role}': {upstreamDetail}",
            inner: null,
            statusCode: response.StatusCode);
    }

    // Same contract as GetRoleConfigAsync (tracker #56), extended to the list endpoint
    // (tracker #60): a 404/empty body means "nothing configured" and returns []; any
    // other failure — a 5xx, a connection error — is context-service being broken, not
    // an empty catalog, and must throw so callers can't render an outage as "nothing is
    // configured".
    public async Task<IReadOnlyList<AgentRoleConfig>> ListRoleConfigsAsync(CancellationToken ct = default)
    {
        const string cacheKey = "agent-config:all";
        if (cache.TryGetValue(cacheKey, out IReadOnlyList<AgentRoleConfig>? cached))
            return cached!;

        var response = await httpClient.GetAsync("/agents", ct);
        if (response.StatusCode == System.Net.HttpStatusCode.NotFound)
            return [];

        await ThrowIfRoleConfigFetchFailedAsync("<all roles>", response, ct);

        var dtos = await response.Content.ReadFromJsonAsync<List<AgentProfileDto>>(JsonOpts, ct) ?? [];
        var configs = dtos.Select(d => d.ToRoleConfig()).ToList();
        cache.Set(cacheKey, (IReadOnlyList<AgentRoleConfig>)configs, CacheTtl);
        return configs;
    }

    // DTOs mirroring the context service JSON shape
    private sealed class ProviderModelEntryDto
    {
        public string Id { get; set; } = "";
        [JsonPropertyName("context_window")]
        public int? ContextWindow { get; set; }
    }

    private sealed class ProviderDto
    {
        public string Id { get; set; } = "";
        [JsonPropertyName("agent_provider")]
        public string AgentProvider { get; set; } = "";
        public string? BaseUrl { get; set; }
        public Dictionary<string, string> EnvVars { get; set; } = [];
        [JsonPropertyName("available_models")]
        public List<ProviderModelEntryDto> AvailableModels { get; set; } = [];
    }

    private sealed class ModelBindingDto
    {
        public string? Model { get; set; }
        public ProviderDto? Provider { get; set; }
    }

    // context-service's agent profile now carries only the prompt, timeout and trigger settings:
    // the token budget and MCP allow-list are bound by the worker when it resolves a node, and
    // the model and provider come from the role's model-binding endpoint. Those fields stay readable so an older
    // context-service still parses, but their defaults mean "not configured here" -- a token
    // budget of 0 and an empty model, which every consumer already treats as absent -- never an
    // invented 16384.
    private sealed class AgentProfileDto
    {
        public string Role { get; set; } = "";
        public string DisplayName { get; set; } = "";
        public string SystemPrompt { get; set; } = "";
        public List<string> AllowedMcpServers { get; set; } = [];
        public string Model { get; set; } = "";
        public int MaxTokens { get; set; }
        public int TimeoutSeconds { get; set; } = 180;
        public bool IsActive { get; set; } = true;
        public Dictionary<string, JsonElement> TriggerConfig { get; set; } = [];
        public ProviderDto? Provider { get; set; }

        public AgentRoleConfig ToRoleConfig()
        {
            var triggerConfig = TriggerConfig.ToDictionary(
                kv => kv.Key,
                kv => kv.Value.ValueKind == JsonValueKind.True);

            Dictionary<string, string> envVars = Provider?.EnvVars ?? [];

            // Forward base_url as PI_BASE_URL so the Python worker can write
            // models.json without requiring it to be duplicated in env_vars.
            if (!string.IsNullOrEmpty(Provider?.BaseUrl) && !envVars.ContainsKey("PI_BASE_URL"))
                envVars = new Dictionary<string, string>(envVars) { ["PI_BASE_URL"] = Provider.BaseUrl };

            ProviderConfig? providerConfig = Provider is null ? null
                : new ProviderConfig(
                    Provider.Id, Provider.AgentProvider, envVars,
                    Provider.AvailableModels.Select(m => new ProviderModelInfo(m.Id, m.ContextWindow)).ToList());

            return new AgentRoleConfig(
                Role, DisplayName, SystemPrompt, AllowedMcpServers, Model,
                MaxTokens, TimeoutSeconds, IsActive, triggerConfig, providerConfig);
        }
    }
}
