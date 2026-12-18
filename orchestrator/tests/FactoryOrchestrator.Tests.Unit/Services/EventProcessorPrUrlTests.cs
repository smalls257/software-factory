using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Infrastructure.Events.Hubs;
using FactoryOrchestrator.Scheduler;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Services;

public class EventProcessorPrUrlTests
{
    private readonly IEventBus _eventBus = Substitute.For<IEventBus>();
    private readonly IRunRepository _runs = Substitute.For<IRunRepository>();
    private readonly ITaskRepository _tasks = Substitute.For<ITaskRepository>();
    private readonly ITaskQueue _queue = Substitute.For<ITaskQueue>();
    private readonly IHubContext<ProjectHub> _hubContext = Substitute.For<IHubContext<ProjectHub>>();

    private EventProcessorService BuildSut()
    {
        var hubClients = Substitute.For<IHubClients>();
        hubClients.Group(Arg.Any<string>()).Returns(Substitute.For<IClientProxy>());
        _hubContext.Clients.Returns(hubClients);
        return new(_eventBus, _runs, _tasks, _queue, Substitute.For<IActivityLogger>(),
            _hubContext, NullLogger<EventProcessorService>.Instance);
    }

    public EventProcessorPrUrlTests()
    {
        _eventBus.PublishAsync(Arg.Any<string>(), Arg.Any<FactoryEvent>(), Arg.Any<CancellationToken>())
                 .Returns(Task.FromResult("id-1"));
    }

    [Fact]
    public async Task ProcessEvent_RunCompleted_ExtractsPrUrlFromCamelCasePayload()
    {
        // Temporal serializes with camelCase (prUrl), not snake_case (pr_url).
        // The processor must extract the PR URL correctly from both forms.
        var taskId = Guid.NewGuid();
        var runId = Guid.NewGuid();
        var projectId = Guid.NewGuid();

        var run = new Run { Id = runId, TaskId = taskId, Status = RunStatus.Running };
        var task = new FactoryTask
        {
            Id = taskId,
            Title = "My task",
            Status = FactoryTaskStatus.Running,
            ProjectId = projectId,
            Repo = "test/repo",
        };

        _runs.GetByIdAsync(runId, Arg.Any<CancellationToken>()).Returns(Maybe<Run>.From(run));
        _tasks.GetByIdAsync(taskId, Arg.Any<CancellationToken>()).Returns(Maybe<FactoryTask>.From(task));

        var activityLogger = Substitute.For<IActivityLogger>();
        var hubClients = Substitute.For<IHubClients>();
        var clientProxy = Substitute.For<IClientProxy>();
        hubClients.Group(Arg.Any<string>()).Returns(clientProxy);
        _hubContext.Clients.Returns(hubClients);
        var sut = new EventProcessorService(_eventBus, _runs, _tasks, _queue, activityLogger,
            _hubContext, NullLogger<EventProcessorService>.Instance);

        var evt = new FactoryEvent(
            EventTypes.RunCompleted,
            runId.ToString(),
            JsonDocument.Parse("""{"prUrl":"https://github.com/org/repo/pull/7"}"""),
            DateTime.UtcNow);

        await sut.ProcessEventAsync(evt, default);

        await _runs.Received(1).SetPrUrlAsync(runId, "https://github.com/org/repo/pull/7", Arg.Any<CancellationToken>());
    }
}
