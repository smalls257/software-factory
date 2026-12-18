using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Mediator;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Jira;

public class JiraIssuesControllerTests
{
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly IJiraClient _jira = Substitute.For<IJiraClient>();
    private readonly IMediator _mediator = Substitute.For<IMediator>();
    private readonly Guid _projectId = Guid.NewGuid();
    private readonly Project _project;

    public JiraIssuesControllerTests()
    {
        _project = new Project
        {
            Id = _projectId,
            Name = "payments-service",
            JiraProjectKey = "PAY",
            DefaultLoopRef = "delivery_pipeline@1",
            SlotOverrides = new Dictionary<string, object?> { ["stack"] = "python" },
            IntakeFilter = new JiraIntakeFilter
            {
                IssueTypes = ["Sub-task"],
                Statuses = ["Ready for Dev"],
                IncludeLabels = ["factory-ready"],
                ParentEpic = "PAY-400",
                IntakeMode = "manual_queue",
            },
            Repos = [new ProjectRepo { Repo = "org/payments", RepoUrl = "https://github.com/org/payments.git" }],
        };
        _projects.GetByIdAsync(_projectId, Arg.Any<CancellationToken>()).Returns(Maybe.From(_project));
        _projects.GetByNameAsync(_project.Name, Arg.Any<CancellationToken>()).Returns(Maybe.From(_project));

        var listHandler = new ListProjectJiraIssuesHandler(
            _projects, _jira, NullLogger<ListProjectJiraIssuesHandler>.Instance);
        var getProjectHandler = new GetProjectHandler(_projects);
        _mediator.Send(Arg.Any<ListProjectJiraIssuesQuery>(), Arg.Any<CancellationToken>())
            .Returns(ci => listHandler.Handle(ci.Arg<ListProjectJiraIssuesQuery>(), ci.Arg<CancellationToken>()));
        _mediator.Send(Arg.Any<GetProjectQuery>(), Arg.Any<CancellationToken>())
            .Returns(ci => getProjectHandler.Handle(ci.Arg<GetProjectQuery>(), ci.Arg<CancellationToken>()));
    }

    private JiraIssuesController CreateController(string baseUrl = "https://acme.atlassian.net") =>
        new(_mediator, _jira, Options.Create(new JiraOptions { BaseUrl = baseUrl }), NullLogger<JiraIssuesController>.Instance);

    [Fact]
    public async Task List_Returns503_WhenJiraBaseUrlIsNotConfigured()
    {
        var sut = CreateController(baseUrl: "");

        var res = await sut.List(_projectId, applyFilter: true);

        var status = Assert.IsType<ObjectResult>(res);
        Assert.Equal(503, status.StatusCode);
        Assert.Equal("jira_not_configured", status.Value);
    }

    [Fact]
    public async Task List_WithApplyFilterFalse_ReturnsUnwrappedSummaryArray()
    {
        _jira.SearchProjectIssuesAsync("PAY", Arg.Any<CancellationToken>())
            .Returns([new JiraIssue("PAY-412", "Add unique index", "Desc", "Ready for Dev", "Sub-task", "PAY-400", ["factory-ready"])]);
        var sut = CreateController();

        var res = await sut.List(_projectId, applyFilter: false);

        var ok = Assert.IsType<OkObjectResult>(res);
        var list = Assert.IsAssignableFrom<IReadOnlyList<JiraIssueSummary>>(ok.Value);
        var single = Assert.Single(list);
        Assert.Equal("PAY-412", single.Key);
        Assert.Equal("Sub-task", single.IssueType);
        Assert.Equal("PAY-400", single.ParentKey);
        Assert.Equal("Ready for Dev", single.Status);
        Assert.Equal(["factory-ready"], single.Labels);
        Assert.Equal("https://acme.atlassian.net/browse/PAY-412", single.Url);
    }

    [Theory]
    [InlineData("https://acme.atlassian.net/", "PAY-1", "https://acme.atlassian.net/browse/PAY-1")]
    [InlineData(" https://acme.atlassian.net ", "PAY-1", "https://acme.atlassian.net/browse/PAY-1")]
    [InlineData("", "PAY-1", null)]
    [InlineData("   ", "PAY-1", null)]
    public void BuildBrowseUrl_UsesConfiguredBaseUrl_AndIsNullWithoutOne(string baseUrl, string key, string? expected)
    {
        Assert.Equal(expected, JiraIssuesController.BuildBrowseUrl(baseUrl, key));
    }

    [Fact]
    public async Task List_WithApplyFilterTrue_ExecutesComputedJqlAndReturnsEnvelope()
    {
        string? capturedJql = null;
        _jira.SearchIssuesAsync(Arg.Do<string>(q => capturedJql = q), Arg.Any<CancellationToken>())
            .Returns([new JiraIssue("PAY-415", "Retry backoff", "", "Ready for Dev", "Sub-task", "PAY-400", ["factory-ready"])]);
        var sut = CreateController();

        var res = await sut.List(_projectId, applyFilter: true);

        var ok = Assert.IsType<OkObjectResult>(res);
        var body = Assert.IsType<FilteredJiraIssuesResponse>(ok.Value);
        Assert.Equal(capturedJql, body.Jql);
        Assert.Contains("issuetype in (\"Sub-task\")", body.Jql);
        Assert.Contains("parent = \"PAY-400\"", body.Jql);
        Assert.Equal("PAY-415", Assert.Single(body.Issues).Key);
    }

    [Fact]
    public async Task List_Maps404WhenProjectMissing_And400WhenJiraKeyMissing()
    {
        var sut = CreateController();
        var missingId = Guid.NewGuid();
        _projects.GetByIdAsync(missingId, Arg.Any<CancellationToken>()).Returns(Maybe<Project>.None);

        Assert.IsType<NotFoundResult>(await sut.List(missingId));

        _project.JiraProjectKey = null;
        Assert.IsType<BadRequestObjectResult>(await sut.List(_projectId));
    }

    [Fact]
    public async Task RunIssue_LaunchesSubTaskWithProjectDefaultLoopSlotsAndJiraKey()
    {
        _jira.GetIssueAsync("PAY-412", Arg.Any<CancellationToken>())
            .Returns(new JiraIssue("PAY-412", "Add unique index", "Ensure webhook idempotency", "Ready for Dev", "Sub-task", "PAY-400", ["factory-ready"]));

        var runs = new InMemoryRuns();
        var pins = new KnownLoopsPinResolver();
        pins.Teach("delivery_pipeline@1");
        var storedTasks = new Dictionary<Guid, FactoryTask>();
        var taskRepo = MethodStub.Of<ITaskRepository>(
            ("GetByIdAsync", (Guid id, CancellationToken ct) => storedTasks.TryGetValue(id, out var t) ? Maybe.From(t) : Maybe<FactoryTask>.None));
        var taskClaim = MethodStub.Of<ITaskClaim>(
            ("TryCreateAsync", (FactoryTask t, CancellationToken ct) => storedTasks.TryAdd(t.Id, t)));
        var runTasks = new SubmittedRunTasks(_projects, taskRepo, taskClaim, MethodStub.Of<ITaskQueue>(), NullLogger<SubmittedRunTasks>.Instance);
        var submitHandler = SubmitRunHandlerFactory.Create(_projects, runTasks, pins, new InMemoryRunControl(runs), runs);
        var sut = CreateController();

        var res = await sut.RunIssue(_projectId, "PAY-412", new RunJiraIssueRequest(PostComment: true), submitHandler);

        var accepted = Assert.IsType<AcceptedResult>(res);
        var payload = Assert.IsType<RunJiraIssueResponse>(accepted.Value);
        Assert.Equal("PAY-412", payload.JiraIssueKey);

        var cut = Assert.Single(pins.Cuts);
        Assert.Equal("delivery_pipeline@1", cut.Loop);
        Assert.Equal("python", cut.Params["stack"]);

        var task = storedTasks[payload.TaskId];
        Assert.Equal("PAY-412", task.JiraIssueKey);
        Assert.Equal("org/payments", task.Repo);
        Assert.Contains("PAY-412 (Sub-task of PAY-400): Add unique index", task.Description);
        await _jira.Received(1).AddCommentAsync("PAY-412", Arg.Is<string>(s => s.Contains(payload.RunId.ToString())), Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task RunIssue_Maps404ForMissingJiraIssue_And422ForUnresolvedLoop()
    {
        var runs = new InMemoryRuns();
        var pins = new KnownLoopsPinResolver();
        var submitHandler = SubmitRunHandlerFactory.Create(
            _projects, new InMemorySubmittedTasks(), pins, new InMemoryRunControl(runs), runs);
        var sut = CreateController();

        _jira.GetIssueAsync("PAY-999", Arg.Any<CancellationToken>())
            .Returns<JiraIssue>(_ => throw new HttpRequestException("Jira GET /rest/api/3/issue/PAY-999 → 404", null, System.Net.HttpStatusCode.NotFound));
        var notFound = Assert.IsType<NotFoundObjectResult>(await sut.RunIssue(_projectId, "PAY-999", null, submitHandler));
        Assert.Equal(404, notFound.StatusCode);

        _jira.GetIssueAsync("PAY-412", Arg.Any<CancellationToken>())
            .Returns(new JiraIssue("PAY-412", "Fix", "", "Ready", "Bug", null, []));
        var badLoop = Assert.IsType<ObjectResult>(
            await sut.RunIssue(_projectId, "PAY-412", new RunJiraIssueRequest(Loop: "unknown@99"), submitHandler));
        Assert.Equal(422, badLoop.StatusCode);
    }
}
