using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Tests.Unit.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

internal static class SubmitRunHandlerFactory
{
    public static SubmitRunHandler Create(
        IProjectRepository projects, ISubmittedRunTasks tasks, IPinResolver pins, IRunControl runControl, IRunRepository runs,
        ILoopRegistryClient? registry = null, IRunPlacementResolver? placements = null) =>
        new(projects, new SubmissionResolver(pins),
            new LoopBindingResolver(registry ?? new StubLoopRegistry(), NullLogger<LoopBindingResolver>.Instance),
            placements ?? new FixedPlacementResolver(), tasks, runControl, runs, NullLogger<SubmitRunHandler>.Instance);
}

public class SubmitRunHandlerTests
{
    private const string Loop = "build@1.0.0";
    private readonly InMemoryRuns _runs = new();
    private readonly InMemorySubmittedTasks _tasks = new();
    private readonly KnownLoopsPinResolver _pins = new();
    private readonly InMemoryRunControl _control;
    private readonly SubmitRunHandler _sut;

    public SubmitRunHandlerTests()
    {
        _control = new InMemoryRunControl(_runs);
        var project = new Project { Id = Guid.NewGuid(), Name = "acme" };
        _sut = SubmitRunHandlerFactory.Create(RepositoryStubs.ProjectsByName(project), _tasks, _pins, _control, _runs);
    }

    private static SubmitRunRequest Request(string loop = Loop, string project = "acme") =>
        new(project, null, "ship it", "org/repo", loop);

    [Fact]
    public async Task Submission_queues_a_run_on_the_pin_under_the_tasks_submission_claim()
    {
        var pin = _pins.Teach(Loop);

        var result = await _sut.HandleAsync(Request(), CancellationToken.None);

        var run = _runs.Runs[result.Value.RunId];
        var committed = Assert.Single(_tasks.Committed);
        Assert.Equal(RunStatus.Queued, run.Status);
        Assert.Equal(pin.PinId, run.PinId);
        Assert.Equal(pin.ContentHash, run.PinContentHash);
        Assert.Equal(committed.Task.Id, run.TaskId);
        Assert.Equal(committed.Submission, run.ClaimId);
        Assert.Equal($"/runs/{run.Id}", result.Value.DashboardUrl);
    }

    [Fact]
    public async Task Unknown_project_is_rejected_before_any_task_is_written()
    {
        _pins.Teach(Loop);

        var result = await _sut.HandleAsync(Request(project: "nope"), CancellationToken.None);

        Assert.Equal(SubmitRunError.ProjectNotFound, result.Error.Kind);
        Assert.Empty(_tasks.Committed);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task Unresolved_loop_is_rejected_before_any_task_is_written()
    {
        var result = await _sut.HandleAsync(Request(loop: "ghost@1.0.0"), CancellationToken.None);

        Assert.Equal(SubmitRunError.PinUnresolved, result.Error.Kind);
        Assert.Empty(_tasks.Committed);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task A_task_the_commit_refuses_starts_no_run()
    {
        _pins.Teach(Loop);
        _tasks.CommitFailure = SubmitRunError.TaskAlreadyRunning;

        var result = await _sut.HandleAsync(Request(), CancellationToken.None);

        Assert.Equal(SubmitRunError.TaskAlreadyRunning, result.Error.Kind);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task A_repeat_of_an_identified_submission_reports_the_run_it_already_started()
    {
        _pins.Teach(Loop);
        var identity = new SubmissionIdentity(Guid.NewGuid(), Guid.NewGuid());

        var first = await _sut.HandleAsync(Request(), identity, CancellationToken.None);
        var repeat = await _sut.HandleAsync(Request(), identity, CancellationToken.None);

        Assert.Equal(identity.RunId, first.Value.RunId);
        // A repeat reports the run the first attempt started; it does not re-derive placement.
        Assert.Equal(first.Value with { Placement = null }, repeat.Value);
        Assert.NotNull(first.Value.Placement);
        Assert.Null(repeat.Value.Placement);
        Assert.Single(_runs.Runs);
        Assert.Single(_tasks.Committed);
    }

    [Fact]
    public async Task A_start_that_fails_releases_the_task_and_surfaces_the_failure()
    {
        _pins.Teach(Loop);
        _control.StartFailure = new InvalidOperationException("db down");

        await Assert.ThrowsAsync<InvalidOperationException>(() => _sut.HandleAsync(Request(), CancellationToken.None));

        var (released, cause) = Assert.Single(_tasks.Released);
        Assert.Equal(_tasks.Committed.Single(), released);
        Assert.Contains("db down", cause);
    }

    [Fact]
    public async Task A_start_that_failed_after_committing_leaves_the_task_with_its_live_run()
    {
        _pins.Teach(Loop);
        _control.StartFailure = new TimeoutException("connection lost after commit");
        _control.StartFailureAfterCommit = true;

        await Assert.ThrowsAsync<TimeoutException>(() => _sut.HandleAsync(Request(), CancellationToken.None));

        Assert.Single(_runs.Runs);
        Assert.Empty(_tasks.Released);
    }

    [Fact]
    public void The_request_binds_the_snake_case_wire_names_of_the_loop_only_contract()
    {
        const string json = """{"project":"acme","task":"t","repo":"o/r","loop":"build@1.0.0","namespace":"team","params":{"n":1}}""";

        var req = System.Text.Json.JsonSerializer.Deserialize<SubmitRunRequest>(json)!;

        Assert.Equal(("acme", "build@1.0.0", "team"), (req.Project, req.Loop, req.Namespace));
        Assert.Single(req.Params!);
    }
}
