using System.Net;
using FactoryOrchestrator.Infrastructure.Security;
using Microsoft.Extensions.Configuration;

namespace FactoryOrchestrator.Tests.Unit.Security;

public class ContextServiceApiKeyHandlerTests
{
    private sealed class CapturingHandler : HttpMessageHandler
    {
        public HttpRequestMessage? Seen;
        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Seen = request;
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK));
        }
    }

    private static IConfiguration Config(string? key) =>
        new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?> { ["ContextServiceApiKey"] = key })
            .Build();

    [Fact]
    public async Task Adds_XApiKey_When_Configured()
    {
        var inner = new CapturingHandler();
        var handler = new ContextServiceApiKeyHandler(Config("ctx-key")) { InnerHandler = inner };
        var invoker = new HttpMessageInvoker(handler);

        await invoker.SendAsync(new HttpRequestMessage(HttpMethod.Get, "http://ctx/agents/coder"),
            CancellationToken.None);

        Assert.True(inner.Seen!.Headers.Contains("X-Api-Key"));
        Assert.Equal("ctx-key", inner.Seen.Headers.GetValues("X-Api-Key").Single());
    }

    [Fact]
    public async Task Does_Not_Add_Header_When_Unconfigured()
    {
        var inner = new CapturingHandler();
        var handler = new ContextServiceApiKeyHandler(Config(null)) { InnerHandler = inner };
        var invoker = new HttpMessageInvoker(handler);

        await invoker.SendAsync(new HttpRequestMessage(HttpMethod.Get, "http://ctx/agents/coder"),
            CancellationToken.None);

        Assert.False(inner.Seen!.Headers.Contains("X-Api-Key"));
    }
}
