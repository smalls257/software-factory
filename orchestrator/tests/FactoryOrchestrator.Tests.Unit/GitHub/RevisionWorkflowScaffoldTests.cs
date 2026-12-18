using System.Net;
using System.Text;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

public class RevisionWorkflowScaffoldTests
{
    private sealed class RepoWithoutWorkflow(HttpStatusCode lookupStatus) : HttpMessageHandler
    {
        public List<HttpMethod> Methods { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Methods.Add(request.Method);
            var status = request.Method == HttpMethod.Get ? lookupStatus : HttpStatusCode.Created;
            var body = status == HttpStatusCode.NotFound ? """{"message":"Not Found"}""" : "{}";
            return Task.FromResult(new HttpResponseMessage(status) { Content = new StringContent(body, Encoding.UTF8, "application/json") });
        }
    }

    private sealed class FixedTokenProvider : IGitHubAppTokenProvider
    {
        public Task<string> GetInstallationTokenAsync(CancellationToken ct = default) => Task.FromResult("ghs_test");
        public string Mode => "app";
    }

    private static async Task<List<HttpMethod>> ScaffoldAgainst(HttpStatusCode lookupStatus)
    {
        var handler = new RepoWithoutWorkflow(lookupStatus);
        var http = new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") };
        var service = new GitHubRepoContentsService(new GitHubApiClient(new FixedTokenProvider(), http), NullLogger.Instance);
        await service.ScaffoldRevisionWorkflowAsync("acme/todo");
        return handler.Methods;
    }

    [Fact]
    public async Task MissingWorkflowFile_404_TakesTheCreatePath() =>
        Assert.Equal([HttpMethod.Get, HttpMethod.Put], await ScaffoldAgainst(HttpStatusCode.NotFound));

    [Fact]
    public async Task ExistingWorkflowFile_IsNotOverwritten() =>
        Assert.Equal([HttpMethod.Get], await ScaffoldAgainst(HttpStatusCode.OK));

    [Fact]
    public async Task LookupFailureOtherThan404_DoesNotCreateTheFile() =>
        Assert.Equal([HttpMethod.Get], await ScaffoldAgainst(HttpStatusCode.InternalServerError));
}
