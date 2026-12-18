using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class StoredGitHubSettingsRetirementTests : IClassFixture<PostgresFixture>
{
    private const string PlantedValue = "ghp_plantedplantedplantedplantedplanted1234";
    private readonly PostgresFixture _fx;

    public StoredGitHubSettingsRetirementTests(PostgresFixture fx) => _fx = fx;

    private static string? NoEnv(string _) => null;

    private Task<int> RunAsync(Func<string, string?> getEnv) => RunAsync(getEnv, PlantedValue);

    private async Task<int> RunAsync(Func<string, string?> getEnv, string storedValue)
    {
        await using var conn = await _fx.DataSource.OpenConnectionAsync();
        await using (var plant = new NpgsqlCommand(
            "INSERT INTO factory_settings (key, value) VALUES ('github.pat_token', @v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", conn))
        {
            plant.Parameters.AddWithValue("v", storedValue);
            await plant.ExecuteNonQueryAsync();
        }
        await StoredGitHubSettingsRetirement.RefuseUnlessEnvHoldsTheStoredValuesAsync(conn, getEnv);
        await using var retire = new NpgsqlCommand(StoredGitHubSettingsRetirement.DeleteSql, conn);
        await retire.ExecuteNonQueryAsync();
        await using var count = new NpgsqlCommand("SELECT count(*) FROM factory_settings WHERE key = 'github.pat_token'", conn);
        return Convert.ToInt32(await count.ExecuteScalarAsync());
    }

    [Fact]
    public async Task AStoredPatThatIsNotInEnvStopsTheMigrationAndIsNotDeleted()
    {
        var refusal = await Assert.ThrowsAsync<InvalidOperationException>(() => RunAsync(NoEnv));

        Assert.Contains("github.pat_token", refusal.Message);
        Assert.DoesNotContain(PlantedValue, refusal.Message);
        await using var conn = await _fx.DataSource.OpenConnectionAsync();
        await using var still = new NpgsqlCommand("SELECT count(*) FROM factory_settings WHERE key = 'github.pat_token'", conn);
        Assert.Equal(1, Convert.ToInt32(await still.ExecuteScalarAsync()));
    }

    [Fact]
    public async Task OnceTheReplacementIsInEnvTheStoredRowIsDeleted()
    {
        var remaining = await RunAsync(name => name == "GITHUB_TOKEN" ? PlantedValue : null);

        Assert.Equal(0, remaining);
    }

    [Fact]
    public async Task AnEnvTokenThatDiffersFromTheStoredOneStopsTheMigrationAndIsNotDeleted()
    {
        var refusal = await Assert.ThrowsAsync<InvalidOperationException>(() => RunAsync(name => name == "GITHUB_TOKEN" ? "ghp_a_different_token" : null));

        Assert.Contains("github.pat_token", refusal.Message);
        Assert.DoesNotContain(PlantedValue, refusal.Message);
        Assert.DoesNotContain("ghp_a_different_token", refusal.Message);
    }

    [Fact]
    public async Task TheWorkerOnlyGhTokenDoesNotCountAsTheMovedValue()
    {
        await Assert.ThrowsAsync<InvalidOperationException>(() => RunAsync(name => name == "GH_TOKEN" ? PlantedValue : null));
    }

    // An operator who cleared the field in Studio leaves an empty row; there is no secret to protect,
    // so it must not stop the orchestrator from booting when env holds nothing.
    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    public async Task ABlankStoredRowIsDeletedWithoutAnEnvToken(string blank)
    {
        var remaining = await RunAsync(NoEnv, blank);

        Assert.Equal(0, remaining);
    }
}
