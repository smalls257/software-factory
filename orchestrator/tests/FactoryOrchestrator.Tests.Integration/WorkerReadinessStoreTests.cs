using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Integration;

public class WorkerReadinessStoreTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private static readonly DateTimeOffset Now = new(2026, 12, 18, 10, 0, 0, TimeSpan.Zero);

    private WorkerReadinessStore Store()
    {
        DapperSetup.Configure();
        return new WorkerReadinessStore(fx.DataSource, NullLogger<WorkerReadinessStore>.Instance);
    }

    private static WorkerSecretReadiness Report(string id, DateTimeOffset at, params string[] names) =>
        new(id, names, "app", ["file"], at);

    [Fact]
    public async Task Upsert_ReplacesTheWorkersPreviousReport_AndRoundTripsEveryField()
    {
        var store = Store();
        await store.UpsertAsync(Report("store-w1", Now, "model_api_key"), default);
        await store.UpsertAsync(Report("store-w1", Now.AddMinutes(1), "github_token"), default);

        var stored = Assert.Single((await store.ListAsync(default)).Where(r => r.WorkerId == "store-w1"));
        Assert.Equal(["github_token"], stored.SecretNames);
        Assert.Equal("app", stored.GitHubMode);
        Assert.Equal(["file"], stored.Sources);
        Assert.Equal(Now.AddMinutes(1), stored.ReportedAt);
    }

    [Fact]
    public async Task Upsert_PrunesReportsOlderThan24Hours_ButKeepsTheOneJustWritten()
    {
        var store = Store();
        await store.UpsertAsync(Report("prune-dead", Now.AddHours(-30), "a"), default);

        await store.UpsertAsync(Report("prune-live", Now, "a"), default);

        var ids = (await store.ListAsync(default)).Select(r => r.WorkerId).ToList();
        Assert.DoesNotContain("prune-dead", ids);
        Assert.Contains("prune-live", ids);
    }

    [Fact]
    public async Task Upsert_KeepsAReportThatIsStaleButWithin24Hours()
    {
        var store = Store();
        await store.UpsertAsync(Report("recent-stale", Now.AddHours(-2), "a"), default);

        await store.UpsertAsync(Report("recent-live", Now, "a"), default);

        Assert.Contains("recent-stale", (await store.ListAsync(default)).Select(r => r.WorkerId));
    }
}
