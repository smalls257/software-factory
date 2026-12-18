namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Decouples credential acquisition from callers — no Application-layer code
/// should hold a GitHub App private key or App ID. Implementations own the
/// token lifecycle (minting, caching, proactive refresh); the mode and any
/// PAT come from the orchestrator environment only; callers receive an opaque bearer token. Must be registered as
/// a singleton and be thread-safe.
/// </summary>
public interface IGitHubAppTokenProvider
{
    Task<string> GetInstallationTokenAsync(CancellationToken ct = default);

    string ConfiguredAuthMode => "auto";

    string GetAuthMode() => "app";

    bool HasEnvPat => false;

    bool HasAppCredentials => false;

    /// <summary>The personal access token pat mode would use (GITHUB_TOKEN / GH_TOKEN), or null.</summary>
    string? ResolvePatToken() => null;
}
