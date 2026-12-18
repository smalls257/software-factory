using System.Net;
using System.Net.Http.Json;
using System.Reflection;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Webhook -> Trigger tier: proves intake writes the receipt and firing row and answers 200
/// even if a downstream legacy Jira task path fails.
/// </summary>
[Collection("Integration")]
public class TriggerWebhookIntakeTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly ITriggerRepository _triggers = fixture.GetService<ITriggerRepository>();
    private readonly ITriggerFiringRepository _firings = fixture.GetService<ITriggerFiringRepository>();
    private readonly IWebhookReceiptRepository _receipts = fixture.GetService<IWebhookReceiptRepository>();

    [Fact]
    public async Task MergedPr_ToATriggeredBranch_WritesAFiringAndStillReturns200()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var trigger = await SeedTriggerAsync(projectId, repo, new FiringSpec.BranchMerge("main"), "commit_sha");
        var response = await PostMergedPrAsync(repo, baseBranch: "main", mergeSha: "deadbeef");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var firing = Assert.Single(await _firings.ListForTriggerAsync(trigger.Id, 10));
        Assert.Equal("merge:deadbeef", firing.DedupeKey);
        Assert.Equal(FiringOutcome.Started, firing.Outcome);
    }

    [Fact]
    public async Task MergedPr_DeliveredTwice_WritesOneFiring()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var trigger = await SeedTriggerAsync(projectId, repo, new FiringSpec.BranchMerge("main"), "commit_sha");
        await PostMergedPrAsync(repo, "main", "cafe1234");
        var second = await PostMergedPrAsync(repo, "main", "cafe1234");

        Assert.Equal(HttpStatusCode.OK, second.StatusCode);
        Assert.Single(await _firings.ListForTriggerAsync(trigger.Id, 10));
    }

    [Fact]
    public async Task JiraStatusTransition_WritesAFiringAndStillReturns200()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var key = $"WH{Guid.NewGuid():N}"[..8].ToUpperInvariant();
        var trigger = await SeedTriggerAsync(projectId, repo, new FiringSpec.JiraTransition(key, "Ready"), "issue_key");
        var response = await PostJiraTransitionAsync(key, "Ready");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var firing = Assert.Single(await _firings.ListForTriggerAsync(trigger.Id, 10));
        Assert.StartsWith("jira:", firing.DedupeKey);
        Assert.Equal(FiringOutcome.Started, firing.Outcome);
    }

    [Fact]
    public async Task IntakeFailing_StillReturns200_SoTheSenderDoesNotRetryTheLegacyDispatch()
    {
        await using var broken = fixture.Factory.WithWebHostBuilder(b => b.ConfigureTestServices(services =>
            services.AddScoped<IWebhookReceiptRepository, ThrowingReceipts>()));
        var response = await PostMergedPrAsync(broken.CreateClient(), "test-org/any", "main", "badc0ffee");
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
    }

    [Fact]
    public async Task LegacyJiraHandlingThrowing_StillRecordsTheReceiptAndTheFiring()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var key = $"LJ{Guid.NewGuid():N}"[..8].ToUpperInvariant();
        var trigger = await SeedTriggerAsync(projectId, repo, new FiringSpec.JiraTransition(key, "Ready"), "issue_key");
        await using var broken = fixture.Factory.WithWebHostBuilder(b => b.ConfigureTestServices(services =>
            services.AddSingleton<ITaskRepository>(sp => ThrowingOn<ITaskRepository>.Wrap(
                sp.GetRequiredService<TaskRepository>(), nameof(ITaskRepository.GetByJiraKeyAsync)))));
        await PostJiraTransitionAsync(broken.CreateClient(), key, "Ready");

        Assert.Single(await _firings.ListForTriggerAsync(trigger.Id, 10));
        Assert.NotNull(await _receipts.LastReceivedAsync(key, "jira_transition"));
    }

    // Forwards every call to the real repository except one, which throws: the legacy Jira
    // handler's first read, without hand-writing a fifteen-method decorator.
    public class ThrowingOn<T> : DispatchProxy where T : class
    {
        private T _inner = null!;
        private string _method = null!;

        public static T Wrap(T inner, string method)
        {
            var proxy = Create<T, ThrowingOn<T>>();
            var self = (ThrowingOn<T>)(object)proxy;
            (self._inner, self._method) = (inner, method);
            return proxy;
        }

        protected override object? Invoke(MethodInfo? targetMethod, object?[]? args) =>
            targetMethod!.Name == _method
                ? throw new InvalidOperationException($"{typeof(T).Name}.{_method} unavailable")
                : targetMethod.Invoke(_inner, args);
    }

    private sealed class ThrowingReceipts : IWebhookReceiptRepository
    {
        public Task RecordAsync(string sourceKey, string eventKind, CancellationToken ct = default) => throw new InvalidOperationException("db down");
        public Task<DateTime?> LastReceivedAsync(string sourceKey, string eventKind, CancellationToken ct = default) => throw new InvalidOperationException("db down");
    }

    private async Task<Trigger> SeedTriggerAsync(Guid projectId, string repo, FiringSpec firing, string eventField)
    {
        var trigger = new Trigger(Guid.NewGuid(), projectId, $"t-{Guid.NewGuid():N}", "loop@1", repo,
            new Dictionary<string, TriggerBinding> { ["p"] = new TriggerBinding.FromEvent(eventField) },
            firing, TriggerState.Active, TriggerApproval.None, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        Assert.True(await _triggers.TryInsertAsync(trigger));
        return trigger;
    }

    private async Task<(Guid ProjectId, string Repo)> CreateProjectWithRepoAsync()
    {
        var repo = $"test-org/repo-{Guid.NewGuid():N}"[..24];
        var projectResp = await _client.PostAsJsonAsync("/api/projects", new { name = $"Trigger Intake {Guid.NewGuid():N}", description = "Webhook trigger intake" });
        projectResp.EnsureSuccessStatusCode();
        var projectId = (await projectResp.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetGuid();
        await _client.PostAsJsonAsync($"/api/projects/{projectId}/repos", new { repo });
        return (projectId, repo);
    }

    private Task<HttpResponseMessage> PostMergedPrAsync(string repo, string baseBranch, string mergeSha) =>
        PostMergedPrAsync(_client, repo, baseBranch, mergeSha);

    private static Task<HttpResponseMessage> PostMergedPrAsync(HttpClient client, string repo, string baseBranch, string mergeSha)
    {
        var payload = new
        {
            action = "closed",
            number = 7,
            pull_request = new
            {
                number = 7, merged = true, merge_commit_sha = mergeSha,
                html_url = $"https://github.com/{repo}/pull/7",
                head = new { @ref = "feature/x" }, @base = new { @ref = baseBranch },
            },
            repository = new { full_name = repo },
        };
        return client.SendAsync(SignedWebhooks.GitHubDelivery("pull_request", payload));
    }

    private Task<HttpResponseMessage> PostJiraTransitionAsync(string projectKey, string toStatus) =>
        PostJiraTransitionAsync(_client, projectKey, toStatus);

    private static Task<HttpResponseMessage> PostJiraTransitionAsync(HttpClient client, string projectKey, string toStatus)
    {
        var payload = new
        {
            webhookEvent = "jira:issue_updated",
            timestamp = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
            issue = new
            {
                id = Guid.NewGuid().ToString("N")[..6], key = $"{projectKey}-1",
                fields = new { summary = "Fix login", project = new { key = projectKey }, status = new { name = toStatus } },
            },
            changelog = new { items = new[] { new { field = "status", fromString = "To Do", toString = toStatus } } },
        };
        return client.SendAsync(SignedWebhooks.JiraDelivery(payload));
    }
}
