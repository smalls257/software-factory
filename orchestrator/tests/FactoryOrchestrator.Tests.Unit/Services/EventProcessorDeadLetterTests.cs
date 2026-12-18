using FactoryOrchestrator.Infrastructure.Events.Hubs;
using FactoryOrchestrator.Scheduler;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;
using NSubstitute.ExceptionExtensions;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit.Services;

public class EventProcessorDeadLetterTests
{
    // A terminal event that fails processing repeatedly must be dead-lettered AND acked,
    // never left silently in the PEL (which used to burn a cap slot forever) (#5).
    [Fact]
    public async Task RepeatedlyFailingEvent_IsDeadLetteredAndAcked()
    {
        var bus = Substitute.For<IEventBus>();
        var runs = Substitute.For<IRunRepository>();
        // Force ProcessEventAsync to throw on every attempt (valid Guid so the switch
        // reaches HandleRunCompletedAsync before failing).
        runs.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
            .ThrowsAsync(new InvalidOperationException("db down"));

        var deadLetterCount = 0;
        var acked = false;
        bus.DeadLetterAsync(Arg.Any<string>(), Arg.Any<FactoryEvent>(), Arg.Any<string>(), Arg.Any<CancellationToken>())
           .Returns(_ => { deadLetterCount++; return Task.CompletedTask; });
        bus.AckAsync(Arg.Any<string>(), Arg.Any<string>(), Arg.Any<string>(), Arg.Any<CancellationToken>())
           .Returns(_ => { acked = true; return Task.CompletedTask; });

        var sut = new EventProcessorService(
            bus, runs,
            Substitute.For<ITaskRepository>(),
            Substitute.For<ITaskQueue>(),
            Substitute.For<IActivityLogger>(),
            Substitute.For<IHubContext<ProjectHub>>(),
            NullLogger<EventProcessorService>.Instance);

        var evt = new FactoryEvent(EventTypes.RunCompleted, Guid.NewGuid().ToString(),
            System.Text.Json.JsonDocument.Parse("{}"), DateTime.UtcNow);

        await sut.HandleWithRetryBudgetAsync(new EventMessage("evt-poison", evt), default);

        Assert.Equal(1, deadLetterCount);
        Assert.True(acked, "poison event must be acked after dead-lettering so the PEL drains");
    }
}
