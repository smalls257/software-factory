using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Integration tests for POST /webhooks/github.
///
/// Covers:
///   - Non-PR events are ignored (200, no agent triggered)
///   - PR events with non-open actions (closed, merged) are ignored
///   - Invalid signature returns 401 when a secret is configured
///   - PR opened with no matching project returns 200 silently
///   - PR opened for a tracked repo starts no agent; reviewing belongs to a Loop
/// </summary>
[Collection("Integration")]
public class GitHubWebhooksTests(OrchestratorFixture fixture)
    : IClassFixture<OrchestratorFixture>, IAsyncLifetime
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly FakeConversationProcessManager _processManager =
        fixture.Factory.Services.GetRequiredService<FakeConversationProcessManager>();
    private readonly FakeJiraClient _jiraClient =
        (FakeJiraClient)fixture.Factory.Services.GetRequiredService<IJiraClient>();

    public Task InitializeAsync()
    {
        _processManager.ClearBehaviors();
        _jiraClient.ClearComments();
        return Task.CompletedTask;
    }

    public Task DisposeAsync() => Task.CompletedTask;

    // ── Helpers ───────────────────────────────────────────────────────────────

    private static object PrPayload(string action, string repo, int prNumber = 1, string title = "Fix something") =>
        new
        {
            action,
            number = prNumber,
            pull_request = new
            {
                number = prNumber,
                title,
                body = "Description here",
                html_url = $"https://github.com/{repo}/pull/{prNumber}",
                user = new { login = "dev-bot" },
                head = new { ref_ = "" },
            },
            repository = new
            {
                full_name = repo,
            },
        };

    private static object PrPayloadWithHeadRef(
        string action, string repo, string headRef, int prNumber = 1, string title = "Fix something") =>
        new
        {
            action,
            number = prNumber,
            pull_request = new
            {
                number = prNumber,
                title,
                body = "Description here",
                html_url = $"https://github.com/{repo}/pull/{prNumber}",
                user = new { login = "dev-bot" },
                head = new { @ref = headRef },
            },
            repository = new
            {
                full_name = repo,
            },
        };

    private async Task<(Guid ProjectId, string Repo)> CreateProjectWithRepoAsync()
    {
        var suffix = Guid.NewGuid().ToString("N")[..8];
        var repo = $"test-org/repo-{suffix}";

        var projectResp = await _client.PostAsJsonAsync("/api/projects", new
        {
            name = "Webhook Test Project",
            description = "Used to test GitHub webhook integration",
        });
        projectResp.EnsureSuccessStatusCode();
        var projectJson = await projectResp.Content.ReadFromJsonAsync<JsonElement>();
        var projectId = projectJson.GetProperty("id").GetGuid();

        await _client.PostAsJsonAsync($"/api/projects/{projectId}/repos", new { repo });

        return (projectId, repo);
    }

    // ── Tests ─────────────────────────────────────────────────────────────────

    [Fact]
    public async Task NonPrEvent_ReturnsOk_WithoutTriggeringAgent()
    {
        var request = SignedWebhooks.GitHubDelivery("issues", new { action = "created", issue = new { number = 1 } });

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        await Task.Delay(200);
        Assert.Empty(_processManager.Invocations);
    }

    [Fact]
    public async Task PrClosed_ReturnsOk_WithoutTriggeringAgent()
    {
        var request = SignedWebhooks.GitHubDelivery("pull_request", PrPayload("closed", "some-org/some-repo"));

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        await Task.Delay(200);
        Assert.Empty(_processManager.Invocations);
    }

    [Fact]
    public async Task PrMerged_ReturnsOk_WithoutTriggeringAgent()
    {
        var request = SignedWebhooks.GitHubDelivery("pull_request", PrPayload("closed", "some-org/some-repo"));

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        await Task.Delay(200);
        Assert.Empty(_processManager.Invocations);
    }

    [Fact]
    public async Task PrOpened_UnknownRepo_ReturnsOk_WithoutTriggeringAgent()
    {
        var request = SignedWebhooks.GitHubDelivery("pull_request", PrPayload("opened", "unknown-org/nonexistent-repo-xyz"));

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        await Task.Delay(300);
        Assert.Empty(_processManager.Invocations);
    }

    // Reviewing is a Loop's job (the reviewer agent), so the webhook itself must not start an agent.
    [Theory]
    [InlineData("opened")]
    [InlineData("reopened")]
    public async Task PrOpened_TrackedRepo_ReturnsOk_WithoutTriggeringAgent(string action)
    {
        var (_, repo) = await CreateProjectWithRepoAsync();

        var request = SignedWebhooks.GitHubDelivery("pull_request", PrPayload(action, repo, prNumber: 42));

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        await Task.Delay(300);
        Assert.Empty(_processManager.Invocations);
    }

    [Fact]
    public async Task InvalidSignature_Returns401_WhenSecretIsSet()
    {
        var request = SignedWebhooks.UnsignedGitHubDelivery("pull_request", PrPayload("opened", "any/repo"));
        request.Headers.Add("X-Hub-Signature-256", "sha256=deadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef");

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [Fact]
    public async Task UnsignedDelivery_Returns401()
    {
        var request = SignedWebhooks.UnsignedGitHubDelivery("pull_request", PrPayload("opened", "any/repo"));

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [Fact]
    public async Task ValidSignature_IsAccepted_WhenSecretMatches()
    {
        var request = SignedWebhooks.GitHubDelivery("pull_request", PrPayload("closed", "some/repo"));

        var response = await _client.SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
    }
}
