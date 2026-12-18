using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// The Trigger slot's one decision procedure, run inside a caller-owned transaction so a run
/// ending and the admission of the firing it was holding back commit together (Shield: no
/// shared in-memory state between API instances, only this row lock).
/// </summary>
internal static class TriggerRuntimeTransaction
{
    private sealed record Locked(string State, string Approval, string Concurrency, string RuntimeJson);

    /// <summary>None when the Trigger is gone. Otherwise the decision, already persisted.</summary>
    public static async Task<Maybe<FiringDecision>> ApplyAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid triggerId, FiringInput input, CancellationToken ct)
    {
        var locked = await conn.QuerySingleOrDefaultAsync<Locked>(new CommandDefinition(
            """
            SELECT state AS State, approval AS Approval, concurrency AS Concurrency, runtime_json::text AS RuntimeJson
              FROM triggers WHERE id = @triggerId FOR UPDATE
            """, new { triggerId }, tx, cancellationToken: ct));
        if (locked is null)
            return Maybe<FiringDecision>.None;
        var decision = FiringDecider.Decide(TriggerRuntimeJson.Parse(locked.RuntimeJson), input, PolicyOf(locked));
        await WriteRuntimeAsync(conn, tx, triggerId, decision.Runtime, ct);
        await RecordOutcomesAsync(conn, tx, decision.Actions, ct);
        return decision;
    }

    /// <summary>Starts the firing's run id in the runtime and marks the firing started; false if it holds no slot.</summary>
    public static async Task<bool> RecordStartedAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid triggerId, Guid firingId, Guid runId, CancellationToken ct)
    {
        var json = await conn.ExecuteScalarAsync<string?>(new CommandDefinition(
            "SELECT runtime_json::text FROM triggers WHERE id = @triggerId FOR UPDATE", new { triggerId }, tx, cancellationToken: ct));
        await MarkFiringStartedAsync(conn, tx, firingId, runId, ct);
        if (json is null)
            return false;
        var runtime = TriggerRuntimeJson.Parse(json);
        if (!runtime.InFlight.Any(r => r.FiringId == firingId))
            return false;
        await WriteRuntimeAsync(conn, tx, triggerId, runtime.WithRunId(firingId, runId), ct);
        return true;
    }

    private static TriggerPolicy PolicyOf(Locked row) => new(
        TriggerWireNames.State(row.State), TriggerWireNames.Approval(row.Approval), TriggerWireNames.Concurrency(row.Concurrency));

    private static Task WriteRuntimeAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid triggerId, TriggerRuntime runtime, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            "UPDATE triggers SET runtime_json = @json::jsonb, runtime_updated_at = now() WHERE id = @triggerId",
            new { triggerId, json = TriggerRuntimeJson.Serialize(runtime) }, tx, cancellationToken: ct));

    private static async Task RecordOutcomesAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, IReadOnlyList<FiringAction> actions, CancellationToken ct)
    {
        foreach (var record in actions.OfType<FiringAction.Record>())
            await conn.ExecuteAsync(new CommandDefinition(
                """
                UPDATE trigger_firings
                   SET outcome = @Outcome, outcome_detail = COALESCE(@Detail, outcome_detail),
                       superseded_by = COALESCE(@SupersededBy, superseded_by), decided_at = now()
                 WHERE id = @FiringId
                """,
                new { record.FiringId, Outcome = TriggerWireNames.Of(record.Outcome), record.Detail, record.SupersededBy },
                tx, cancellationToken: ct));
    }

    // Only a firing still waiting to start moves to started: a firing that ended (run finished
    // first, or the decider superseded it) keeps its recorded outcome.
    private static Task MarkFiringStartedAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, Guid firingId, Guid runId, CancellationToken ct) =>
        conn.ExecuteAsync(new CommandDefinition(
            """
            UPDATE trigger_firings SET outcome = 'started', run_id = @runId, decided_at = now()
             WHERE id = @firingId AND outcome IN ('pending', 'coalesced', 'awaiting_approval')
            """, new { firingId, runId }, tx, cancellationToken: ct));

    public static IReadOnlyList<FiringStart> StartsOf(Guid triggerId, FiringDecision decision) =>
        decision.Actions.OfType<FiringAction.StartRun>().Select(s => new FiringStart(triggerId, s.FiringId)).ToList();
}
