using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Builds pi's provider-registry JSON (models.json) from DB-sourced role config, per session.
/// Mirrors the shape the Python pipeline writes per-run (factory/agents/backends/_pi_config.py::_models_json)
/// so the terminal/PTY path stops depending on a hand-maintained host file (tracker #25) — the DB,
/// via context-service, becomes the sole source of the provider definition, same as the pipeline.
///
/// The provider key this writes MUST equal AgentProviderResolver.ResolvePiProvider's output for the
/// same role config — pi's `set_model` resolves the `--provider` value against this file's top-level
/// key, and a mismatch is exactly the "Unknown provider" break this ticket fixes.
/// </summary>
public static class PiModelsJsonBuilder
{
    private static readonly JsonSerializerOptions SerializerOptions = new() { WriteIndented = true };

    /// <summary>Returns null when there is nothing to write: no provider configured for the
    /// role, or the provider has no base URL to reach (both legitimate DB states, not errors).</summary>
    public static string? Build(AgentRoleConfig? roleConfig, string? providerKey)
    {
        if (roleConfig?.Provider is not { } provider || string.IsNullOrEmpty(providerKey))
            return null;

        var envVars = HelperProviderEnv.ForHelperOrThrow(provider.EnvVars, provider.Id);
        var baseUrl = ResolveBaseUrl(envVars);
        if (baseUrl is null)
            return null;
        var registry = new Dictionary<string, object?>
        {
            ["providers"] = new Dictionary<string, object?> { [providerKey] = BuildProviderEntry(provider, envVars, baseUrl) },
        };
        return JsonSerializer.Serialize(registry, SerializerOptions);
    }

    private static Dictionary<string, object?> BuildProviderEntry(
        ProviderConfig provider, IReadOnlyDictionary<string, string> envVars, string baseUrl) => new()
    {
        ["baseUrl"] = baseUrl,
        ["api"] = "openai-completions",
        ["apiKey"] = envVars.GetValueOrDefault("OPENAI_API_KEY", "local"),
        ["compat"] = new Dictionary<string, bool>
        { ["supportsDeveloperRole"] = false, ["supportsReasoningEffort"] = false, ["supportsUsageInStreaming"] = false },
        ["models"] = provider.AvailableModels.Select(ToModelEntry).ToList(),
    };

    private static Dictionary<string, object?> ToModelEntry(ProviderModelInfo model)
    {
        var entry = new Dictionary<string, object?> { ["id"] = model.Id };
        if (model.ContextWindow is { } window)
            entry["contextWindow"] = window;
        return entry;
    }

    // Mirrors _detect_base_url in factory/agents/backends/_pi_config.py so both paths normalize
    // to the same /v1-suffixed URL from the same env var precedence.
    private static string? ResolveBaseUrl(IReadOnlyDictionary<string, string> envVars)
    {
        var raw = envVars.GetValueOrDefault("PI_BASE_URL")
            ?? envVars.GetValueOrDefault("OPENAI_HOST")
            ?? envVars.GetValueOrDefault("OPENAI_BASE_URL");
        if (string.IsNullOrEmpty(raw))
            return null;

        var trimmed = raw.TrimEnd('/');
        return trimmed.EndsWith("/v1", StringComparison.Ordinal) ? trimmed : trimmed + "/v1";
    }
}
