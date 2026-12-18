using System.Text.Json;
using FactoryOrchestrator.Infrastructure.Events.Hubs;
using FactoryOrchestrator.Scheduler;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit.Services;

/// <summary>
/// An event type this consumer does not recognize must be acked and dropped.
///
/// Making it throw instead — the intuitive "fail loud on unknown types" change —
/// would send it around the retry budget three times and then to the dead-letter
/// stream, so every additive event type published by newer code becomes noise or
/// backpressure on a shared consumer group. Ack-and-drop is the contract; this
/// test exists so that changing it is a deliberate act, not an afternoon's tidy-up.
/// </summary>
public class EventProcessorUnknownTypeTests
{
    private static EventProcessorService CreateService(IEventBus bus, ILogger<EventProcessorService>? logger = null) =>
        new(bus,
            Substitute.For<IRunRepository>(),
            Substitute.For<ITaskRepository>(),
            Substitute.For<ITaskQueue>(),
            Substitute.For<IActivityLogger>(),
            Substitute.For<IHubContext<ProjectHub>>(),
            logger ?? NullLogger<EventProcessorService>.Instance);

    [Fact]
    public async Task UnknownEventType_IsAckedOnFirstAttempt_AndNotDeadLettered()
    {
        var bus = Substitute.For<IEventBus>();
        var service = CreateService(bus);
        var evt = new FactoryEvent(
            "factory.agent.definition.published",
            Guid.NewGuid().ToString(),
            JsonDocument.Parse("{}"),
            DateTime.UtcNow);
        var msg = new EventMessage("stream-id-1", evt);

        await service.HandleWithRetryBudgetAsync(msg, CancellationToken.None);

        await bus.Received(1).AckAsync(Streams.RunEvents, "orchestrator", "stream-id-1", Arg.Any<CancellationToken>());
        await bus.DidNotReceive().DeadLetterAsync(
            Arg.Any<string>(), Arg.Any<FactoryEvent>(), Arg.Any<string>(), Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task UnknownEventType_IsLoggedAtInformation()
    {
        // Debug-level is invisible in every deployed configuration, which makes a
        // dropped event indistinguishable from a processed one. A new event type
        // that silently goes nowhere is the failure this assertion catches.
        var logger = Substitute.For<ILogger<EventProcessorService>>();
        var service = CreateService(Substitute.For<IEventBus>(), logger);

        await service.ProcessEventAsync(new FactoryEvent(
            "factory.agent.definition.published",
            Guid.NewGuid().ToString(),
            JsonDocument.Parse("{}"),
            DateTime.UtcNow), CancellationToken.None);

        // Received (not ReceivedWithAnyArgs) so the LogLevel literal is an actual
        // constraint, not a discarded placeholder — matches RedisStreamsRetryTests'
        // established shape for pinning ILogger.Log's generic-TState call site.
        logger.Received(1).Log(
            LogLevel.Information,
            Arg.Any<EventId>(),
            Arg.Any<object>(),
            Arg.Any<Exception>(),
            Arg.Any<Func<object, Exception?, string>>());
    }

    [Fact]
    public async Task MalformedRunId_IsLoggedRatherThanSilentlyDropped()
    {
        var logger = Substitute.For<ILogger<EventProcessorService>>();
        var service = CreateService(Substitute.For<IEventBus>(), logger);

        await service.ProcessEventAsync(new FactoryEvent(
            EventTypes.RunCompleted,
            "not-a-guid",
            JsonDocument.Parse("{}"),
            DateTime.UtcNow), CancellationToken.None);

        logger.Received(1).Log(
            LogLevel.Warning,
            Arg.Any<EventId>(),
            Arg.Any<object>(),
            Arg.Any<Exception>(),
            Arg.Any<Func<object, Exception?, string>>());
    }
}
