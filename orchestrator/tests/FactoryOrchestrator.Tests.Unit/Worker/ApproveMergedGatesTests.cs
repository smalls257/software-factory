using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class ApproveMergedGatesTests
{
    private readonly Worker.InMemoryRuns _runs = new();
    private readonly StubMergeProbe _merges = new();
    private readonly RecordingRunControl _control = new();

    private ApproveMergedGatesHandler Handler => new(_runs, _merges, _control, NullLogger<ApproveMergedGatesHandler>.Instance);

    private Run Waiting(string? prUrl, RunStatus status = RunStatus.WaitingGate, string? state = PausedCycle.AsksForTheMerge)
    {
        var run = new Run { Id = Guid.NewGuid(), Status = status, PrUrl = prUrl };
        _runs.Rows[run.Id] = run;
        _runs.Cycles[run.Id] = [PausedCycle.With(run.Id, state)];
        return run;
    }

    [Fact]
    public async Task ApprovesAGateWhoseDeliveredPrMerged()
    {
        var run = Waiting("https://github.com/acme/api/pull/7");
        _merges.Merged.Add("acme/api#7");

        var approved = await Handler.HandleAsync(CancellationToken.None);

        var (resumedId, verdict) = Assert.Single(_control.Resumed);
        Assert.Equal(1, approved);
        Assert.Equal(run.Id, resumedId);
        Assert.True(verdict.Approved);
        Assert.Equal(ApproveMergedGatesHandler.Approver, verdict.DecidedBy);
    }

    [Fact]
    public async Task LeavesAGateWhosePrIsStillOpen()
    {
        Waiting("https://github.com/acme/api/pull/7");

        await Handler.HandleAsync(CancellationToken.None);

        Assert.Empty(_control.Resumed);
    }

    [Fact]
    public async Task IgnoresARunWithoutAParsablePrUrl_AndRunsThatAreNotWaiting()
    {
        Waiting(null);
        Waiting("not a url");
        Waiting("https://github.com/acme/api/pull/9", RunStatus.Running);
        _merges.Merged.Add("acme/api#9");

        await Handler.HandleAsync(CancellationToken.None);

        Assert.Empty(_control.Resumed);
    }

    [Fact]
    public async Task OneUnreachableCheck_DoesNotCostTheOtherGatesTheirApproval()
    {
        Waiting("https://github.com/acme/api/pull/1");
        var healthy = Waiting("https://github.com/acme/api/pull/2");
        _merges.Unreachable.Add("acme/api#1");
        _merges.Merged.Add("acme/api#2");

        await Handler.HandleAsync(CancellationToken.None);

        Assert.Equal(healthy.Id, Assert.Single(_control.Resumed).RunId);
    }

    [Fact]
    public async Task AGateThatNoLongerWaits_IsNotCountedAsApproved()
    {
        var run = Waiting("https://github.com/acme/api/pull/3");
        _merges.Merged.Add("acme/api#3");
        _control.NotWaiting.Add(run.Id);

        var approved = await Handler.HandleAsync(CancellationToken.None);

        Assert.Equal(0, approved);
    }

    [Theory]
    [InlineData(PausedCycle.AsksToDeploy)]
    [InlineData("""{"pr_merged": false, "nested_pause": {"at": "x", "state": {"pr_merged": false}, "inner": {"at": "y", "state": {"pr_merged": true}}}}""")]
    [InlineData(null)]
    public async Task AGateThatAsksSomethingOtherThanTheMerge_IsLeftToAPerson(string? state)
    {
        Waiting("https://github.com/acme/api/pull/7", state: state);
        _merges.Merged.Add("acme/api#7");

        Assert.Equal(0, await Handler.HandleAsync(CancellationToken.None));
        Assert.Empty(_control.Resumed);
    }
}
