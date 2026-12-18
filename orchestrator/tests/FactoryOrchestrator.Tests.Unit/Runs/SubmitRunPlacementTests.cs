using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class SubmitRunPlacementTests
{
    private const string Loop = "build@1.0.0";
    private readonly InMemoryRuns _runs = new();
    private readonly InMemorySubmittedTasks _tasks = new();
    private readonly KnownLoopsPinResolver _pins = new();
    private readonly FixedPlacementResolver _placements = new();
    private readonly Project _project = new() { Id = Guid.NewGuid(), Name = "acme", DefaultEngine = "cli" };
    private readonly SubmitRunHandler _sut;

    public SubmitRunPlacementTests()
    {
        _pins.Teach(Loop);
        _sut = SubmitRunHandlerFactory.Create(
            RepositoryStubs.ProjectsByName(_project), _tasks, _pins, new InMemoryRunControl(_runs), _runs,
            placements: _placements);
    }

    private static SubmitRunRequest Request(string? mode = null, string? engine = null,
        IReadOnlyDictionary<string, object?>? slots = null) =>
        new("acme", null, "ship it", "org/repo", Loop, Params: slots, SandboxMode: mode, Engine: engine);

    [Fact]
    public async Task The_pin_is_cut_with_the_resolved_engine_and_sandbox_mode_in_its_params()
    {
        _placements.Placement = new RunPlacement("local", "cli", PlacementSource.Project);

        await _sut.HandleAsync(Request(), CancellationToken.None);

        var cut = _pins.Cuts.Single().Params;
        Assert.Equal(("local", "cli"), (cut["sandbox_mode"], cut["engine"]));
    }

    [Fact]
    public async Task The_task_row_is_written_from_the_same_resolved_request_as_the_pin()
    {
        _placements.Placement = new RunPlacement("codespaces", "cli", PlacementSource.PlatformDefault);

        await _sut.HandleAsync(Request(), CancellationToken.None);

        var stored = Assert.Single(_tasks.CommittedRequests).EffectiveLoopParams()!;
        var cut = _pins.Cuts.Single().Params;
        Assert.Equal(("codespaces", "cli"), (stored["sandbox_mode"], stored["engine"]));
        Assert.Equal((stored["sandbox_mode"], stored["engine"]), (cut["sandbox_mode"], cut["engine"]));
    }

    [Fact]
    public async Task The_result_reports_where_the_run_was_placed_and_which_level_chose_the_engine()
    {
        _placements.Placement = new RunPlacement("docker", "pi", PlacementSource.Run);

        var result = await _sut.HandleAsync(Request("docker", "pi"), CancellationToken.None);

        Assert.Equal(new RunPlacement("docker", "pi", PlacementSource.Run), result.Value.Placement);
        Assert.Equal("run", result.Value.Placement!.EngineSourceWire);
    }

    [Fact]
    public async Task The_resolver_is_asked_what_the_caller_named_and_the_projects_default_engine()
    {
        await _sut.HandleAsync(Request("local", "pi"), CancellationToken.None);

        var asked = _placements.Asked.Single();
        Assert.Equal(("local", "pi", "cli", "acme"), (asked.SandboxMode, asked.Engine, asked.ProjectDefaultEngine, asked.ProjectName));
    }

    [Fact]
    public async Task A_sandbox_mode_or_engine_set_as_a_project_slot_counts_as_named_by_the_caller()
    {
        var slots = new Dictionary<string, object?> { ["engine"] = "pi", ["sandbox_mode"] = "local" };

        await _sut.HandleAsync(Request(slots: slots), CancellationToken.None);

        var asked = _placements.Asked.Single();
        Assert.Equal(("local", "pi"), (asked.SandboxMode, asked.Engine));
    }

    [Fact]
    public async Task A_refused_placement_is_returned_before_any_task_is_written_or_pin_cut()
    {
        _placements.Refusal = new SubmitRunFailure(SubmitRunError.EngineNotChosen, "no engine");

        var result = await _sut.HandleAsync(Request(), CancellationToken.None);

        Assert.Equal(SubmitRunError.EngineNotChosen, result.Error.Kind);
        Assert.Empty(_tasks.Committed);
        Assert.Empty(_pins.Cuts);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public void The_issue_run_request_forwards_sandbox_mode_and_engine_to_the_submission()
    {
        var req = new RunIssueRequest("acme", Loop, SandboxMode: "local", Engine: "cli");
        var issue = new GitHubIssueDto(7, "t", "b", "open", [], "u", null, "", "");

        var submission = GitHubIssuesService.BuildRunRequest("org/repo", issue, req);

        Assert.Equal(("local", "cli", 7), (submission.SandboxMode, submission.Engine, submission.GithubIssueNumber));
    }

    [Fact]
    public void The_jira_run_request_forwards_the_engine_next_to_the_sandbox_mode()
    {
        var issue = new JiraIssue("SF-1", "s", "", "Open", "Story", null, []);

        var submission = JiraRunRequestBuilder.Build(_project, issue, sandboxMode: "docker", engine: "pi");

        Assert.Equal(("docker", "pi"), (submission.SandboxMode, submission.Engine));
    }

    [Fact]
    public void The_run_endpoint_body_reads_engine_from_the_wire_field_named_engine()
    {
        var body = System.Text.Json.JsonSerializer.Deserialize<SubmitRunRequest>(
            """{"project":"acme","task":"t","engine":"cli","sandbox_mode":"local"}""")!;

        Assert.Equal(("cli", "local"), (body.Engine, body.SandboxMode));
    }
}
