using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class ProjectPoolSettingsRepository(NpgsqlDataSource dataSource) : IProjectPoolSettingsRepository
{
    private static readonly ProjectPoolSettings GlobalHelperDefaults = new(4, TimeSpan.FromMinutes(30));

    public async Task<ProjectPoolSettings> GetAsync(Guid projectId, CancellationToken ct)
    {
        if (projectId == Guid.Empty)
            return GlobalHelperDefaults;

        await using var conn = dataSource.CreateConnection();
        var row = await conn.QuerySingleOrDefaultAsync<(int PoolCap, int IdleMinutes)?>(
            new CommandDefinition(
                "SELECT pi_pool_cap, pi_idle_timeout_min FROM projects WHERE id = @id",
                new { id = projectId },
                cancellationToken: ct));

        if (row is null)
            throw new InvalidOperationException($"Project {projectId} not found");

        return new ProjectPoolSettings(row.Value.PoolCap, TimeSpan.FromMinutes(row.Value.IdleMinutes));
    }
}
