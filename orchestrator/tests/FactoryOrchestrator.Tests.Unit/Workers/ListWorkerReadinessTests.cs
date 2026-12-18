using FactoryOrchestrator.Application.Workers;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Tests.Unit.Worker;

namespace FactoryOrchestrator.Tests.Unit.Workers;

public class ListWorkerReadinessTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 18, 10, 0, 0, TimeSpan.Zero);

    [Fact]
    public async Task List_MarksReportsOlderThanThreeMinutesStale()
    {
        var store = new InMemoryReadinessStore();
        await store.UpsertAsync(Report("fresh", Now.AddMinutes(-2)), default);
        await store.UpsertAsync(Report("exactly-3m", Now.AddMinutes(-3)), default);
        await store.UpsertAsync(Report("old", Now.AddMinutes(-3).AddSeconds(-1)), default);

        var views = await new ListWorkerReadinessHandler(store, new FixedClock(Now)).HandleAsync(default);

        Assert.Equal(
            [("fresh", false), ("exactly-3m", false), ("old", true)],
            views.Select(v => (v.Readiness.WorkerId, v.Stale)).ToArray());
    }

    private static WorkerSecretReadiness Report(string id, DateTimeOffset at) => new(id, ["model_api_key"], "app", ["file"], at);
}
