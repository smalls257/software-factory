using System.Net;
using System.Text;
using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;
using NSubstitute.ExceptionExtensions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class RunTrackerWritebackTests
{
    private sealed class StubHttpHandler(Func<HttpRequestMessage, HttpResponseMessage> handler) : HttpMessageHandler
    {
        public List<(HttpMethod Method, string Path, string? Body)> Requests { get; } = [];

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            var body = request.Content is null ? null : await request.Content.ReadAsStringAsync(ct);
            Requests.Add((request.Method, request.RequestUri?.PathAndQuery ?? "", body));
            return handler(request);
        }
    }

    private static GitHubService CreateGitHubService(StubHttpHandler handler)
    {
        var tokens = Substitute.For<IGitHubAppTokenProvider>();
        tokens.GetInstallationTokenAsync(Arg.Any<CancellationToken>()).Returns("ghs_test_token");
        var http = new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") };
        return new GitHubService(NullLogger<GitHubService>.Instance, tokens, http);
    }

    [Fact]
    public async Task CompletedRun_CommentsOnGitHubAndJira_LinksPr_AndClosesIssueWhenConfigured()
    {
        var runId = Guid.NewGuid();
        var taskId = Guid.NewGuid();
        var runs = Substitute.For<IRunRepository>();
        runs.GetByIdAsync(runId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new Run { Id = runId, TaskId = taskId, PrUrl = "https://github.com/me/app/pull/15" }));
        var tasks = Substitute.For<ITaskRepository>();
        tasks.GetByIdAsync(taskId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new FactoryTask { Id = taskId, Repo = "me/app", GithubIssueNumber = 42, JiraIssueKey = "PROJ-7" }));

        var ghHandler = new StubHttpHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent("{\"id\":1,\"html_url\":\"https://github.com/me/app/issues/42\",\"body\":\"ok\",\"number\":42,\"title\":\"t\",\"state\":\"closed\",\"labels\":[],\"created_at\":\"\",\"updated_at\":\"\"}", Encoding.UTF8, "application/json"),
        });
        var jira = Substitute.For<IJiraClient>();
        var attention = Substitute.For<IAttentionRepository>();
        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["OrchestratorUrl"] = "http://localhost:5085",
                ["GitHub:CloseIssueOnComplete"] = "true",
            })
            .Build();

        var sut = new RunTrackerWritebackService(
            runs, tasks, CreateGitHubService(ghHandler), jira, attention, config, NullLogger<RunTrackerWritebackService>.Instance);

        await sut.NotifyAsync(runId, RunStatus.Completed, prUrl: null, reason: "converged", CancellationToken.None);

        Assert.Contains(ghHandler.Requests, r => r.Method == HttpMethod.Post && r.Path == "/repos/me/app/issues/42/comments" && r.Body!.Contains("https://github.com/me/app/pull/15"));
        Assert.Contains(ghHandler.Requests, r => r.Method == HttpMethod.Patch && r.Path == "/repos/me/app/issues/42" && r.Body!.Contains("closed"));
        await jira.Received(1).AddCommentAsync("PROJ-7", Arg.Is<string>(s => s.Contains("Completed") && s.Contains("https://github.com/me/app/pull/15")), Arg.Any<CancellationToken>());
        await jira.Received(1).LinkPrAsync("PROJ-7", "https://github.com/me/app/pull/15", Arg.Any<CancellationToken>());
        await attention.DidNotReceive().CreateAsync(Arg.Any<AttentionItem>(), Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task ExternalTrackerFailure_InsertsAttentionItemAndStillWritesPeerTracker()
    {
        var runId = Guid.NewGuid();
        var taskId = Guid.NewGuid();
        var runs = Substitute.For<IRunRepository>();
        runs.GetByIdAsync(runId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new Run { Id = runId, TaskId = taskId }));
        var tasks = Substitute.For<ITaskRepository>();
        tasks.GetByIdAsync(taskId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new FactoryTask { Id = taskId, Repo = "me/app", GithubIssueNumber = 9, JiraIssueKey = "PROJ-9" }));

        var ghHandler = new StubHttpHandler(_ => new HttpResponseMessage(HttpStatusCode.InternalServerError)
        {
            Content = new StringContent("boom"),
        });
        var jira = Substitute.For<IJiraClient>();
        jira.AddCommentAsync(Arg.Any<string>(), Arg.Any<string>(), Arg.Any<CancellationToken>())
            .ThrowsAsync(new HttpRequestException("jira timeout"));
        var attention = Substitute.For<IAttentionRepository>();
        var sut = new RunTrackerWritebackService(
            runs, tasks, CreateGitHubService(ghHandler), jira, attention,
            new ConfigurationBuilder().Build(), NullLogger<RunTrackerWritebackService>.Instance);

        await sut.NotifyAsync(runId, RunStatus.Failed, reason: "tests failed", ct: CancellationToken.None);

        await attention.Received(1).CreateAsync(
            Arg.Is<AttentionItem>(a => a.RunId == runId && a.TaskId == taskId && a.EventType == "tracker_writeback_failed" && a.Node == "writeback:github"),
            Arg.Any<CancellationToken>());
        await attention.Received(1).CreateAsync(
            Arg.Is<AttentionItem>(a => a.RunId == runId && a.TaskId == taskId && a.EventType == "tracker_writeback_failed" && a.Node == "writeback:jira"),
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task SubmittedRunTasks_ForwardsSandboxModeAndNormalizesEmptyObserverRepo()
    {
        var project = new Project { Id = Guid.NewGuid(), Name = "obs-proj" };
        var projects = MethodStub.Of<IProjectRepository>(
            ("GetByIdAsync", (Guid id, CancellationToken _) => Maybe.From(project)));
        FactoryTask? created = null;
        var taskRepo = MethodStub.Of<ITaskRepository>(
            ("GetByIdAsync", (Guid _, CancellationToken _) => Maybe<FactoryTask>.None));
        var taskClaim = MethodStub.Of<ITaskClaim>(
            ("TryCreateAsync", (FactoryTask t, CancellationToken _) => { created = t; return true; }));
        var queue = MethodStub.Of<ITaskQueue>();
        var sut = new SubmittedRunTasks(projects, taskRepo, taskClaim, queue, NullLogger<SubmittedRunTasks>.Instance);

        var req = new SubmitRunRequest(
            "obs-proj", null, "Observe prod", "", "prod_observer@1",
            SandboxMode: "Docker", GithubIssueNumber: 77, JiraIssueKey: "OPS-12");
        var result = await sut.CommitAsync(req, project.Id, null, null, CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.NotNull(created);
        Assert.Equal("observer/none", created!.Repo);
        Assert.Null(created.RepoUrl);
        Assert.Equal(77, created.GithubIssueNumber);
        Assert.Equal("OPS-12", created.JiraIssueKey);
        using var doc = JsonDocument.Parse(created.LoopParamsJson!);
        Assert.Equal("docker", doc.RootElement.GetProperty("sandbox_mode").GetString());
    }

    [Fact]
    public async Task GitHubActionsReadService_ParsesRunsJobsDeploymentsAndHandles204Dispatch()
    {
        var handler = new StubHttpHandler(req =>
        {
            var path = req.RequestUri!.AbsolutePath;
            if (path.EndsWith("/actions/runs"))
                return JsonResp("{\"workflow_runs\":[{\"id\":101,\"name\":\"CI\",\"display_title\":\"Build\",\"workflow_id\":10,\"head_branch\":\"main\",\"head_sha\":\"abc\",\"status\":\"completed\",\"conclusion\":\"success\",\"event\":\"push\",\"run_number\":7,\"run_attempt\":1,\"html_url\":\"https://gh/101\",\"created_at\":\"2026-12-12T00:00:00Z\",\"updated_at\":\"2026-12-12T00:01:00Z\",\"actor\":{\"login\":\"octocat\"}}]}");
            if (path.EndsWith("/jobs"))
                return JsonResp("{\"jobs\":[{\"id\":202,\"run_id\":101,\"name\":\"test\",\"status\":\"completed\",\"conclusion\":\"success\",\"steps\":[{\"number\":1,\"name\":\"Run tests\",\"status\":\"completed\",\"conclusion\":\"success\"}]}]}");
            if (path.EndsWith("/deployments"))
                return JsonResp("[{\"id\":303,\"sha\":\"abc\",\"ref\":\"main\",\"task\":\"deploy\",\"environment\":\"prod\",\"creator\":{\"login\":\"octocat\"},\"created_at\":\"2026-12-12T00:00:00Z\",\"updated_at\":\"2026-12-12T00:01:00Z\"}]");
            if (path.EndsWith("/statuses"))
                return JsonResp("[{\"state\":\"success\",\"target_url\":\"https://app.example.com\",\"description\":\"Live\"}]");
            if (path.EndsWith("/dispatches"))
                return new HttpResponseMessage(HttpStatusCode.NoContent);
            return new HttpResponseMessage(HttpStatusCode.NotFound);
        });

        var gh = CreateGitHubService(handler);
        var runs = await gh.ListWorkflowRunsAsync("me/app", "main", "completed", 10);
        Assert.Single(runs);
        Assert.Equal(("CI", "octocat"), (runs[0].Name, runs[0].Actor));

        var jobs = await gh.ListWorkflowRunJobsAsync("me/app", 101);
        Assert.Single(jobs);
        Assert.Single(jobs[0].Steps);

        var deployments = await gh.ListDeploymentsAsync("me/app", "prod", 5);
        Assert.Single(deployments);
        Assert.Equal(("prod", "success", "https://app.example.com"), (deployments[0].Environment, deployments[0].State, deployments[0].TargetUrl));

        var dispatched = await gh.DispatchWorkflowAsync("me/app", "deploy.yml", new DispatchWorkflowRequest("main", new Dictionary<string, string> { ["env"] = "prod" }));
        Assert.True(dispatched.Dispatched);
    }

    [Fact]
    public async Task WritebackDisabledInPlatformSettings_SkipsGitHubAndJiraWriteback()
    {
        var runId = Guid.NewGuid();
        var taskId = Guid.NewGuid();
        var runs = Substitute.For<IRunRepository>();
        runs.GetByIdAsync(runId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new Run { Id = runId, TaskId = taskId, PrUrl = "https://github.com/me/app/pull/15" }));
        var tasks = Substitute.For<ITaskRepository>();
        tasks.GetByIdAsync(taskId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new FactoryTask { Id = taskId, Repo = "me/app", GithubIssueNumber = 42, JiraIssueKey = "PROJ-7" }));

        var ghHandler = new StubHttpHandler(_ => JsonResp("{}"));
        var jira = Substitute.For<IJiraClient>();
        var attention = Substitute.For<IAttentionRepository>();
        var settings = Substitute.For<IFactorySettingsRepository>();
        settings.GetAsync(RunTrackerWritebackService.WritebackEnabledKey, Arg.Any<CancellationToken>())
            .Returns("false");

        var sut = new RunTrackerWritebackService(
            runs, tasks, CreateGitHubService(ghHandler), jira, attention,
            new ConfigurationBuilder().Build(), NullLogger<RunTrackerWritebackService>.Instance, settings);

        await sut.NotifyAsync(runId, RunStatus.Completed, prUrl: null, reason: "converged", CancellationToken.None);

        Assert.Empty(ghHandler.Requests);
        await jira.DidNotReceive().AddCommentAsync(Arg.Any<string>(), Arg.Any<string>(), Arg.Any<CancellationToken>());
    }

    private static HttpResponseMessage JsonResp(string json) =>
        new(HttpStatusCode.OK) { Content = new StringContent(json, Encoding.UTF8, "application/json") };
}
