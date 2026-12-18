using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.GitHub;
using FactoryOrchestrator.Tests.Unit.Runs;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

public class GitHubIssuesTests
{
    private sealed class StubHttpHandler : HttpMessageHandler
    {
        private readonly Queue<(Func<HttpRequestMessage, bool>? Match, HttpStatusCode Status, string Body)> _responses = new();
        public List<(HttpMethod Method, string PathAndQuery, string? Body)> Requests { get; } = [];

        public void Enqueue(HttpStatusCode status, string body, Func<HttpRequestMessage, bool>? match = null) =>
            _responses.Enqueue((match, status, body));

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            var body = request.Content is null ? null : await request.Content.ReadAsStringAsync(ct);
            Requests.Add((request.Method, request.RequestUri!.PathAndQuery, body));
            var entry = _responses.Dequeue();
            if (entry.Match is not null && !entry.Match(request))
                throw new Xunit.Sdk.XunitException($"Unexpected request {request.Method} {request.RequestUri!.PathAndQuery}");
            return new HttpResponseMessage(entry.Status)
            {
                Content = new StringContent(entry.Body, Encoding.UTF8, "application/json"),
            };
        }
    }

    private sealed class FixedTokenProvider(string token, string mode = "pat") : IGitHubAppTokenProvider
    {
        public Task<string> GetInstallationTokenAsync(CancellationToken ct = default) => Task.FromResult(token);
        public string Mode => mode;
    }

    private static string GeneratePemKey()
    {
        using var rsa = RSA.Create(2048);
        var pkcs8 = rsa.ExportPkcs8PrivateKey();
        var b64 = Convert.ToBase64String(pkcs8);
        var sb = new StringBuilder();
        sb.AppendLine("-----BEGIN PRIVATE KEY-----");
        for (var i = 0; i < b64.Length; i += 64)
            sb.AppendLine(b64.Substring(i, Math.Min(64, b64.Length - i)));
        sb.AppendLine("-----END PRIVATE KEY-----");
        return sb.ToString();
    }

    private static GitHubAppTokenProvider CreateProvider(
        Dictionary<string, string?> env, StubHttpHandler? handler = null)
    {
        var http = new HttpClient(handler ?? new StubHttpHandler()) { BaseAddress = new Uri("https://api.github.com") };
        return new GitHubAppTokenProvider(
            http,
            NullLogger<GitHubAppTokenProvider>.Instance,
            k => env.TryGetValue(k, out var v) ? v : null);
    }

    private static GitHubService CreateGitHubService(StubHttpHandler handler, string token = "ghp_test123", string mode = "pat")
    {
        var http = new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") };
        return new GitHubService(
            NullLogger<GitHubService>.Instance,
            new FixedTokenProvider(token, mode),
            http,
            () => mode);
    }

    // ── Auth mode tests ──────────────────────────────────────────────────────

    [Fact]
    public async Task AuthMode_Pat_UsesGitHubTokenAndReportsPat()
    {
        var sut = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "pat",
            ["GITHUB_TOKEN"] = "ghp_real_pat_value",
        });

        Assert.Equal("pat", sut.ActiveAuthMode);
        Assert.Equal("pat", sut.GetAuthMode());
        Assert.Equal("ghp_real_pat_value", await sut.GetInstallationTokenAsync());
    }

    [Fact]
    public async Task AuthMode_Pat_MissingToken_ThrowsLoudlyAndReportsUnconfigured()
    {
        var sut = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "pat",
            ["GITHUB_TOKEN"] = "ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        });

        Assert.Equal("unconfigured", sut.ActiveAuthMode);
        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() => sut.GetInstallationTokenAsync());
        Assert.Contains("GITHUB_TOKEN", ex.Message);
    }

    [Fact]
    public async Task AuthMode_Auto_PlaceholderAppIdWithValidPat_UsesPat()
    {
        var sut = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "auto",
            ["GITHUB_APP_ID"] = "000000",
            ["GITHUB_TOKEN"] = "ghp_auto_pat_456",
        });

        Assert.Equal("pat", sut.ActiveAuthMode);
        Assert.Equal("ghp_auto_pat_456", await sut.GetInstallationTokenAsync());
    }

    [Fact]
    public async Task AuthMode_Auto_RealAppIdAndPem_PrefersAppOverPat()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.OK, """{"token":"ghs_app_minted","expires_at":"2099-01-01T00:00:00Z"}""");
        var sut = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "auto",
            ["GITHUB_APP_ID"] = "12345",
            ["GITHUB_APP_INSTALLATION_ID"] = "67890",
            ["GITHUB_APP_PRIVATE_KEY"] = GeneratePemKey(),
            ["GITHUB_TOKEN"] = "ghp_should_not_be_used",
        }, handler);

        Assert.Equal("app", sut.ActiveAuthMode);
        Assert.Equal("ghs_app_minted", await sut.GetInstallationTokenAsync());
        Assert.Single(handler.Requests);
    }

    [Fact]
    public async Task AuthMode_InvalidMode_ThrowsOnTokenRequest()
    {
        var sut = CreateProvider(new() { ["GITHUB_AUTH_MODE"] = "bogus" });

        Assert.Equal("unconfigured", sut.ActiveAuthMode);
        await Assert.ThrowsAsync<InvalidOperationException>(() => sut.GetInstallationTokenAsync());
    }

    // ── Status & repos tests ─────────────────────────────────────────────────

    [Fact]
    public async Task GetStatus_PatMode_CallsUserAndReturnsConnectedWithLogin()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.OK, """{"login":"octocat"}""");
        var svc = CreateGitHubService(handler, mode: "pat");

        var status = await svc.GetStatusAsync();

        Assert.True(status.Connected);
        Assert.Equal("pat", status.Mode);
        Assert.Equal("octocat", status.Login);
        Assert.Null(status.Error);
        Assert.Equal("/user", handler.Requests[0].PathAndQuery);
    }

    [Fact]
    public async Task GetStatus_AppMode_CallsInstallationReposAndReturnsRepoCount()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.OK, """{"total_count":4,"repositories":[]}""");
        var svc = CreateGitHubService(handler, token: "ghs_app", mode: "app");

        var status = await svc.GetStatusAsync();

        Assert.True(status.Connected);
        Assert.Equal("app", status.Mode);
        Assert.Equal(4, status.RepoCount);
        Assert.Equal("/installation/repositories?per_page=1", handler.Requests[0].PathAndQuery);
    }

    [Fact]
    public async Task GetStatus_Unconfigured_ReturnsDisconnectedWithError()
    {
        var provider = CreateProvider(new());
        var handler = new StubHttpHandler();
        var http = new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") };
        var svc = new GitHubService(NullLogger<GitHubService>.Instance, provider, http);

        var status = await svc.GetStatusAsync();

        Assert.False(status.Connected);
        Assert.Equal("unconfigured", status.Mode);
        Assert.False(string.IsNullOrWhiteSpace(status.Error));
    }

    [Fact]
    public async Task ListRepos_PatAndAppModes_UseExpectedEndpoints()
    {
        var patHandler = new StubHttpHandler();
        patHandler.Enqueue(HttpStatusCode.OK, """[{"full_name":"acme/api","default_branch":"main","private":true,"html_url":"https://github.com/acme/api"}]""");
        var patRepos = await CreateGitHubService(patHandler, mode: "pat").ListReposAsync();

        Assert.Single(patRepos);
        Assert.Equal("acme/api", patRepos[0].FullName);
        Assert.True(patRepos[0].Private);
        Assert.Equal("/user/repos?per_page=100&sort=updated", patHandler.Requests[0].PathAndQuery);

        var appHandler = new StubHttpHandler();
        appHandler.Enqueue(HttpStatusCode.OK, """{"total_count":1,"repositories":[{"full_name":"acme/web","default_branch":"develop","private":false,"html_url":"https://github.com/acme/web"}]}""");
        var appRepos = await CreateGitHubService(appHandler, mode: "app").ListReposAsync();

        Assert.Single(appRepos);
        Assert.Equal("acme/web", appRepos[0].FullName);
        Assert.Equal("develop", appRepos[0].DefaultBranch);
        Assert.Equal("/installation/repositories?per_page=100", appHandler.Requests[0].PathAndQuery);
    }

    // ── Issues workflow tests ────────────────────────────────────────────────

    [Fact]
    public async Task ListIssues_FiltersOutPullRequestsAndMapsFields()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.OK, """
            [
              {
                "number": 10,
                "title": "Real bug",
                "body": "Steps to repro",
                "state": "open",
                "labels": [{"name": "bug", "color": "d73a4a"}],
                "html_url": "https://github.com/acme/api/issues/10",
                "user": {"login": "alice", "avatar_url": "https://avatars/alice"},
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-02T00:00:00Z"
              },
              {
                "number": 11,
                "title": "A PR disguised as issue",
                "state": "open",
                "labels": [],
                "html_url": "https://github.com/acme/api/pull/11",
                "pull_request": {"url": "https://api.github.com/repos/acme/api/pulls/11"},
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-02T00:00:00Z"
              }
            ]
            """);
        var svc = CreateGitHubService(handler);

        var issues = await svc.ListIssuesAsync("acme/api", "open", "bug,triage");

        Assert.Single(issues);
        Assert.Equal(10, issues[0].Number);
        Assert.Equal("Real bug", issues[0].Title);
        Assert.Equal("alice", issues[0].User?.Login);
        Assert.Equal("bug", Assert.Single(issues[0].Labels).Name);
        Assert.Equal("/repos/acme/api/issues?state=open&per_page=100&labels=bug%2Ctriage", handler.Requests[0].PathAndQuery);
    }

    [Fact]
    public async Task PostCommentAndUpdateIssue_SendExpectedPayloads()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.Created, """{"id":99001,"html_url":"https://github.com/acme/api/issues/5#issuecomment-99001","body":"On it"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"number":5,"title":"Bug","body":"","state":"closed","labels":[{"name":"done","color":"0e8a16"}],"html_url":"https://github.com/acme/api/issues/5","created_at":"2026-01-01T00:00:00Z","updated_at":"2026-01-02T00:00:00Z"}""");
        var svc = CreateGitHubService(handler);

        var comment = await svc.PostIssueCommentAsync("acme/api", 5, "On it");
        var updated = await svc.UpdateIssueAsync("acme/api", 5, new UpdateIssueRequest(State: "closed"));

        Assert.Equal(99001, comment.Id);
        Assert.Equal("On it", comment.Body);
        Assert.Equal("closed", updated.State);
        Assert.DoesNotContain("labels", handler.Requests[1].Body!);
        Assert.Contains("\"state\":\"closed\"", handler.Requests[1].Body!);
    }

    private sealed class CapturingSubmittedTasks : ISubmittedRunTasks
    {
        public List<SubmitRunRequest> Requests { get; } = [];

        public Task<Result<FactoryTask?, SubmitRunError>> FindToReuseAsync(
            SubmitRunRequest req, Guid projectId, CancellationToken ct) =>
            Task.FromResult(Result.Success<FactoryTask?, SubmitRunError>(null));

        public Task<Result<CommittedTask, SubmitRunError>> CommitAsync(
            SubmitRunRequest req, Guid projectId, FactoryTask? reusedTask, SubmissionIdentity? identity, CancellationToken ct)
        {
            Requests.Add(req);
            var task = new FactoryTask
            {
                Id = identity?.TaskId ?? Guid.NewGuid(),
                Status = FactoryTaskStatus.Running,
                LoopRef = req.Loop,
                Description = req.Task ?? "",
            };
            return Task.FromResult(Result.Success<CommittedTask, SubmitRunError>(
                new CommittedTask(task, null, Guid.NewGuid())));
        }

        public Task ReleaseUnstartedAsync(CommittedTask committed, string cause) => Task.CompletedTask;
    }

    [Fact]
    public async Task RunIssue_SubmitsRunWithIssueDescriptionAndOptionallyPostsComment()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.OK, """
            {
              "number": 42,
              "title": "Fix webhook retry",
              "body": "Retries should be idempotent.",
              "state": "open",
              "labels": [],
              "html_url": "https://github.com/acme/api/issues/42",
              "created_at": "2026-01-01T00:00:00Z",
              "updated_at": "2026-01-02T00:00:00Z"
            }
            """);
        handler.Enqueue(HttpStatusCode.Created, """{"id":55,"html_url":"https://github.com/acme/api/issues/42#issuecomment-55","body":"Started"}""");

        var runs = new InMemoryRuns();
        var tasks = new CapturingSubmittedTasks();
        var pins = new KnownLoopsPinResolver();
        pins.Teach("build@1");
        var project = new Project { Id = Guid.NewGuid(), Name = "acme" };
        var submitRun = SubmitRunHandlerFactory.Create(
            RepositoryStubs.ProjectsByName(project), tasks, pins, new InMemoryRunControl(runs), runs);
        var controller = new GitHubController(CreateGitHubService(handler), NullLogger<GitHubController>.Instance);

        var actionResult = await controller.RunIssue(
            "acme", "api", 42,
            new RunIssueRequest("acme", "build@1", PostComment: true),
            submitRun, CancellationToken.None);

        var accepted = Assert.IsType<AcceptedResult>(actionResult);
        var payload = Assert.IsType<RunIssueResponse>(accepted.Value);
        Assert.Equal(42, payload.IssueNumber);
        Assert.Single(runs.Runs);
        var submitted = Assert.Single(tasks.Requests);
        Assert.Equal("#42: Fix webhook retry\n\nRetries should be idempotent.", submitted.Task);
        Assert.Equal("acme/api", submitted.Repo);
        Assert.Equal(42, submitted.GithubIssueNumber);
        Assert.Equal(2, handler.Requests.Count);
        Assert.Equal(HttpMethod.Post, handler.Requests[1].Method);
        Assert.Contains(payload.RunId.ToString(), handler.Requests[1].Body!);
    }

    [Fact]
    public async Task RunIssue_WithoutPostComment_DoesNotPostComment_AndMissingProjectReturns404()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.OK, """{"number":9,"title":"No body","body":null,"state":"open","labels":[],"html_url":"u","created_at":"c","updated_at":"u"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"number":9,"title":"No body","body":null,"state":"open","labels":[],"html_url":"u","created_at":"c","updated_at":"u"}""");

        var runs = new InMemoryRuns();
        var tasks = new CapturingSubmittedTasks();
        var pins = new KnownLoopsPinResolver();
        pins.Teach("build@1");
        var project = new Project { Id = Guid.NewGuid(), Name = "acme" };
        var submitRun = SubmitRunHandlerFactory.Create(
            RepositoryStubs.ProjectsByName(project), tasks, pins, new InMemoryRunControl(runs), runs);
        var controller = new GitHubController(CreateGitHubService(handler), NullLogger<GitHubController>.Instance);

        var okResult = await controller.RunIssue(
            "acme", "api", 9, new RunIssueRequest("acme", "build@1"), submitRun, CancellationToken.None);
        Assert.IsType<AcceptedResult>(okResult);
        Assert.Equal("#9: No body", Assert.Single(tasks.Requests).Task);
        Assert.Single(handler.Requests);

        var notFound = await controller.RunIssue(
            "acme", "api", 9, new RunIssueRequest("missing", "build@1"), submitRun, CancellationToken.None);
        var status = Assert.IsType<ObjectResult>(notFound);
        Assert.Equal(404, status.StatusCode);
    }

    // ── FiringSpec, Event, and Webhook Parser tests ──────────────────────────

    [Fact]
    public void FiringSpec_GitHubIssue_RoundTripsAndMatchesWithFilters()
    {
        FiringSpec spec = new FiringSpec.GitHubIssue("factory", "labeled");
        var json = JsonSerializer.Serialize(spec);
        Assert.Contains("\"kind\":\"github_issue\"", json);
        Assert.Equal(spec, JsonSerializer.Deserialize<FiringSpec>(json));

        var evt = new GitHubIssueEvent(
            "acme/api", "42", "Fix retry", "Body", "https://github.com/acme/api/issues/42", "factory", "labeled");

        Assert.True(spec.Matches(evt, "ACME/API"));
        Assert.False(spec.Matches(evt with { Label = "bug" }, "acme/api"));
        Assert.False(spec.Matches(evt with { Action = "opened" }, "acme/api"));
        Assert.False(spec.Matches(evt, "other/repo"));
        Assert.True(new FiringSpec.GitHubIssue(null, null).Matches(evt, "acme/api"));
        Assert.Equal(spec.SuppliedFields, evt.Fields().Keys.ToHashSet());
    }

    [Fact]
    public void GitHubIssueParser_ParsesOpenedAndLabeledEventsAndIgnoresOthers()
    {
        var labeled = JsonDocument.Parse("""
            {
              "action": "labeled",
              "label": {"name": "factory"},
              "issue": {
                "id": 9001,
                "number": 7,
                "title": "Add auth mode",
                "body": "Support PAT",
                "html_url": "https://github.com/acme/api/issues/7",
                "updated_at": "2026-01-01T00:00:00Z"
              },
              "repository": {"full_name": "acme/api"}
            }
            """).RootElement;

        var evt = GitHubIssueParser.TryParse(labeled, out var problem);
        Assert.Null(problem);
        Assert.Equal(
            new GitHubIssueEvent("acme/api", "7", "Add auth mode", "Support PAT",
                "https://github.com/acme/api/issues/7", "factory", "labeled"),
            evt);
        Assert.Equal("github-issue:9001:labeled:factory:2026-01-01T00:00:00Z", GitHubIssueParser.DedupeKey(labeled));

        var opened = JsonDocument.Parse("""
            {
              "action": "opened",
              "issue": {"id": 9001, "number": 7, "title": "Add auth mode", "labels": [{"name": "triage"}]},
              "repository": {"full_name": "acme/api"}
            }
            """).RootElement;
        var openedEvt = GitHubIssueParser.TryParse(opened);
        Assert.NotNull(openedEvt);
        Assert.Equal("triage", openedEvt.Label);
        Assert.Equal("github-issue:9001:opened", GitHubIssueParser.DedupeKey(opened));

        var closed = JsonDocument.Parse("""{"action": "closed", "issue": {"number": 7}}""").RootElement;
        Assert.Null(GitHubIssueParser.TryParse(closed, out var closedProblem));
        Assert.Null(closedProblem);
    }

    // ── Artifact PR allowlist & Git PR creation tests ───────────────────────

    [Theory]
    [InlineData("AGENTS.md")]
    [InlineData("orchestrator/src/AGENTS.md")]
    [InlineData("loops/delivery_pipeline.py")]
    [InlineData("loops/health_check.json")]
    [InlineData("agents/coder.json")]
    [InlineData("factory/catalog_nodes/http_health_probe.py")]
    [InlineData("skills/dotnet-clean-endpoints/SKILL.md")]
    [InlineData(".agents/skills/add-endpoint/SKILL.md")]
    [InlineData("prompts/implement-task.md")]
    [InlineData(".mcp.json")]
    [InlineData("mcps/repo-tools.json")]
    [InlineData("factory-plugin.json")]
    [InlineData(".claude-plugin/plugin.json")]
    [InlineData("plugins/ops-bundle/plugin.json")]
    public void ArtifactPathPolicy_AcceptsAllowlistedPaths(string validPath)
    {
        var result = ArtifactPathPolicy.Validate($"  {validPath}  ");

        Assert.True(result.IsSuccess);
        Assert.Equal(validPath, result.Value);
    }

    [Theory]
    [InlineData("")]
    [InlineData("/etc/passwd")]
    [InlineData("../escape.py")]
    [InlineData("loops/../secrets.env")]
    [InlineData("loops/sub/nested.py")]
    [InlineData("loops/.py")]
    [InlineData(".github/workflows/pwn.yml")]
    [InlineData("orchestrator/Program.cs")]
    public void ArtifactPathPolicy_RejectsDisallowedAndTraversalPaths(string badPath)
    {
        var result = ArtifactPathPolicy.Validate(badPath);

        Assert.True(result.IsFailure);
    }

    [Fact]
    public async Task CreateArtifactPr_NewLoopFile_Handles404LookupCreatesBranchCommitsAndOpensPr()
    {
        var handler = new StubHttpHandler();
        handler.Enqueue(HttpStatusCode.NotFound, """{"message":"Not Found"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"default_branch":"main"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"object":{"sha":"base123"}}""");
        handler.Enqueue(HttpStatusCode.Created, """{"ref":"refs/heads/studio/loops-custom.py"}""");
        handler.Enqueue(HttpStatusCode.Created, """{"content":{"sha":"blob999"}}""");
        handler.Enqueue(HttpStatusCode.Created, """{"html_url":"https://github.com/acme/assets/pull/34"}""");

        var controller = new GitHubController(CreateGitHubService(handler), NullLogger<GitHubController>.Instance);
        var res = await controller.CreateArtifactPr(
            "acme", "assets",
            new CreateArtifactPrRequest("loops/custom.py", "@loop(name=\"custom\")\ndef custom(): pass"),
            CancellationToken.None);

        var ok = Assert.IsType<OkObjectResult>(res);
        var payload = Assert.IsType<CreateArtifactPrResponse>(ok.Value);
        Assert.Equal("https://github.com/acme/assets/pull/34", payload.PrUrl);
        Assert.Equal("loops/custom.py", payload.Path);
        Assert.StartsWith("studio/loops-custom-py-", payload.Branch);
        Assert.Equal(6, handler.Requests.Count);
        Assert.Equal("/repos/acme/assets/contents/loops/custom.py", handler.Requests[0].PathAndQuery);
        Assert.DoesNotContain("\"sha\":", handler.Requests[4].Body!);
    }

    [Fact]
    public async Task CreateArtifactPr_ExistingAgentFile_AutoIncludesFetchedSha_AndDisallowedPathReturns400()
    {
        var handler = new StubHttpHandler();
        var existingContentB64 = Convert.ToBase64String(Encoding.UTF8.GetBytes("{}"));
        handler.Enqueue(HttpStatusCode.OK, $$$"""{"content":"{{{existingContentB64}}}","sha":"existing_sha_77"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"default_branch":"main"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"object":{"sha":"base123"}}""");
        handler.Enqueue(HttpStatusCode.Created, """{"ref":"refs/heads/studio/agents-coder.json"}""");
        handler.Enqueue(HttpStatusCode.OK, """{"content":{"sha":"blob999"}}""");
        handler.Enqueue(HttpStatusCode.Created, """{"html_url":"https://github.com/acme/assets/pull/35"}""");

        var controller = new GitHubController(CreateGitHubService(handler), NullLogger<GitHubController>.Instance);
        var okRes = await controller.CreateArtifactPr(
            "acme", "assets",
            new CreateArtifactPrRequest("agents/coder.json", "{\"name\":\"coder\"}"),
            CancellationToken.None);
        Assert.IsType<OkObjectResult>(okRes);
        Assert.Contains("\"sha\":\"existing_sha_77\"", handler.Requests[4].Body!);

        var badRes = await controller.CreateArtifactPr(
            "acme", "assets",
            new CreateArtifactPrRequest("../escape", "pwn"),
            CancellationToken.None);
        Assert.IsType<BadRequestObjectResult>(badRes);
    }
}
