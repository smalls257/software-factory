using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class TriggerFiringRepository(NpgsqlDataSource dataSource) : ITriggerFiringRepository
{
    private const string Columns = "id, trigger_id, received_at, source, dedupe_key, event_payload::text AS event_payload, outcome, outcome_detail, superseded_by, run_id, decided_at";

    public async Task<FiringInsert> TryInsertAsync(NewFiring f, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var inserted = await conn.ExecuteAsync(new CommandDefinition("""
            INSERT INTO trigger_firings (id, trigger_id, source, dedupe_key, event_payload, outcome, outcome_detail, decided_at)
            VALUES (@Id, @TriggerId, @Source, @DedupeKey, @Payload::jsonb, @Outcome, @OutcomeDetail,
                    CASE WHEN @Outcome = 'pending' THEN NULL ELSE now() END)
            ON CONFLICT (trigger_id, dedupe_key) DO NOTHING
            """, new { f.Id, f.TriggerId, f.Source, f.DedupeKey, Payload = JsonSerializer.Serialize(f.EventPayload),
                       Outcome = TriggerWireNames.Of(f.Outcome), f.OutcomeDetail }, cancellationToken: ct));
        return inserted == 1 ? FiringInsert.Inserted : FiringInsert.Duplicate;
    }

    public async Task RecordOutcomeAsync(FiringOutcomeRecord r, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(new CommandDefinition("""
            UPDATE trigger_firings
            SET outcome = @Outcome, outcome_detail = COALESCE(@Detail, outcome_detail),
                superseded_by = COALESCE(@SupersededBy, superseded_by), run_id = COALESCE(@RunId, run_id), decided_at = now()
            WHERE id = @FiringId
            """, new { r.FiringId, Outcome = TriggerWireNames.Of(r.Outcome), r.Detail, r.SupersededBy, r.RunId }, cancellationToken: ct));
    }

    public async Task<Maybe<TriggerFiring>> GetAsync(Guid id, CancellationToken ct = default)
    {
        var rows = await QueryAsync($"SELECT {Columns} FROM trigger_firings WHERE id = @id", new { id }, ct);
        return rows.Count == 0 ? Maybe<TriggerFiring>.None : rows[0];
    }

    public Task<IReadOnlyList<TriggerFiring>> ListForTriggerAsync(Guid triggerId, int limit, CancellationToken ct = default) =>
        QueryAsync($"SELECT {Columns} FROM trigger_firings WHERE trigger_id = @triggerId ORDER BY received_at DESC LIMIT @limit",
            new { triggerId, limit }, ct);

    // A started firing whose run_id was nulled by ON DELETE SET NULL has no run left to finish.
    public async Task<bool> HasUnfinishedWorkAsync(Guid triggerId, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        return await conn.ExecuteScalarAsync<bool>(new CommandDefinition("""
            SELECT EXISTS (
                SELECT 1 FROM trigger_firings f LEFT JOIN runs r ON r.id = f.run_id
                WHERE f.trigger_id = @triggerId
                  AND (f.outcome IN ('pending','coalesced','awaiting_approval')
                       OR (f.outcome = 'started' AND r.id IS NOT NULL AND r.status NOT IN ('completed','failed','cancelled'))))
            """, new { triggerId }, cancellationToken: ct));
    }

    private async Task<IReadOnlyList<TriggerFiring>> QueryAsync(string sql, object args, CancellationToken ct)
    {
        await using var conn = dataSource.CreateConnection();
        var rows = await conn.QueryAsync<FiringRow>(new CommandDefinition(sql, args, cancellationToken: ct));
        return rows.Select(FromRow).ToList();
    }

    private static TriggerFiring FromRow(FiringRow r) => new(
        r.id, r.trigger_id, r.received_at, r.source, r.dedupe_key,
        JsonSerializer.Deserialize<Dictionary<string, string>>(r.event_payload)!,
        TriggerWireNames.Outcome(r.outcome), r.outcome_detail, r.superseded_by, r.run_id, r.decided_at);

    private sealed record FiringRow(Guid id, Guid trigger_id, DateTime received_at, string source, string dedupe_key,
        string event_payload, string outcome, string? outcome_detail, Guid? superseded_by, Guid? run_id, DateTime? decided_at);
}
