using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class ReportWorkerReadinessHandlerTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 18, 10, 0, 0, TimeSpan.Zero);

    [Fact]
    public async Task Report_UpsertsByWorkerId_ASecondReportReplacesTheFirst()
    {
        var store = new InMemoryReadinessStore();
        var handler = new ReportWorkerReadinessHandler(store, new FixedClock(Now));

        await handler.HandleAsync(new("w1", ["model_api_key"], "app", ["file"]), default);
        await handler.HandleAsync(new("w1", ["github_token"], "app", ["env"]), default);

        var stored = Assert.Single(await store.ListAsync(default));
        Assert.Equal(["github_token"], stored.SecretNames);
    }

    [Fact]
    public async Task Report_StampsServerTime_NotAWorkerClock()
    {
        var store = new InMemoryReadinessStore();

        await new ReportWorkerReadinessHandler(store, new FixedClock(Now)).HandleAsync(new("w1", [], null, []), default);

        Assert.Equal(Now, Assert.Single(await store.ListAsync(default)).ReportedAt);
    }

    [Fact]
    public async Task Report_RejectsAnInvalidName_AndStoresNothing()
    {
        var store = new InMemoryReadinessStore();

        var result = await new ReportWorkerReadinessHandler(store, new FixedClock(Now)).HandleAsync(new("w1", ["bad-name"], null, []), default);

        Assert.True(result.IsFailure);
        Assert.Empty(await store.ListAsync(default));
    }
}

internal sealed class FixedClock(DateTimeOffset now) : TimeProvider
{
    public DateTimeOffset Now { get; set; } = now;
    public override DateTimeOffset GetUtcNow() => Now;
}

internal sealed class InMemoryReadinessStore : IWorkerReadinessStore
{
    private readonly Dictionary<string, WorkerSecretReadiness> _rows = new();

    public Task UpsertAsync(WorkerSecretReadiness readiness, CancellationToken ct)
    {
        _rows[readiness.WorkerId] = readiness;
        return Task.CompletedTask;
    }

    public Task<IReadOnlyList<WorkerSecretReadiness>> ListAsync(CancellationToken ct) =>
        Task.FromResult<IReadOnlyList<WorkerSecretReadiness>>(_rows.Values.ToList());
}
