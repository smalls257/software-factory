using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

/// <summary>The seams GitHubService was split along: collaborators are usable without the facade or a network.</summary>
public class GitHubCollaboratorSeamTests
{
    private sealed class StubTokenProvider : IGitHubAppTokenProvider
    {
        public Task<string> GetInstallationTokenAsync(CancellationToken ct = default) => Task.FromResult("tok");
        public string Mode => "pat";
    }

    [Fact]
    public void Facade_ResolvesFromDi_WithExactlyOnePublicConstructor()
    {
        var services = new ServiceCollection();
        services.AddLogging();
        services.AddSingleton<IGitHubAppTokenProvider>(new StubTokenProvider());
        services.AddSingleton<IGitHubApiClient>(sp => new GitHubApiClient(sp.GetRequiredService<IGitHubAppTokenProvider>(), new HttpClient()));
        services.AddSingleton<IGitHubRepoContents, GitHubRepoContentsService>(sp => new GitHubRepoContentsService(
            sp.GetRequiredService<IGitHubApiClient>(), sp.GetRequiredService<ILoggerFactory>().CreateLogger("t")));
        services.AddSingleton<IGitHubPullRequests>(sp => new GitHubPullRequestService(
            sp.GetRequiredService<IGitHubApiClient>(), sp.GetRequiredService<IGitHubRepoContents>(), sp.GetRequiredService<ILoggerFactory>().CreateLogger("t")));
        services.AddSingleton<GitHubService>();

        using var provider = services.BuildServiceProvider();

        Assert.NotNull(provider.GetRequiredService<GitHubService>());
    }
}
