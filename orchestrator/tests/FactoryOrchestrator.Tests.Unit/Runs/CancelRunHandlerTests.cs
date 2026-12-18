using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class CancelRunHandlerTests
{
    private readonly InMemoryRuns _runs = new();
    private readonly InMemoryRunControl _control;
    private readonly RecordingFiringStarts _starts = new();
    private readonly CancelRunHandler _sut;

    public CancelRunHandlerTests()
    {
        _control = new InMemoryRunControl(_runs);
        _sut = new CancelRunHandler(_control, _runs, _starts, NullLogger<CancelRunHandler>.Instance);
    }

    [Fact]
    public async Task Cancelling_an_open_run_ends_it_and_closes_the_steps_it_left_open()
    {
        var run = _runs.AddRun(RunStatus.Running);
        var step = await _runs.AddStepAsync(new RunStep { RunId = run.Id, NodeName = "coder", Status = "running" });

        var result = await _sut.Handle(new CancelRunCommand(run.Id), default);

        Assert.True(result.IsSuccess);
        Assert.Equal(RunStatus.Cancelled, run.Status);
        Assert.Equal("cancelled", step.Status);
        Assert.NotNull(step.CompletedAt);
    }

    [Fact]
    public async Task Firings_the_cancel_admitted_are_handed_to_the_starter()
    {
        var run = _runs.AddRun(RunStatus.Running);
        var firing = new FiringStart(Guid.NewGuid(), Guid.NewGuid());
        _control.PendingStartsOnCancel = [firing];

        await _sut.Handle(new CancelRunCommand(run.Id), default);

        Assert.Equal([firing], _starts.Started);
    }

    [Fact]
    public async Task A_starter_that_fails_does_not_undo_the_cancel()
    {
        var run = _runs.AddRun(RunStatus.Running);
        _control.PendingStartsOnCancel = [new FiringStart(Guid.NewGuid(), Guid.NewGuid())];
        _starts.Failure = new InvalidOperationException("pin service down");

        var result = await _sut.Handle(new CancelRunCommand(run.Id), default);

        Assert.True(result.IsSuccess);
        Assert.Equal(RunStatus.Cancelled, run.Status);
    }

    [Theory]
    [InlineData(RunStatus.Completed)]
    [InlineData(RunStatus.Failed)]
    [InlineData(RunStatus.Cancelled)]
    public async Task An_ended_run_is_a_typed_AlreadyEnded_failure_and_keeps_its_recorded_end(RunStatus ended)
    {
        var run = _runs.AddRun(ended);

        var result = await _sut.Handle(new CancelRunCommand(run.Id), default);

        Assert.Equal(RunControlFailureKind.AlreadyEnded, result.Error.Kind);
        Assert.Equal(ended, run.Status);
    }

    [Fact]
    public async Task An_unknown_run_is_a_typed_RunNotFound_failure()
    {
        var result = await _sut.Handle(new CancelRunCommand(Guid.NewGuid()), default);

        Assert.Equal(RunControlFailureKind.RunNotFound, result.Error.Kind);
    }
}
