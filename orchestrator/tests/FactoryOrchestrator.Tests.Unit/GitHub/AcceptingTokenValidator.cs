using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

/// <summary>A validator whose GitHub always accepts: for tests that are not about token validity.</summary>
public sealed class AcceptingTokenValidator : IGitHubTokenValidator
{
    public Task<GitHubTokenCheck> CheckAsync(string token, CancellationToken ct = default) =>
        Task.FromResult(GitHubTokenCheck.Valid("test-user"));
}
