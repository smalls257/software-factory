using System.Text.Json;
using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class TriggerRepository(NpgsqlDataSource dataSource) : ITriggerRepository
{
    private const string Columns = "id, project_id, name, loop_ref, repo, bindings::text AS bindings, firing::text AS firing, state, approval, concurrency, created_at, updated_at";

    public async Task<Maybe<Trigger>> GetAsync(Guid id, CancellationToken ct = default)
    {
        var rows = await QueryAsync($"SELECT {Columns} FROM triggers WHERE id = @id", new { id }, ct);
        return rows.Count == 0 ? Maybe<Trigger>.None : rows[0];
    }

    public Task<IReadOnlyList<Trigger>> ListForProjectAsync(Guid projectId, CancellationToken ct = default) =>
        QueryAsync($"SELECT {Columns} FROM triggers WHERE project_id = @projectId ORDER BY name", new { projectId }, ct);

    public Task<IReadOnlyList<Trigger>> ListByEventKindAsync(string eventKind, CancellationToken ct = default) =>
        QueryAsync($"SELECT {Columns} FROM triggers WHERE firing->>'kind' = @eventKind", new { eventKind }, ct);

    public async Task<bool> TryInsertAsync(Trigger trigger, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var inserted = await conn.ExecuteAsync(new CommandDefinition("""
            INSERT INTO triggers (id, project_id, name, loop_ref, repo, bindings, firing, state, approval, concurrency, created_at, updated_at)
            VALUES (@Id, @ProjectId, @Name, @LoopRef, @Repo, @Bindings::jsonb, @Firing::jsonb, @State, @Approval, @Concurrency, @CreatedAt, @UpdatedAt)
            ON CONFLICT (project_id, name) DO NOTHING
            """, ToRow(trigger), cancellationToken: ct));
        return inserted == 1;
    }

    // Compare-and-set on the configuration columns themselves, not updated_at: a pause also
    // bumps updated_at, and a pause landing between a PATCH's read and write is not a conflict.
    public async Task<bool> UpdateAsync(Trigger expected, Trigger updated, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var rows = await conn.ExecuteAsync(new CommandDefinition("""
            UPDATE triggers SET loop_ref = @LoopRef, repo = @Repo, bindings = @Bindings::jsonb, firing = @Firing::jsonb,
                approval = @Approval, concurrency = @Concurrency, updated_at = now()
            WHERE id = @Id AND loop_ref = @ExpectedLoopRef AND repo = @ExpectedRepo AND bindings = @ExpectedBindings::jsonb
              AND firing = @ExpectedFiring::jsonb AND approval = @ExpectedApproval AND concurrency = @ExpectedConcurrency
            """, ToConditionalUpdate(expected, updated), cancellationToken: ct));
        return rows == 1;
    }

    private static object ToConditionalUpdate(Trigger expected, Trigger updated) => new
    {
        updated.Id, updated.LoopRef, updated.Repo,
        Bindings = JsonSerializer.Serialize(updated.Bindings), Firing = JsonSerializer.Serialize(updated.Firing),
        Approval = TriggerWireNames.Of(updated.Approval), Concurrency = TriggerWireNames.Of(updated.Concurrency),
        ExpectedLoopRef = expected.LoopRef, ExpectedRepo = expected.Repo,
        ExpectedBindings = JsonSerializer.Serialize(expected.Bindings), ExpectedFiring = JsonSerializer.Serialize(expected.Firing),
        ExpectedApproval = TriggerWireNames.Of(expected.Approval), ExpectedConcurrency = TriggerWireNames.Of(expected.Concurrency),
    };

    public async Task SetStateAsync(Guid id, TriggerState state, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(new CommandDefinition("UPDATE triggers SET state = @State, updated_at = now() WHERE id = @id",
            new { id, State = TriggerWireNames.Of(state) }, cancellationToken: ct));
    }

    public async Task DeleteAsync(Guid id, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(new CommandDefinition("DELETE FROM triggers WHERE id = @id", new { id }, cancellationToken: ct));
    }

    private async Task<IReadOnlyList<Trigger>> QueryAsync(string sql, object args, CancellationToken ct)
    {
        await using var conn = dataSource.CreateConnection();
        var rows = await conn.QueryAsync<TriggerRow>(new CommandDefinition(sql, args, cancellationToken: ct));
        return rows.Select(FromRow).ToList();
    }

    private static object ToRow(Trigger t) => new
    {
        t.Id, t.ProjectId, t.Name, t.LoopRef, t.Repo,
        Bindings = JsonSerializer.Serialize(t.Bindings),
        Firing = JsonSerializer.Serialize(t.Firing),
        State = TriggerWireNames.Of(t.State),
        Approval = TriggerWireNames.Of(t.Approval),
        Concurrency = TriggerWireNames.Of(t.Concurrency),
        t.CreatedAt, t.UpdatedAt,
    };

    private static Trigger FromRow(TriggerRow r) => new(
        r.id, r.project_id, r.name, r.loop_ref, r.repo,
        JsonSerializer.Deserialize<Dictionary<string, TriggerBinding>>(r.bindings)!,
        JsonSerializer.Deserialize<FiringSpec>(r.firing)!,
        TriggerWireNames.State(r.state), TriggerWireNames.Approval(r.approval), TriggerWireNames.Concurrency(r.concurrency),
        r.created_at, r.updated_at);

    private sealed record TriggerRow(Guid id, Guid project_id, string name, string loop_ref, string repo, string bindings,
        string firing, string state, string approval, string concurrency, DateTime created_at, DateTime updated_at);
}
