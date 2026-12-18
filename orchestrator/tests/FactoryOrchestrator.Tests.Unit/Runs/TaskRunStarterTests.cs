using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class TaskRunStarterTests
{
    private readonly InMemoryRuns _runs = new();
    private readonly KnownLoopsPinResolver _pins = new();
    private readonly FixedPlacementResolver _placements = new();
    private readonly Project _project = new() { Id = Guid.NewGuid(), Name = "acme", DefaultEngine = "cli" };
    private readonly TaskRunStarter _sut;

    public TaskRunStarterTests() => _sut = new TaskRunStarter(_pins, new InMemoryRunControl(_runs), _placements, RepositoryStubs.ProjectsById(_project), NullLogger<TaskRunStarter>.Instance);

    private static FactoryTask Claimed(string? loopRef, string? paramsJson = null) => new()
    {
        Id = Guid.NewGuid(), ClaimId = Guid.NewGuid(), Status = FactoryTaskStatus.Running,
        LoopRef = loopRef, LoopParamsJson = paramsJson,
    };

    [Fact]
    public async Task A_task_without_a_loop_ref_fails_with_NoLoopRef_and_writes_no_run()
    {
        var result = await _sut.StartAsync(Claimed(loopRef: null));

        Assert.Equal(RunStartError.NoLoopRef, result.Error.Error);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task A_loop_that_does_not_resolve_fails_with_PinUnresolved_and_writes_no_run()
    {
        var result = await _sut.StartAsync(Claimed("ghost@1.0.0"));

        Assert.Equal(RunStartError.PinUnresolved, result.Error.Error);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task A_pin_refusal_carries_its_detail_into_the_failure()
    {
        _pins.Throw(new PinUnresolvedException("agent coder@2 declares no model"));

        var result = await _sut.StartAsync(Claimed("build@1.0.0"));

        Assert.Equal(RunStartError.PinUnresolved, result.Error.Error);
        Assert.Contains("agent coder@2 declares no model", result.Error.Detail);
    }

    [Fact]
    public async Task A_pin_store_outage_fails_with_PinStoreUnavailable_and_writes_no_run()
    {
        _pins.Throw(new PinStoreUnavailableException("503 from /pins"));

        var result = await _sut.StartAsync(Claimed("build@1.0.0"));

        Assert.Equal(RunStartError.PinStoreUnavailable, result.Error.Error);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task Params_that_are_not_a_json_object_fail_before_a_pin_is_cut()
    {
        _pins.Teach("build@1.0.0");

        var result = await _sut.StartAsync(Claimed("build@1.0.0", "[1,2"));

        Assert.True(result.IsFailure);
        Assert.Empty(_pins.Cuts);
    }

    [Fact]
    public async Task A_claimed_task_becomes_a_queued_run_under_its_claim_on_the_cut_pin()
    {
        var pin = _pins.Teach("build@1.0.0");
        var task = Claimed("build@1.0.0", """{"depth":3}""");

        var result = await _sut.StartAsync(task);

        var run = _runs.Runs[result.Value];
        Assert.Equal((task.Id, task.ClaimId, RunStatus.Queued), (run.TaskId, run.ClaimId, run.Status));
        Assert.Equal((pin.PinId, pin.ContentHash), (run.PinId, run.PinContentHash));
        Assert.Equal(("build@1.0.0", "local"), (_pins.Cuts.Single().Loop, _pins.Cuts.Single().Namespace));
        Assert.True(_pins.Cuts.Single().Params.ContainsKey("depth"));
    }

    [Fact]
    public async Task A_task_stored_before_engine_choice_is_placed_and_its_pin_carries_the_engine()
    {
        _pins.Teach("build@1.0.0");
        _placements.Placement = new RunPlacement("local", "cli", PlacementSource.Project);
        var task = Claimed("build@1.0.0", """{"depth":3}""");
        task.ProjectId = _project.Id;

        await _sut.StartAsync(task);

        var cut = _pins.Cuts.Single().Params;
        Assert.Equal(("local", "cli", 3L), (cut["sandbox_mode"], cut["engine"], Convert.ToInt64(cut["depth"].ToString())));
        var asked = _placements.Asked.Single();
        Assert.Equal(("cli", "acme", null), (asked.ProjectDefaultEngine, asked.ProjectName, asked.Engine));
    }

    [Fact]
    public async Task A_task_that_already_names_its_engine_asks_for_that_engine_not_the_defaults()
    {
        _pins.Teach("build@1.0.0");

        await _sut.StartAsync(Claimed("build@1.0.0", """{"engine":"pi","sandbox_mode":"docker"}"""));

        var asked = _placements.Asked.Single();
        Assert.Equal(("pi", "docker"), (asked.Engine, asked.SandboxMode));
    }

    [Fact]
    public async Task A_placement_refusal_fails_permanently_with_its_cause_and_cuts_no_pin()
    {
        _pins.Teach("build@1.0.0");
        _placements.Refusal = new SubmitRunFailure(SubmitRunError.EngineNotChosen, "no engine named");

        var result = await _sut.StartAsync(Claimed("build@1.0.0"));

        Assert.Equal(RunStartError.PlacementRefused, result.Error.Error);
        Assert.Contains("no engine named", result.Error.Detail);
        Assert.Empty(_pins.Cuts);
        Assert.Empty(_runs.Runs);
    }
}
