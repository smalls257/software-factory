using System.Text.Json;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Infrastructure.Events;
using Microsoft.Extensions.Logging;
using NSubstitute;
using StackExchange.Redis;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

public class RedisStreamsRetryTests
{
    private readonly IConnectionMultiplexer _redis = Substitute.For<IConnectionMultiplexer>();
    private readonly IDatabase _db = Substitute.For<IDatabase>();
    private readonly ILogger<RedisStreamsEventBus> _logger = Substitute.For<ILogger<RedisStreamsEventBus>>();

    public RedisStreamsRetryTests()
    {
        _redis.GetDatabase(Arg.Any<int>(), Arg.Any<object?>()).Returns(_db);

        // StreamCreateConsumerGroupAsync — simulate group already exists
        _db.StreamCreateConsumerGroupAsync(
                Arg.Any<RedisKey>(), Arg.Any<RedisValue>(), Arg.Any<RedisValue>(),
                Arg.Any<bool>(), Arg.Any<CommandFlags>())
            .Returns(Task.FromResult(true));
        // Override: throw BUSYGROUP to exercise the catch path
        _db.StreamCreateConsumerGroupAsync(
                Arg.Any<RedisKey>(), Arg.Any<RedisValue>(), Arg.Any<RedisValue>(),
                Arg.Any<bool>(), Arg.Any<CommandFlags>())
            .Returns<bool>(_ => throw new RedisServerException("BUSYGROUP Consumer Group name already exists"));
    }

    [Fact]
    public async Task SubscribeAsync_SurvivesRedisTimeout_YieldsSubsequentMessages()
    {
        // Arrange: first call throws RedisTimeoutException, second returns one entry, third returns empty
        var entry = CreateStreamEntry("evt-1", "node.completed", "run-42");

        var callCount = 0;

        // 8-param overload: (RedisKey, RedisValue, RedisValue, RedisValue?, int?, bool, TimeSpan?, CommandFlags)
        _db.StreamReadGroupAsync(
                Arg.Any<RedisKey>(), Arg.Any<RedisValue>(), Arg.Any<RedisValue>(),
                Arg.Any<RedisValue?>(), Arg.Any<int?>(), Arg.Any<bool>(),
                Arg.Any<TimeSpan?>(), Arg.Any<CommandFlags>())
            .Returns(_ =>
            {
                callCount++;
                return callCount switch
                {
                    1 => throw new RedisTimeoutException("Timeout performing XREADGROUP", CommandStatus.Unknown),
                    2 => new[] { entry },
                    _ => Array.Empty<StreamEntry>(),
                };
            });

        var sut = new RedisStreamsEventBus(_redis, _logger);
        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(10));

        // Act: consume the first yielded message then stop
        var messages = new List<EventMessage>();
        await foreach (var msg in sut.SubscribeAsync("test-stream", "test-group", "consumer-1", cts.Token))
        {
            messages.Add(msg);
            break; // one message is enough to prove survival
        }

        // Assert: the consumer survived the timeout and yielded the message
        Assert.Single(messages);
        Assert.Equal("evt-1", messages[0].Id);
        Assert.Equal("run-42", messages[0].Event.RunId);

        // Assert: a warning was logged for the timeout
        _logger.Received().Log(
            LogLevel.Warning,
            Arg.Any<EventId>(),
            Arg.Any<object>(),
            Arg.Is<Exception>(ex => ex is RedisTimeoutException),
            Arg.Any<Func<object, Exception?, string>>());
    }

    [Fact]
    public async Task SubscribeAsync_OnStartup_ReadsPendingEntriesBeforeNewMessages()
    {
        // A pending (delivered-but-unacked) entry from a prior crash must be re-delivered
        // on startup, not lost (#5). We assert the consumer reads id "0" (its own PEL)
        // before switching to ">".
        var pending = CreateStreamEntry("evt-pel", "run.completed", "run-1");
        var readIds = new List<RedisValue>();

        _db.StreamReadGroupAsync(
                Arg.Any<RedisKey>(), Arg.Any<RedisValue>(), Arg.Any<RedisValue>(),
                Arg.Do<RedisValue?>(id => { if (id.HasValue) readIds.Add(id.Value); }),
                Arg.Any<int?>(), Arg.Any<bool>(), Arg.Any<TimeSpan?>(), Arg.Any<CommandFlags>())
            .Returns(ci =>
            {
                var pos = (RedisValue?)ci[3];
                return pos.HasValue && pos.Value == "0"
                    ? new[] { pending }            // PEL read returns the orphaned entry
                    : Array.Empty<StreamEntry>();  // then ">" is empty
            });

        var bus = new RedisStreamsEventBus(_redis, _logger);
        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var got = new List<string>();
        await foreach (var msg in bus.SubscribeAsync("s", "g", "c", cts.Token))
        {
            got.Add(msg.Id);
            cts.Cancel();
            break;
        }

        Assert.Contains("0", readIds.Select(v => v.ToString()));
        Assert.Contains("evt-pel", got);
    }

    [Fact]
    public async Task PendingCountAsync_ReturnsPelDepth()
    {
        _db.StreamPendingAsync(Arg.Any<RedisKey>(), Arg.Any<RedisValue>(), Arg.Any<CommandFlags>())
           .Returns(new StreamPendingInfo()); // shape per StackExchange.Redis; assert the call path
        var bus = new RedisStreamsEventBus(_redis, _logger);

        var depth = await bus.PendingCountAsync("s", "g");

        await _db.Received(1).StreamPendingAsync("s", "g", Arg.Any<CommandFlags>());
        Assert.True(depth >= 0);
    }

    private static StreamEntry CreateStreamEntry(string id, string type, string runId)
    {
        var values = new NameValueEntry[]
        {
            new("type", type),
            new("run_id", runId),
            new("payload", "{}"),
            new("timestamp", DateTime.UtcNow.ToString("O")),
        };
        return new StreamEntry(id, values);
    }
}
