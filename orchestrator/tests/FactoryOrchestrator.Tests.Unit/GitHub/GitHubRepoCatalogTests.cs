using System.Net;
using System.Text;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

public class GitHubRepoCatalogTests
{
    private sealed class CannedHandler(string body) : HttpMessageHandler
    {
        public string? PathAndQuery { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            PathAndQuery = request.RequestUri!.PathAndQuery;
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(body, Encoding.UTF8, "application/json"),
            });
        }
    }

    private sealed class FixedTokenProvider : IGitHubAppTokenProvider
    {
        public Task<string> GetInstallationTokenAsync(CancellationToken ct = default) => Task.FromResult("ghp_test");
        public string Mode => "pat";
    }

    private static GitHubService Create(CannedHandler handler) => new(
        NullLogger<GitHubService>.Instance, new FixedTokenProvider(),
        new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") }, () => "pat");

    [Fact]
    public async Task ListWorkflows_ReturnsFileNameUsableForDispatch()
    {
        var handler = new CannedHandler("""{"total_count":1,"workflows":[{"name":"CI","path":".github/workflows/ci.yml","state":"active"}]}""");

        var workflows = await Create(handler).ListWorkflowsAsync("acme/api");

        Assert.Equal("ci.yml", Assert.Single(workflows).File);
        Assert.Equal("/repos/acme/api/actions/workflows?per_page=100", handler.PathAndQuery);
    }

    [Fact]
    public async Task ListBranches_ReturnsBranchNames()
    {
        var handler = new CannedHandler("""[{"name":"main"},{"name":"develop"}]""");

        var branches = await Create(handler).ListBranchesAsync("acme/api");

        Assert.Equal(["main", "develop"], branches.Select(b => b.Name));
    }
}
