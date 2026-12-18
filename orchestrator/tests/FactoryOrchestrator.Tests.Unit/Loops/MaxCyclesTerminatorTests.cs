using FactoryOrchestrator.Core.Loops;
using FactoryOrchestrator.Core.Loops.Plugs;

namespace FactoryOrchestrator.Tests.Unit.Loops;

public class MaxCyclesTerminatorTests
{
    private static ProjectLoopSnapshot MakeSnapshot(int? maxCycles) => new(
        Id: Guid.NewGuid(), LoopId: Guid.NewGuid(), Version: 1,
        CycleConfig: new CycleConfig(MaxCycles: maxCycles, Convergence: null));

    [Fact]
    public void OkWithCyclesRemaining_ReturnsContinueAsNew()
    {
        var term = new MaxCyclesTerminator();
        var outcome = term.Decide(new CycleResult(CycleStatus.Ok, null, CycleNumber: 0), MakeSnapshot(2));
        var cont = Assert.IsType<ContinueAsNew>(outcome);
        Assert.Equal(1, cont.NextCycleNumber);
    }

    [Fact]
    public void OkAtCap_ReturnsStopLoopOk()
    {
        var term = new MaxCyclesTerminator();
        var outcome = term.Decide(new CycleResult(CycleStatus.Ok, null, CycleNumber: 1), MakeSnapshot(2));
        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Ok, stop.FinalStatus);
        Assert.Equal("max_cycles_reached", stop.Reason);
    }

    [Fact]
    public void Failed_ReturnsStopLoopFailed()
    {
        var term = new MaxCyclesTerminator();
        var outcome = term.Decide(new CycleResult(CycleStatus.Failed, "x failed", CycleNumber: 0), MakeSnapshot(2));
        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Failed, stop.FinalStatus);
        Assert.Equal("x failed", stop.Reason);
    }

    [Fact]
    public void NoMaxCycles_AlwaysContinues()
    {
        var term = new MaxCyclesTerminator();
        var outcome = term.Decide(new CycleResult(CycleStatus.Ok, null, CycleNumber: 1000), MakeSnapshot(null));
        var cont = Assert.IsType<ContinueAsNew>(outcome);
        Assert.Equal(1001, cont.NextCycleNumber);
    }

    [Fact]
    public void OkAtACapOfOne_IsCompleted_BecauseAOneCycleLoopHasNothingToConvergeOn()
    {
        var outcome = new MaxCyclesTerminator().Decide(new CycleResult(CycleStatus.Ok, null, CycleNumber: 0), MakeSnapshot(1));
        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Ok, stop.FinalStatus);
        Assert.Equal("completed", stop.Reason);
    }
}
