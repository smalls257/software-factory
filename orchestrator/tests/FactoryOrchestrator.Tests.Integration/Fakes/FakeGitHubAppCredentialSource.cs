using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Replaces the real <c>GitHubAppCredentialSource</c> in tests so hosted services
/// resolving <c>ITerminalSessionFactory</c> / <c>IMcpConfigGenerator</c> do not
/// require live GITHUB_APP_* environment variables.
/// </summary>
public sealed class FakeGitHubAppCredentialSource : IGitHubAppCredentialSource
{
    public IReadOnlyDictionary<string, string> GetSubprocessEnv() => new Dictionary<string, string>
    {
        ["GITHUB_APP_ID"] = "12345",
        ["GITHUB_APP_INSTALLATION_ID"] = "67890",
        ["GITHUB_APP_PRIVATE_KEY"] = "-----BEGIN RSA PRIVATE KEY-----\ntest\n-----END RSA PRIVATE KEY-----",
    };
}
