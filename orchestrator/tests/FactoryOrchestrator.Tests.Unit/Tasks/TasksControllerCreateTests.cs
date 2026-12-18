using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class TasksControllerCreateTests
{
    private readonly IMediator _mediator = Substitute.For<IMediator>();
    private readonly TasksController _sut;

    public TasksControllerCreateTests() =>
        _sut = new TasksController(_mediator, Substitute.For<ITaskDependencyGraph>(), Substitute.For<ITaskProjectAssignment>());

    [Fact]
    public async Task Create_PassesLoopRefAndLoopParamsObjectJson_ToTheHandler()
    {
        CreateTaskCommand? captured = null;
        _mediator.Send(Arg.Do<CreateTaskCommand>(c => captured = c), Arg.Any<CancellationToken>())
            .Returns(Result.Success<FactoryTask, CreateTaskFailure>(new FactoryTask { Id = Guid.NewGuid(), LoopRef = "sf-acceptance@4" }));
        using var body = JsonDocument.Parse("""{"branch":"main","retries":2}""");

        var response = await _sut.Create(new CreateTaskRequest("Fix", "acme/api", "sf-acceptance@4", body.RootElement), default);

        Assert.IsType<CreatedAtActionResult>(response);
        Assert.Equal("sf-acceptance@4", captured!.LoopRef);
        Assert.Equal("""{"branch":"main","retries":2}""", captured.LoopParamsJson);
    }

    [Fact]
    public async Task Create_ReturnsBadRequest_WhenTheHandlerRefusesABadLoopRef()
    {
        _mediator.Send(Arg.Any<CreateTaskCommand>(), Arg.Any<CancellationToken>())
            .Returns(Result.Failure<FactoryTask, CreateTaskFailure>(
                new CreateTaskFailure(CreateTaskFailureKind.InvalidLoopRef, "bad ref")));

        var response = await _sut.Create(new CreateTaskRequest("Fix", "acme/api", "sf-acceptance"), default);

        var bad = Assert.IsType<BadRequestObjectResult>(response);
        Assert.Equal("bad ref", bad.Value);
    }

    [Fact]
    public async Task Create_Returns429_WhenTheQueueIsFull()
    {
        _mediator.Send(Arg.Any<CreateTaskCommand>(), Arg.Any<CancellationToken>())
            .Returns(Result.Failure<FactoryTask, CreateTaskFailure>(
                new CreateTaskFailure(CreateTaskFailureKind.QueueFull, "full")));

        var response = await _sut.Create(new CreateTaskRequest("Fix", "acme/api", "sf-acceptance@4"), default);

        Assert.Equal(429, Assert.IsType<ObjectResult>(response).StatusCode);
    }
}
