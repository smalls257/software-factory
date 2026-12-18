using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// GitHub signs only the body and sends no signed timestamp, so there is no freshness window to check;
/// the retention is the window. Ninety days outlives any redelivery GitHub offers, and the prune on
/// each write keeps the table small without a background job. A claim is a lease until its handler
/// reports back: the lease outlasts the slowest handler, so a live handler is never raced, yet a process
/// that died mid-handler does not make GitHub's redelivery look like a replay.
/// </summary>
public sealed class WebhookReplayLedger(NpgsqlDataSource dataSource, TimeSpan? retention = null, TimeSpan? lease = null) : IWebhookReplayLedger
{
    public static readonly TimeSpan DefaultRetention = TimeSpan.FromDays(90);
    public static readonly TimeSpan DefaultLease = TimeSpan.FromMinutes(15);
    private readonly TimeSpan _retention = retention ?? DefaultRetention;
    private readonly TimeSpan _lease = lease ?? DefaultLease;

    public async Task<bool> TryClaimAsync(string replayKey, CancellationToken ct)
    {
        await using var conn = dataSource.CreateConnection();
        await PruneAgedKeysAsync(conn, replayKey, ct);
        // Claimable again: aged out, or claimed but never handled within the lease. A live key returns no row, which is the replay signal.
        var claimed = await conn.ExecuteScalarAsync<int?>(new CommandDefinition(
            """
            INSERT INTO webhook_replay_keys (replay_key) VALUES (@replayKey)
            ON CONFLICT (replay_key) DO UPDATE SET first_seen_at = now(), handled_at = NULL
                WHERE webhook_replay_keys.first_seen_at < now() - @retention
                   OR (webhook_replay_keys.handled_at IS NULL AND webhook_replay_keys.first_seen_at < now() - @lease)
            RETURNING 1
            """,
            new { replayKey, retention = _retention, lease = _lease }, cancellationToken: ct));
        return claimed is not null;
    }

    private Task PruneAgedKeysAsync(NpgsqlConnection conn, string replayKey, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            "DELETE FROM webhook_replay_keys WHERE first_seen_at < now() - @retention AND replay_key <> @replayKey",
            new { replayKey, retention = _retention }, cancellationToken: ct));

    public async Task MarkHandledAsync(string replayKey, CancellationToken ct)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE webhook_replay_keys SET handled_at = now() WHERE replay_key = @replayKey", new { replayKey }, cancellationToken: ct));
    }

    public async Task ReleaseAsync(string replayKey, CancellationToken ct)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(new CommandDefinition(
            "DELETE FROM webhook_replay_keys WHERE replay_key = @replayKey", new { replayKey }, cancellationToken: ct));
    }
}
