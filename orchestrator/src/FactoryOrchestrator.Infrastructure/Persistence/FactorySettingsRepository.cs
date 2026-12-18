namespace FactoryOrchestrator.Infrastructure.Persistence;

using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using Npgsql;

public class FactorySettingsRepository(NpgsqlDataSource dataSource) : IFactorySettingsRepository
{
    public async Task<string?> GetAsync(string key, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        return await conn.QuerySingleOrDefaultAsync<string>(
            "SELECT value FROM factory_settings WHERE key = @key", new { key });
    }

    public async Task SetAsync(string key, string value, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync("""
            INSERT INTO factory_settings (key, value, updated_at)
            VALUES (@key, @value, now())
            ON CONFLICT (key) DO UPDATE SET value = @value, updated_at = now()
            """, new { key, value });
    }

    public async Task<Dictionary<string, string>> GetAllAsync(CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var rows = await conn.QueryAsync<(string Key, string Value)>(
            "SELECT key, value FROM factory_settings");
        return rows.ToDictionary(r => r.Key, r => r.Value);
    }
}
