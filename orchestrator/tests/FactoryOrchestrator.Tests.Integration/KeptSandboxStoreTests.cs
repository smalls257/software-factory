using Dapper;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class KeptSandboxStoreTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private static readonly DateTimeOffset Expiry = new(2026, 12, 18, 14, 30, 0, TimeSpan.Zero);

    [Fact]
    public async Task FindReturnsTheKeptNameAndExpiry_AndNoneWhenNothingIsKept()
    {
        var store = Store();
        var kept = await SeedRunAsync("octo-factory-abc123");
        var bare = await SeedRunAsync(null);

        var found = await store.FindAsync(kept);

        Assert.Equal("octo-factory-abc123", found.Value.Name);
        Assert.Equal(Expiry, found.Value.ExpiresAt);
        Assert.True((await store.FindAsync(bare)).HasNoValue);
    }

    [Fact]
    public async Task ClearEmptiesBothColumns_AndASecondClearIsHarmless()
    {
        var store = Store();
        var run = await SeedRunAsync("cs-1");

        await store.ClearAsync(run, "cs-1");
        await store.ClearAsync(run, "cs-1");

        Assert.True((await store.FindAsync(run)).HasNoValue);
        Assert.Null(await ExpiryColumnAsync(run));
    }

    [Fact]
    public async Task ClearForAnotherName_LeavesTheRunsSandboxAlone()
    {
        var store = Store();
        var run = await SeedRunAsync("cs-1");

        await store.ClearAsync(run, "some-other-codespace");

        Assert.Equal("cs-1", (await store.FindAsync(run)).Value.Name);
    }

    private KeptSandboxStore Store()
    {
        DapperSetup.Configure();
        return new KeptSandboxStore(fx.DataSource, Microsoft.Extensions.Logging.Abstractions.NullLogger<KeptSandboxStore>.Instance);
    }

    private async Task<Guid> SeedRunAsync(string? keptName)
    {
        var taskId = Guid.NewGuid();
        await fx.DataSource.CreateCommand(
            $"INSERT INTO tasks (id, title, description, repo, loop_ref, status, created_at, updated_at) VALUES ('{taskId}', 't', 't', 'o/x', 'l@1', 'Running', now(), now())")
            .ExecuteNonQueryAsync();
        var runId = await TestRunSeed.InsertRunAsync(fx.DataSource, taskId);
        if (keptName is null) return runId;
        await using var conn = await fx.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            "UPDATE runs SET kept_sandbox_name = @keptName, kept_sandbox_expires_at = @Expiry WHERE id = @runId",
            new { keptName, Expiry = Expiry.UtcDateTime, runId });
        return runId;
    }

    private async Task<DateTime?> ExpiryColumnAsync(Guid runId)
    {
        await using var conn = await fx.DataSource.OpenConnectionAsync();
        return await conn.ExecuteScalarAsync<DateTime?>("SELECT kept_sandbox_expires_at FROM runs WHERE id = @runId", new { runId });
    }
}
