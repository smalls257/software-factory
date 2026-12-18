namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Provides GitHub App credential material in a form safe to forward to
/// subprocesses or external containers. Hides storage location (env var or
/// file path) behind a single materialized snapshot.
///
/// Why this interface: the orchestrator runs across three environments —
/// host shell, orchestrator container, spawned agent containers. Forwarding
/// a filesystem path across container boundaries couples credential identity
/// to filesystem layout. This interface exposes the credential as values, so
/// subprocesses never need a matching filesystem.
/// </summary>
public interface IGitHubAppCredentialSource
{
    /// <summary>
    /// Returns the credential as an env dictionary keyed by the variable
    /// names spawned subprocesses expect. Always emits GITHUB_APP_PRIVATE_KEY
    /// (raw PEM contents). Never emits GITHUB_APP_PRIVATE_KEY_PATH — paths
    /// do not survive container boundaries.
    /// </summary>
    IReadOnlyDictionary<string, string> GetSubprocessEnv();
}
