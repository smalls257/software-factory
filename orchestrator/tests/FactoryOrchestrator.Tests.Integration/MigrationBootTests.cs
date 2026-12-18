using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

/// Boot goes through Migrations.ApplyAsync, so these run the real runner on a database of their own: a guard
/// that only its own unit tests call would stay green if the runner stopped calling it.
public class MigrationBootTests : IClassFixture<PostgresFixture>
{
    private const string PlantedToken = "ghp_plantedplantedplantedplantedplanted1234";
    private readonly PostgresFixture _fx;

    public MigrationBootTests(PostgresFixture fx) => _fx = fx;

    private static string? NoEnv(string _) => null;

    private async Task<string> BootedDatabaseAsync(Func<string, string?> getEnv)
    {
        var name = $"boot_{Guid.NewGuid():N}";
        await using (var admin = await _fx.DataSource.OpenConnectionAsync())
            await new NpgsqlCommand($"CREATE DATABASE {name}", admin).ExecuteNonQueryAsync();
        var connectionString = new NpgsqlConnectionStringBuilder(_fx.ConnectionString) { Database = name, Pooling = false }.ConnectionString;
        await Migrations.ApplyAsync(connectionString, getEnv);
        return connectionString;
    }

    private static async Task ExecuteAsync(string connectionString, string sql, params (string Name, object Value)[] parameters)
    {
        await using var conn = new NpgsqlConnection(connectionString);
        await conn.OpenAsync();
        await using var cmd = new NpgsqlCommand(sql, conn);
        foreach (var (name, value) in parameters) cmd.Parameters.AddWithValue(name, value);
        await cmd.ExecuteNonQueryAsync();
    }

    private static async Task<long> CountAsync(string connectionString, string sql)
    {
        await using var conn = new NpgsqlConnection(connectionString);
        await conn.OpenAsync();
        return (long)(await new NpgsqlCommand(sql, conn).ExecuteScalarAsync())!;
    }

    private static Task PlantStoredTokenAsync(string connectionString, string value) => ExecuteAsync(connectionString,
        "INSERT INTO factory_settings (key, value) VALUES ('github.pat_token', @v) ON CONFLICT (key) DO UPDATE SET value = @v; DELETE FROM schema_migrations WHERE version = 68;",
        ("v", value));

    private const string StoredTokenRows = "SELECT count(*) FROM factory_settings WHERE key = 'github.pat_token'";

    [Fact]
    public async Task AFreshInstallBootsWithNoGitHubTokenInEnv()
    {
        var connectionString = await BootedDatabaseAsync(NoEnv);

        Assert.Equal(1, await CountAsync(connectionString, "SELECT count(*) FROM schema_migrations WHERE version = 68"));
    }

    [Fact]
    public async Task BootRefusesAndKeepsAStoredTokenThatEnvDoesNotHold()
    {
        var connectionString = await BootedDatabaseAsync(NoEnv);
        await PlantStoredTokenAsync(connectionString, PlantedToken);

        var refusal = await Assert.ThrowsAsync<InvalidOperationException>(() => Migrations.ApplyAsync(connectionString, NoEnv));

        Assert.Contains("github.pat_token", refusal.Message);
        Assert.DoesNotContain(PlantedToken, refusal.Message);
        Assert.Equal(1, await CountAsync(connectionString, StoredTokenRows));
        Assert.Equal(0, await CountAsync(connectionString, "SELECT count(*) FROM schema_migrations WHERE version = 68"));
    }

    [Fact]
    public async Task BootDeletesAStoredTokenOnceEnvHoldsTheSameValue()
    {
        var connectionString = await BootedDatabaseAsync(NoEnv);
        await PlantStoredTokenAsync(connectionString, PlantedToken);

        await Migrations.ApplyAsync(connectionString, name => name == "GITHUB_TOKEN" ? PlantedToken : null);

        Assert.Equal(0, await CountAsync(connectionString, StoredTokenRows));
    }

    [Fact]
    public async Task AClearedStudioFieldBootsWithoutEnv()
    {
        var connectionString = await BootedDatabaseAsync(NoEnv);
        await PlantStoredTokenAsync(connectionString, "");

        await Migrations.ApplyAsync(connectionString, NoEnv);

        Assert.Equal(0, await CountAsync(connectionString, StoredTokenRows));
    }

    [Fact]
    public async Task MigrationEightyFiveKeepsEveryKeyThatPredatesItHeldForTheFullRetention()
    {
        var connectionString = await BootedDatabaseAsync(NoEnv);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        await ExecuteAsync(connectionString,
            "INSERT INTO webhook_replay_keys (replay_key, handled_at) VALUES (@k, NULL); DELETE FROM schema_migrations WHERE version = 85;", ("k", key));

        await Migrations.ApplyAsync(connectionString, NoEnv);

        await using var dataSource = NpgsqlDataSource.Create(connectionString);
        var expiredLease = new WebhookReplayLedger(dataSource, lease: TimeSpan.FromMilliseconds(-1));
        Assert.False(await expiredLease.TryClaimAsync(key, CancellationToken.None));
    }
}
