using System.Net;

namespace FactoryOrchestrator.Tests.Integration.Security;

public class ApiKeyAuthTests : IClassFixture<OrchestratorFixture>
{
    private readonly OrchestratorFixture _fixture;
    public ApiKeyAuthTests(OrchestratorFixture fixture) => _fixture = fixture;

    [Fact]
    public async Task UnauthenticatedRequest_Returns401()
    {
        var client = _fixture.Factory.CreateClient();
        var response = await client.GetAsync("/api/projects");
        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [Fact]
    public async Task AuthenticatedRequest_PassesAuthGate()
    {
        var client = _fixture.Factory.CreateClient();
        client.DefaultRequestHeaders.Add("X-Api-Key", "test-api-key-12345");
        var response = await client.GetAsync("/api/projects");
        Assert.NotEqual(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [Fact]
    public async Task WrongApiKey_Returns401()
    {
        var client = _fixture.Factory.CreateClient();
        client.DefaultRequestHeaders.Add("X-Api-Key", "wrong-key");
        var response = await client.GetAsync("/api/projects");
        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [Fact]
    public async Task WebhookEndpoint_AllowsAnonymous()
    {
        var client = _fixture.Factory.CreateClient();
        // No X-Api-Key header, but a valid signature: the API-key gate must not apply to webhooks.
        var response = await client.SendAsync(SignedWebhooks.GitHubDelivery("ping", new { zen = "ok" }));
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
    }

    [Fact]
    public async Task HealthEndpoint_AllowsAnonymous()
    {
        var client = _fixture.Factory.CreateClient();
        var response = await client.GetAsync("/health");
        Assert.NotEqual(HttpStatusCode.Unauthorized, response.StatusCode);
    }
}
