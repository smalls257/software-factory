using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class TriggerOverviewQueryTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryReceipts _receipts = new();
    private readonly StubLoopRegistry _registry = new(
        new LoopVersionInfo("sf-acceptance", 4, []), new LoopVersionInfo("sf-acceptance", 5, []));
    private readonly Guid _projectId = Guid.NewGuid();

    private TriggerOverviewQuery Query => new(_triggers, _firings, _receipts, _registry, NullLogger<TriggerOverviewQuery>.Instance);

    private Trigger Seed(FiringSpec firing, string loopRef = "sf-acceptance@4")
    {
        var trigger = new Trigger(Guid.NewGuid(), _projectId, $"t-{Guid.NewGuid():N}", loopRef, "me/app",
            new Dictionary<string, TriggerBinding>(), firing, TriggerState.Active,
            TriggerApproval.None, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
        return trigger;
    }

    [Fact]
    public async Task List_ReportsANewerPublishedVersion()
    {
        Seed(new FiringSpec.Manual());
        var overview = Assert.Single(await Query.ListAsync(_projectId, default));
        Assert.True(overview.UpdateAvailable);
        Assert.Equal(5, overview.LatestVersion);
    }

    [Fact]
    public async Task List_WhenPinnedToTheLatest_ReportsNoUpdate()
    {
        Seed(new FiringSpec.Manual(), "sf-acceptance@5");
        var overview = Assert.Single(await Query.ListAsync(_projectId, default));
        Assert.False(overview.UpdateAvailable);
    }

    [Fact]
    public async Task List_ForALatestBinding_ReportsNoUpdateButStillTheNewestVersion()
    {
        Seed(new FiringSpec.Manual(), "sf-acceptance@latest");
        var overview = Assert.Single(await Query.ListAsync(_projectId, default));
        Assert.False(overview.UpdateAvailable);
        Assert.Equal(5, overview.LatestVersion);
    }

    [Fact]
    public async Task List_WhenRegistryUnreachable_ReportsUpdateUnknown()
    {
        Seed(new FiringSpec.Manual());
        _registry.Unreachable = true;
        var overview = Assert.Single(await Query.ListAsync(_projectId, default));
        Assert.Null(overview.UpdateAvailable);
        Assert.Null(overview.LatestVersion);
    }

    public static TheoryData<Exception> RegistryFailures => new()
    {
        new TaskCanceledException("HttpClient timeout"),
        new System.Text.Json.JsonException("malformed body"),
        new InvalidOperationException("unsupported params shape"),
        new UnsupportedLoopVersionException("sf-acceptance@5", "params is an Object, not a list"),
    };

    [Theory]
    [MemberData(nameof(RegistryFailures))]
    public async Task List_WhenRegistryFailsWithoutCallerCancelling_ReportsUpdateUnknown(Exception failure)
    {
        Seed(new FiringSpec.Manual());
        _registry.Throws = failure;
        var overview = Assert.Single(await Query.ListAsync(_projectId, default));
        Assert.Null(overview.UpdateAvailable);
    }

    [Fact]
    public async Task List_WhenTheCallerCancels_Propagates()
    {
        Seed(new FiringSpec.Manual());
        _registry.Throws = new TaskCanceledException();
        using var cts = new CancellationTokenSource();
        cts.Cancel();
        await Assert.ThrowsAsync<TaskCanceledException>(() => Query.ListAsync(_projectId, cts.Token));
    }

    [Fact]
    public async Task List_CarriesTheLastFiringAndLastEventReceived()
    {
        var trigger = Seed(new FiringSpec.BranchMerge("main"));
        await _receipts.RecordAsync("me/app", "branch_merge");
        await _firings.TryInsertAsync(new NewFiring(Guid.NewGuid(), trigger.Id, "manual", "k",
            new Dictionary<string, string>(), FiringOutcome.Coalesced, null));
        var overview = Assert.Single(await Query.ListAsync(_projectId, default));
        Assert.Equal(FiringOutcome.Coalesced, overview.LastFiring!.Outcome);
        Assert.NotNull(overview.LastEventReceived);
    }

    // A hung registry costs one timeout per distinct loop, not one per Trigger.
    [Fact]
    public async Task List_AsksTheRegistryOncePerLoop()
    {
        Seed(new FiringSpec.Manual());
        Seed(new FiringSpec.BranchMerge("main"));
        var overviews = await Query.ListAsync(_projectId, default);
        Assert.All(overviews, o => Assert.Equal(5, o.LatestVersion));
        Assert.Equal(1, _registry.Calls);
    }

    [Fact]
    public async Task List_AsksTheRegistryAboutDistinctLoopsConcurrently()
    {
        Seed(new FiringSpec.Manual(), "loop-a@1");
        Seed(new FiringSpec.Manual(), "loop-b@1");
        var registry = new RegistryAnsweringOnceAllAreAsked(expectedConcurrentCalls: 2);
        var query = new TriggerOverviewQuery(_triggers, _firings, _receipts, registry, NullLogger<TriggerOverviewQuery>.Instance);
        var overviews = await query.ListAsync(_projectId, default);
        Assert.All(overviews, o => Assert.Equal(7, o.LatestVersion));
    }

    // Answers only once every expected call is in flight; a sequential caller times out here.
    private sealed class RegistryAnsweringOnceAllAreAsked(int expectedConcurrentCalls) : ILoopRegistryClient
    {
        private readonly TaskCompletionSource _allAsked = new(TaskCreationOptions.RunContinuationsAsynchronously);
        private int _asked;
        public async Task<CSharpFunctionalExtensions.Maybe<LoopVersionInfo>> GetVersionAsync(string name, int? version, CancellationToken ct)
        {
            if (Interlocked.Increment(ref _asked) == expectedConcurrentCalls) _allAsked.SetResult();
            await _allAsked.Task.WaitAsync(TimeSpan.FromSeconds(5), ct);
            return new LoopVersionInfo(name, 7, []);
        }
    }

    [Fact]
    public async Task Get_UnknownTrigger_IsNone()
    {
        Assert.True((await Query.GetAsync(Guid.NewGuid(), default)).HasNoValue);
    }
}
