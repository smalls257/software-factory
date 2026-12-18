using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class RetryFromEscalationHandlerTests
{
    private readonly InMemoryTaskStore _store = new();
    private readonly IRunRepository _runs = Substitute.For<IRunRepository>();
    private readonly IMediator _mediator = Substitute.For<IMediator>();

    private RetryFromEscalationHandler Sut() => new(_store, _runs, _mediator);

    [Fact]
    public async Task RewindsTheNewestRunToItsLastCommitStep_OntoTheCoderNode()
    {
        var task = _store.Seed(FactoryTaskStatus.Failed);
        var run = new Run { Id = Guid.NewGuid(), TaskId = task.Id };
        var committed = new RunStep { Id = Guid.NewGuid(), CommitSha = "abc123" };
        var uncommitted = new RunStep { Id = Guid.NewGuid() };
        _runs.ListAsync(task.Id, Arg.Any<CancellationToken>()).Returns(new List<Run> { run });
        _runs.ListStepsAsync(run.Id, Arg.Any<CancellationToken>()).Returns(new List<RunStep> { committed, uncommitted });
        var newRunId = Guid.NewGuid();
        _mediator.Send(new RewindRunCommand(run.Id, committed.Id, "coder"), Arg.Any<CancellationToken>())
            .Returns(new RewindResult(newRunId, SourceSupersession.NotRunning));

        var result = await Sut().Handle(new RetryFromEscalationCommand(task.Id), default);

        Assert.Equal(newRunId, result.Value.NewRunId);
    }

    [Fact]
    public async Task RefusesATriggerFiringsTask_BecauseItsRerunIsAReFire()
    {
        var task = _store.Seed(FactoryTaskStatus.Failed, triggerFiringId: Guid.NewGuid());

        var result = await Sut().Handle(new RetryFromEscalationCommand(task.Id), default);

        Assert.Equal(RetryFromEscalationFailureKind.OwnedByTriggerFiring, result.Error.Kind);
        Assert.Contains("re-fire", result.Error.Detail);
    }

    [Fact]
    public async Task RefusesATaskWithNoRunsToResumeFrom()
    {
        var task = _store.Seed(FactoryTaskStatus.Failed);
        _runs.ListAsync(task.Id, Arg.Any<CancellationToken>()).Returns(new List<Run>());

        var result = await Sut().Handle(new RetryFromEscalationCommand(task.Id), default);

        Assert.Equal(RetryFromEscalationFailureKind.NoRuns, result.Error.Kind);
    }

    [Fact]
    public async Task RefusesARunWithNoCommitToResumeFrom()
    {
        var task = _store.Seed(FactoryTaskStatus.Failed);
        var run = new Run { Id = Guid.NewGuid(), TaskId = task.Id };
        _runs.ListAsync(task.Id, Arg.Any<CancellationToken>()).Returns(new List<Run> { run });
        _runs.ListStepsAsync(run.Id, Arg.Any<CancellationToken>()).Returns(new List<RunStep> { new() { Id = Guid.NewGuid() } });

        var result = await Sut().Handle(new RetryFromEscalationCommand(task.Id), default);

        Assert.Equal(RetryFromEscalationFailureKind.NoCommitToResumeFrom, result.Error.Kind);
    }

    [Fact]
    public async Task ReportsAMissingTask()
    {
        var result = await Sut().Handle(new RetryFromEscalationCommand(Guid.NewGuid()), default);

        Assert.Equal(RetryFromEscalationFailureKind.TaskNotFound, result.Error.Kind);
    }
}
