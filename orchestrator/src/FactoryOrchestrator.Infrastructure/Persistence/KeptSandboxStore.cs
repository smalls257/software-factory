using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class KeptSandboxStore(NpgsqlDataSource dataSource, ILogger<KeptSandboxStore> logger) : IKeptSandboxStore
{
    private sealed record Row(string? Name, DateTimeOffset? ExpiresAt);

    public async Task<Maybe<KeptSandbox>> FindAsync(Guid runId, CancellationToken ct = default)
    {
        logger.LogDebug("Reading the kept sandbox of run {RunId}", runId);
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var row = await conn.QuerySingleOrDefaultAsync<Row>(new CommandDefinition(
            "SELECT kept_sandbox_name AS Name, kept_sandbox_expires_at AS ExpiresAt FROM runs WHERE id = @runId",
            new { runId }, cancellationToken: ct));
        return row is { Name: not null, ExpiresAt: not null }
            ? new KeptSandbox(row.Name, row.ExpiresAt.Value)
            : Maybe<KeptSandbox>.None;
    }

    public async Task ClearAsync(Guid runId, string name, CancellationToken ct = default)
    {
        logger.LogDebug("Clearing kept sandbox {Sandbox} of run {RunId}", name, runId);
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE runs SET kept_sandbox_name = NULL, kept_sandbox_expires_at = NULL " +
            "WHERE id = @runId AND kept_sandbox_name = @name",
            new { runId, name }, cancellationToken: ct));
    }
}
