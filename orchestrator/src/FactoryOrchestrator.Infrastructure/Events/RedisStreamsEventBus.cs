using System.Runtime.CompilerServices;
using System.Text.Json;
using FactoryOrchestrator.Core.Events;
using Microsoft.Extensions.Logging;
using StackExchange.Redis;

namespace FactoryOrchestrator.Infrastructure.Events;

/// <summary>
/// Redis Streams event bus. Used when Redis is configured.
/// Swap in via DI by setting EventBus:UseRedis = true.
/// </summary>
public class RedisStreamsEventBus(IConnectionMultiplexer redis, ILogger<RedisStreamsEventBus> logger) : IEventBus
{
    public async Task<string> PublishAsync(string stream, FactoryEvent evt, CancellationToken ct = default)
    {
        var db = redis.GetDatabase();
        var id = await db.StreamAddAsync(stream,
        [
            new NameValueEntry("type",      evt.Type),
            new NameValueEntry("run_id",    evt.RunId),
            new NameValueEntry("payload",   evt.Payload.RootElement.GetRawText()),
            new NameValueEntry("timestamp", evt.Timestamp.ToString("O")),
        ]);
        return id.ToString();
    }

    public async IAsyncEnumerable<EventMessage> SubscribeAsync(
        string stream,
        string group,
        string consumer,
        [EnumeratorCancellation] CancellationToken ct)
    {
        var db = redis.GetDatabase();

        // Ensure the consumer group exists
        try
        {
            await db.StreamCreateConsumerGroupAsync(stream, group, StreamPosition.NewMessages);
        }
        catch (RedisServerException ex) when (ex.Message.Contains("BUSYGROUP"))
        {
            // Group already exists — fine
        }

        // On startup re-read our own pending entries (id "0") so a restart between
        // delivery and ack recovers the event instead of losing it forever (#5).
        var readId = "0";
        var backoff = TimeSpan.FromSeconds(2);
        var maxBackoff = TimeSpan.FromSeconds(30);

        while (!ct.IsCancellationRequested)
        {
            StreamEntry[] entries;
            try
            {
                entries = await db.StreamReadGroupAsync(stream, group, consumer, readId, count: 10);
                backoff = TimeSpan.FromSeconds(2);
            }
            catch (Exception ex) when (ex is RedisTimeoutException or RedisConnectionException)
            {
                logger.LogWarning(ex, "Redis read failed on stream {Stream}, retrying in {Backoff}s", stream, backoff.TotalSeconds);
                await Task.Delay(backoff, ct);
                backoff = TimeSpan.FromSeconds(Math.Min(backoff.TotalSeconds * 2, maxBackoff.TotalSeconds));
                continue;
            }

            // PEL drained → switch to live tail. An empty PEL read means no orphans remain.
            if (readId == "0" && entries.Length == 0)
            {
                readId = ">";
                continue;
            }

            foreach (var entry in entries)
                yield return new EventMessage(entry.Id.ToString(), ParseEvent(entry.Values));

            if (readId == ">" && entries.Length == 0)
                await Task.Delay(1000, ct);
        }
    }

    public async Task AckAsync(string stream, string group, string eventId, CancellationToken ct = default)
    {
        var db = redis.GetDatabase();
        await db.StreamAcknowledgeAsync(stream, group, eventId);
    }

    public async Task DeadLetterAsync(string stream, FactoryEvent evt, string reason, CancellationToken ct = default)
    {
        // Quarantine the poison event on a visible poison stream so it is never silently
        // dropped and an operator can inspect it (#5).
        var db = redis.GetDatabase();
        await db.StreamAddAsync($"{stream}:dead",
        [
            new NameValueEntry("type", evt.Type),
            new NameValueEntry("run_id", evt.RunId),
            new NameValueEntry("payload", evt.Payload.RootElement.GetRawText()),
            new NameValueEntry("reason", reason),
            new NameValueEntry("dead_lettered_at", DateTime.UtcNow.ToString("O")),
        ]);
        logger.LogError("Dead-lettered event run={RunId} type={Type} reason={Reason}",
            evt.RunId, evt.Type, reason);
    }

    public async Task<long> PendingCountAsync(string stream, string group, CancellationToken ct = default)
    {
        // A growing PEL means events are being retried/dead-lettered — expose it so the
        // condition is visible without redis-cli (#5).
        var info = await redis.GetDatabase().StreamPendingAsync(stream, group);
        return info.PendingMessageCount;
    }

    private FactoryEvent ParseEvent(NameValueEntry[] values)
    {
        var dict = values.ToDictionary(e => e.Name.ToString(), e => e.Value.ToString());

        if (!DateTime.TryParse(dict.GetValueOrDefault("timestamp"), out var ts))
        {
            logger.LogError("Malformed event timestamp. Raw values: {Values}",
                string.Join(", ", dict.Select(kv => $"{kv.Key}={kv.Value}")));
            ts = DateTime.UtcNow;
        }

        return new FactoryEvent(
            dict["type"],
            dict["run_id"],
            JsonDocument.Parse(dict.GetValueOrDefault("payload", "{}")),
            ts);
    }
}
