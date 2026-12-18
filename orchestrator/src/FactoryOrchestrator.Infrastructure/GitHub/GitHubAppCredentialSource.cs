using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.GitHub;

/// <summary>
/// Default <see cref="IGitHubAppCredentialSource"/>. Reads App ID, installation
/// ID, and PEM contents once at construction and caches an immutable snapshot.
///
/// Why eager-load: the orchestrator must fail loudly at startup if credentials
/// are misconfigured, not at first GitHub API call. Lazy-loading would let a
/// broken deployment serve traffic until the first agent dispatch, then fail
/// inside a subprocess where the cause is hard to surface.
/// </summary>
public sealed class GitHubAppCredentialSource : IGitHubAppCredentialSource
{
    private readonly IReadOnlyDictionary<string, string> _subprocessEnv;

    public GitHubAppCredentialSource()
    {
        var appId = RequireEnv("GITHUB_APP_ID");
        var installationId = RequireEnv("GITHUB_APP_INSTALLATION_ID");
        var pem = LoadPem();
        _subprocessEnv = BuildSubprocessEnv(appId, installationId, pem);
    }

    public IReadOnlyDictionary<string, string> GetSubprocessEnv() => _subprocessEnv;

    private static IReadOnlyDictionary<string, string> BuildSubprocessEnv(
        string appId, string installationId, string pem)
    {
        var env = new Dictionary<string, string>
        {
            ["GITHUB_APP_ID"] = appId,
            ["GITHUB_APP_INSTALLATION_ID"] = installationId,
            ["GITHUB_APP_PRIVATE_KEY"] = pem,
        };
        var owner = Environment.GetEnvironmentVariable("GITHUB_OWNER");
        if (!string.IsNullOrEmpty(owner)) env["GITHUB_OWNER"] = owner;
        return env;
    }

    private static string LoadPem()
    {
        var inline = Environment.GetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY");
        if (!string.IsNullOrEmpty(inline)) return inline;

        var path = Environment.GetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY_PATH");
        if (string.IsNullOrEmpty(path))
            throw new InvalidOperationException(
                "GitHub App not configured: set GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH");

        if (!File.Exists(path))
            throw new InvalidOperationException(
                $"GitHub App PEM not found at '{path}'. Verify the file exists and the orchestrator can read it.");

        return File.ReadAllText(path);
    }

    private static string RequireEnv(string name) =>
        Environment.GetEnvironmentVariable(name)
        ?? throw new InvalidOperationException($"GitHub App not configured: {name} required");
}
