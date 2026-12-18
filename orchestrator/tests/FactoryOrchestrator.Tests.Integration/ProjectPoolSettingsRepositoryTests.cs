using Dapper;
using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public sealed class ProjectPoolSettingsRepositoryTests : IClassFixture<PostgresFixture>
{
    private readonly PostgresFixture _fixture;

    public ProjectPoolSettingsRepositoryTests(PostgresFixture fixture)
    {
        _fixture = fixture;
        DapperSetup.Configure();
    }

    [Fact]
    public async Task GetAsync_ReturnsDefaults_WhenProjectExistsWithoutOverrides()
    {
        var projectId = await SeedProjectAsync();
        var sut = new ProjectPoolSettingsRepository(_fixture.DataSource);

        var settings = await sut.GetAsync(projectId, CancellationToken.None);

        Assert.Equal(5, settings.PoolCap);
        Assert.Equal(TimeSpan.FromMinutes(30), settings.IdleTimeout);
    }

    [Fact]
    public async Task GetAsync_ReturnsOverrides_WhenColumnsAreSet()
    {
        var projectId = await SeedProjectAsync();
        await using (var conn = new NpgsqlConnection(_fixture.ConnectionString))
        {
            await conn.OpenAsync();
            await conn.ExecuteAsync(
                "UPDATE projects SET pi_pool_cap = @cap, pi_idle_timeout_min = @idle WHERE id = @id",
                new { cap = 12, idle = 7, id = projectId });
        }

        var settings = await new ProjectPoolSettingsRepository(_fixture.DataSource)
            .GetAsync(projectId, CancellationToken.None);

        Assert.Equal(12, settings.PoolCap);
        Assert.Equal(TimeSpan.FromMinutes(7), settings.IdleTimeout);
    }

    [Fact]
    public async Task GetAsync_Throws_WhenProjectMissing()
    {
        var sut = new ProjectPoolSettingsRepository(_fixture.DataSource);
        await Assert.ThrowsAsync<InvalidOperationException>(
            () => sut.GetAsync(Guid.NewGuid(), CancellationToken.None));
    }

    private async Task<Guid> SeedProjectAsync()
    {
        var id = Guid.NewGuid();
        await using var conn = new NpgsqlConnection(_fixture.ConnectionString);
        await conn.OpenAsync();
        await conn.ExecuteAsync(
            "INSERT INTO projects (id, name) VALUES (@id, @name)",
            new { id, name = $"pool-test-{id:N}" });
        return id;
    }
}
