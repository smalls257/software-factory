using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class PostgresTriggerRuntime(NpgsqlDataSource dataSource, ILogger<PostgresTriggerRuntime> logger) : ITriggerRuntime
{
    public async Task<Maybe<FiringDecision>> ApplyAsync(Guid triggerId, FiringInput input, CancellationToken ct = default)
    {
        logger.LogDebug("Applying {Input} to trigger {TriggerId}", input.GetType().Name, triggerId);
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var decision = await TriggerRuntimeTransaction.ApplyAsync(conn, tx, triggerId, input, ct);
        await tx.CommitAsync(ct);
        return decision;
    }

    public async Task<bool> RecordRunStartedAsync(Guid triggerId, Guid firingId, Guid runId, CancellationToken ct = default)
    {
        logger.LogDebug("Recording run {RunId} for firing {FiringId} of trigger {TriggerId}", runId, firingId, triggerId);
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        var held = await TriggerRuntimeTransaction.RecordStartedAsync(conn, tx, triggerId, firingId, runId, ct);
        await tx.CommitAsync(ct);
        return held;
    }

    // Admitted by the decider (a slot is held) but no run was ever recorded: the process died
    // between the decision commit and the submission. runtime_updated_at is the trigger's last
    // write, so a trigger still being decided is not mistaken for a stalled one.
    public async Task<IReadOnlyList<FiringStart>> ListUnstartedAsync(TimeSpan olderThan, CancellationToken ct = default)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.QueryAsync<(Guid TriggerId, Guid FiringId)>(new CommandDefinition(
            """
            SELECT t.id AS TriggerId, (slot ->> 'firing_id')::uuid AS FiringId
              FROM triggers t, jsonb_array_elements(t.runtime_json -> 'in_flight') AS slot
             WHERE slot ->> 'run_id' IS NULL AND t.runtime_updated_at < now() - @olderThan
            """, new { olderThan }, cancellationToken: ct));
        return rows.Select(r => new FiringStart(r.TriggerId, r.FiringId)).ToList();
    }
}
