using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

public static class AgentProviderResolver
{
    public static string? ResolvePiProvider(AgentRoleConfig? roleConfig)
    {
        var envVars = roleConfig?.Provider?.EnvVars;
        if (envVars is not null && envVars.TryGetValue("PI_PROVIDER", out var val) && !string.IsNullOrEmpty(val))
            return val;
        if (roleConfig?.Provider is { } p)
            return MapProvider(p.AgentProvider);
        return null;
    }

    public static string? ResolvePiModel(AgentRoleConfig? roleConfig)
    {
        if (!string.IsNullOrEmpty(roleConfig?.Model)) return roleConfig.Model;
        var envVars = roleConfig?.Provider?.EnvVars;
        if (envVars is not null && envVars.TryGetValue("PI_MODEL", out var val) && !string.IsNullOrEmpty(val))
            return val;
        return null;
    }

    private static string MapProvider(string agentProvider) => agentProvider switch
    {
        "claude-code" => "anthropic",
        "openai" => "openai",
        "anthropic" => "anthropic",
        "gemini-cli" => "google",
        _ => agentProvider,
    };
}
