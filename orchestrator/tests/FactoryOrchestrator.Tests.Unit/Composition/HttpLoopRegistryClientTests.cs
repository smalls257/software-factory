using System.Net;
using System.Text;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Composition;

namespace FactoryOrchestrator.Tests.Unit.Composition;

public class HttpLoopRegistryClientTests
{
    private sealed class StubHandler(HttpStatusCode status, string body) : HttpMessageHandler
    {
        public Uri? LastUri { get; private set; }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            LastUri = request.RequestUri;
            return Task.FromResult(new HttpResponseMessage(status) { Content = new StringContent(body, Encoding.UTF8, "application/json") });
        }
    }

    private static (HttpLoopRegistryClient, StubHandler) ClientReturning(HttpStatusCode status, string body)
    {
        var handler = new StubHandler(status, body);
        return (new HttpLoopRegistryClient(new HttpClient(handler) { BaseAddress = new Uri("http://ctx") }), handler);
    }

    [Fact]
    public async Task ExactVersion_ReportsWhichParamsAreRequired()
    {
        var (client, handler) = ClientReturning(HttpStatusCode.OK, """
            {"name":"sf-acceptance","version":4,"params":[
              {"name":"stack","type":"string","default":null,"choices":null,"description":""},
              {"name":"env","type":"string","default":"dev","choices":null,"description":""}]}
            """);
        var version = (await client.GetVersionAsync("sf-acceptance", 4, default)).Value;
        Assert.Equal("/loops/sf-acceptance?namespace=local&version=4", handler.LastUri!.PathAndQuery);
        Assert.Equal(new[] { new DeclaredParam("stack", true), new DeclaredParam("env", false) }, version.Params);
    }

    [Fact]
    public async Task NullParams_MeansNoDeclaredParams()
    {
        var (client, _) = ClientReturning(HttpStatusCode.OK, """{"name":"x","version":1,"params":null}""");
        Assert.Empty((await client.GetVersionAsync("x", null, default)).Value.Params);
    }

    [Fact]
    public async Task EmptyObjectParams_MeansNoDeclaredParams()
    {
        var (client, _) = ClientReturning(HttpStatusCode.OK, """{"name":"x","version":2,"params":{}}""");
        Assert.Empty((await client.GetVersionAsync("x", 2, default)).Value.Params);
    }

    [Fact]
    public async Task UnknownLoop_IsNone()
    {
        var (client, _) = ClientReturning(HttpStatusCode.NotFound, """{"detail":"Loop 'local/x' not found"}""");
        Assert.True((await client.GetVersionAsync("x", 1, default)).HasNoValue);
    }

    [Fact]
    public async Task ParamsInAnUnknownShape_FailLoudly()
    {
        var (client, _) = ClientReturning(HttpStatusCode.OK, """{"name":"x","version":1,"params":{"stack":"dotnet"}}""");
        var unsupported = await Assert.ThrowsAsync<UnsupportedLoopVersionException>(() => client.GetVersionAsync("x", 1, default));
        Assert.Contains("x@1", unsupported.Message);
    }
}
