using System.Net;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Composition;

namespace FactoryOrchestrator.Tests.Unit.Composition;

public class HttpPinClientTests
{
    // Task A4's /pins router rejects a bare loop name with 422 -- accepting only the
    // composite "name@version" string is a deliberate guard so a pin's own loop
    // version can never float to "latest". An object form {name, version} is a second,
    // silently-diverging grammar for the same "[namespace/]name@version" concept the
    // rest of the design parses identically everywhere -- it fails at runtime (400/422)
    // against the real endpoint, not at compile time, so only a body-shape assertion
    // catches it.
    [Fact]
    public async Task CutPinAsync_SendsLoopAsCompositeNameAtVersionString_NotAnObject()
    {
        var responseJson = JsonSerializer.Serialize(new
        {
            id = Guid.NewGuid(),
            @namespace = "local",
            loop = new { name = "coder", version = 1 },
            loop_version_id = Guid.NewGuid(),
            bound_params = new { stack = "python:3.12" },
            closure = new { entry_node = "coder", nodes = Array.Empty<object>(), edges = Array.Empty<object>() },
            content_hash = "deadbeef",
        });
        var handler = new CapturingHttpHandler(responseJson, HttpStatusCode.OK);
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://context") };
        var client = new HttpPinClient(httpClient);

        await client.CutPinAsync(new LoopRef("coder", 1), "local", new Dictionary<string, object?>());

        Assert.NotNull(handler.CapturedRequestBody);
        using var body = JsonDocument.Parse(handler.CapturedRequestBody!);
        var loop = body.RootElement.GetProperty("loop");
        Assert.Equal(JsonValueKind.String, loop.ValueKind);
        Assert.Equal("coder@1", loop.GetString());
    }

    private static HttpPinClient ClientAnswering(string body, HttpStatusCode status) =>
        new(new HttpClient(new CapturingHttpHandler(body, status)) { BaseAddress = new Uri("http://context") });

    private static Task CutAsync(HttpPinClient client) =>
        client.CutPinAsync(new LoopRef("x", 9), "local", new Dictionary<string, object?>());

    [Theory]
    [InlineData(HttpStatusCode.UnprocessableEntity)]
    [InlineData(HttpStatusCode.BadRequest)]
    public async Task A_4xx_from_pins_is_PinUnresolved_carrying_the_detail_text(HttpStatusCode status)
    {
        var client = ClientAnswering("""{"detail":"agent coder@2 declares no model"}""", status);

        var ex = await Assert.ThrowsAsync<PinUnresolvedException>(() => CutAsync(client));

        Assert.Contains("agent coder@2 declares no model", ex.Message);
    }

    [Fact]
    public async Task A_404_from_pins_is_PinLoopNotFound_carrying_the_detail_text()
    {
        var client = ClientAnswering("""{"detail":"Loop 'local/x@9' not found"}""", HttpStatusCode.NotFound);

        var ex = await Assert.ThrowsAsync<PinLoopNotFoundException>(() => CutAsync(client));

        Assert.Contains("Loop 'local/x@9' not found", ex.Message);
    }

    [Theory]
    [InlineData(HttpStatusCode.InternalServerError)]
    [InlineData(HttpStatusCode.ServiceUnavailable)]
    public async Task A_5xx_from_pins_is_PinStoreUnavailable(HttpStatusCode status)
    {
        var client = ClientAnswering("boom", status);

        await Assert.ThrowsAsync<PinStoreUnavailableException>(() => CutAsync(client));
    }

    [Fact]
    public async Task A_connection_failure_is_PinStoreUnavailable()
    {
        var client = new HttpClient(new ThrowingHandler(new HttpRequestException("refused"))) { BaseAddress = new Uri("http://context") };

        await Assert.ThrowsAsync<PinStoreUnavailableException>(() => CutAsync(new HttpPinClient(client)));
    }

    [Fact]
    public async Task A_timeout_is_PinStoreUnavailable()
    {
        var client = new HttpClient(new ThrowingHandler(new TaskCanceledException("timed out"))) { BaseAddress = new Uri("http://context") };

        await Assert.ThrowsAsync<PinStoreUnavailableException>(() => CutAsync(new HttpPinClient(client)));
    }
}

internal sealed class ThrowingHandler(Exception error) : HttpMessageHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct) =>
        Task.FromException<HttpResponseMessage>(error);
}

internal sealed class CapturingHttpHandler(string responseBody, HttpStatusCode statusCode) : HttpMessageHandler
{
    public string? CapturedRequestBody { get; private set; }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
    {
        CapturedRequestBody = request.Content is null ? null : await request.Content.ReadAsStringAsync(ct);
        return new HttpResponseMessage(statusCode)
        {
            Content = new StringContent(responseBody, System.Text.Encoding.UTF8, "application/json"),
        };
    }
}
