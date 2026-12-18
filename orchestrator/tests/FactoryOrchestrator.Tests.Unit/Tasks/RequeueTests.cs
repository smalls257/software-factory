using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class RequeueTests
{
    private readonly IMediator _mediator = Substitute.For<IMediator>();
    private readonly TasksController _sut;

    public RequeueTests() =>
        _sut = new TasksController(_mediator, Substitute.For<ITaskDependencyGraph>(), Substitute.For<ITaskProjectAssignment>());

    [Fact]
    public async Task ReturnsNoContent_WhenTaskIsRequeued()
    {
        var id = Guid.NewGuid();
        _mediator.Send(Arg.Is<RequeueTaskCommand>(c => c.Id == id), Arg.Any<CancellationToken>())
                 .Returns(TaskRequeueOutcome.Requeued);

        var result = await _sut.Requeue(id, null, default);

        Assert.IsType<NoContentResult>(result);
    }

    // The old behavior returned 204 for a Completed task even though nothing happened.
    [Fact]
    public async Task ReturnsConflict_WhenTaskIsNotRerunnable()
    {
        var id = Guid.NewGuid();
        _mediator.Send(Arg.Is<RequeueTaskCommand>(c => c.Id == id), Arg.Any<CancellationToken>())
                 .Returns(TaskRequeueOutcome.NotRerunnable);

        var result = await _sut.Requeue(id, null, default);

        var conflict = Assert.IsType<ConflictObjectResult>(result);
        Assert.Contains(id.ToString(), conflict.Value?.ToString());
    }

    // P3: a Trigger firing's task is re-run by re-firing its Trigger; the 409 says so.
    [Fact]
    public async Task ReturnsConflictNamingTheTrigger_WhenTaskIsAFiringsRun()
    {
        var id = Guid.NewGuid();
        _mediator.Send(Arg.Is<RequeueTaskCommand>(c => c.Id == id), Arg.Any<CancellationToken>())
                 .Returns(TaskRequeueOutcome.OwnedByTriggerFiring);

        var result = await _sut.Requeue(id, null, default);

        Assert.Contains("re-fire the Trigger", Assert.IsType<ConflictObjectResult>(result).Value?.ToString());
    }

    [Fact]
    public async Task PassesOnWhereTheRerunStarts()
    {
        var id = Guid.NewGuid();
        _mediator.Send(new RequeueTaskCommand(id, RerunStart.SavedWork), Arg.Any<CancellationToken>())
                 .Returns(TaskRequeueOutcome.Requeued);

        var result = await _sut.Requeue(id, new RequeueTaskRequest(RerunStart.SavedWork), default);

        Assert.IsType<NoContentResult>(result);
    }
}
