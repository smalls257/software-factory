using CSharpFunctionalExtensions;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Filters provider env for helper sessions (Terminal/Copilot), which run on the orchestrator
/// host. Secret values live on workers, so a <c>secret://</c> reference cannot be resolved here;
/// passing it through would hand the literal reference to the model client as an API key
/// (Silent Fallback), so it is refused with the secret's name instead.
/// </summary>
public static class HelperProviderEnv
{
    private const string SecretRefPrefix = "secret://";

    public static Result<IReadOnlyDictionary<string, string>> ForHelper(
        IReadOnlyDictionary<string, string> envVars, string providerId)
    {
        var refValue = envVars.Values.FirstOrDefault(IsSecretRef);
        return refValue is null
            ? Result.Success(envVars)
            : Result.Failure<IReadOnlyDictionary<string, string>>(RefusalMessage(refValue, providerId));
    }

    /// <summary>Throws the refusal so session-start callers surface it as the session error.</summary>
    public static IReadOnlyDictionary<string, string> ForHelperOrThrow(
        IReadOnlyDictionary<string, string> envVars, string providerId)
    {
        var result = ForHelper(envVars, providerId);
        return result.IsSuccess ? result.Value : throw new InvalidOperationException(result.Error);
    }

    private static bool IsSecretRef(string value) =>
        value.StartsWith(SecretRefPrefix, StringComparison.OrdinalIgnoreCase);

    private static string RefusalMessage(string refValue, string providerId)
    {
        var name = refValue[SecretRefPrefix.Length..].ToLowerInvariant();
        return $"provider '{providerId}' needs secret '{name}', which is held by workers; " +
               "helper sessions cannot use keyed providers until helpers run on a worker";
    }
}
