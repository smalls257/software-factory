using System.Net;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Mcp.Services;

namespace FactoryOrchestrator.Tests.Unit.Mcp;

public class OrchestratorApiClientTests
{
    [Fact]
    public async Task CreateTask_PostsCamelCaseLoopRef_AndJsonObjectLoopParams_WithNoBlueprint()
    {
        var handler = new RecordingHttpHandler(HttpStatusCode.Created, """{"id":"11111111-1111-1111-1111-111111111111"}""");
        var client = new OrchestratorApiClient(new HttpClient(handler) { BaseAddress = new Uri("http://localhost:5000") });

        await client.CreateTaskAsync(new NewTask("acme/api", "Fix it", "sf-acceptance@4", """{"branch":"main","depth":2}""", "Fix", "Build"));

        Assert.Equal(HttpMethod.Post, handler.LastMethod);
        Assert.Equal("/api/tasks", handler.LastPath);
        using var sent = JsonDocument.Parse(handler.LastBody!);
        var root = sent.RootElement;
        Assert.Equal("acme/api", root.GetProperty("repo").GetString());
        Assert.Equal("Fix it", root.GetProperty("description").GetString());
        Assert.Equal("sf-acceptance@4", root.GetProperty("loopRef").GetString());
        Assert.Equal(JsonValueKind.Object, root.GetProperty("loopParams").ValueKind);
        Assert.Equal("main", root.GetProperty("loopParams").GetProperty("branch").GetString());
        Assert.Equal(2, root.GetProperty("loopParams").GetProperty("depth").GetInt32());
        Assert.Equal("Fix", root.GetProperty("title").GetString());
        Assert.Equal("Build", root.GetProperty("phaseName").GetString());
        Assert.False(root.TryGetProperty("blueprint", out _));
        Assert.False(root.TryGetProperty("phase_name", out _));
    }

    [Fact]
    public async Task CreateTask_OmitsLoopParams_WhenNull()
    {
        var handler = new RecordingHttpHandler(HttpStatusCode.Created, """{"id":"11111111-1111-1111-1111-111111111111"}""");
        var client = new OrchestratorApiClient(new HttpClient(handler) { BaseAddress = new Uri("http://localhost:5000") });

        await client.CreateTaskAsync(new NewTask("acme/api", "Fix it", "sf-acceptance@4"));

        using var sent = JsonDocument.Parse(handler.LastBody!);
        Assert.False(sent.RootElement.TryGetProperty("loopParams", out _));
    }

    private sealed class RecordingHttpHandler(HttpStatusCode status, string responseBody) : HttpMessageHandler
    {
        public HttpMethod? LastMethod { get; private set; }
        public string? LastPath { get; private set; }
        public string? LastBody { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            LastMethod = request.Method;
            LastPath = request.RequestUri?.PathAndQuery;
            LastBody = request.Content is null ? null : await request.Content.ReadAsStringAsync(ct);
            return new HttpResponseMessage(status) { Content = new StringContent(responseBody, Encoding.UTF8, "application/json") };
        }
    }
}
