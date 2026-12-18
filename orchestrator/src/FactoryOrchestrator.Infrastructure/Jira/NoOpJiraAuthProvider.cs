using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.Jira;

/// <summary>
/// Placeholder auth provider for environments where no JIRA_API_TOKEN is set.
/// Returns an empty token so startup succeeds; actual Jira calls are faked in tests
/// and blocked by the controller when a real tenant isn't configured.
/// </summary>
public sealed class NoOpJiraAuthProvider : IJiraAuthProvider
{
    public Task<string> GetTokenAsync(CancellationToken ct = default) =>
        Task.FromResult(string.Empty);
}
