using FactoryOrchestrator.Core.Loops;

namespace FactoryOrchestrator.Tests.Unit.Loops;

public class ResultsAdtTests
{
    [Fact]
    public void ContinueAsNew_IsCycleTerminationOutcome_CarriesNextCycleNumber()
    {
        CycleTerminationOutcome outcome = new ContinueAsNew(3);

        var cont = Assert.IsType<ContinueAsNew>(outcome);
        Assert.Equal(3, cont.NextCycleNumber);
    }

    [Fact]
    public void StopLoop_IsCycleTerminationOutcome_CarriesStatusAndReason()
    {
        CycleTerminationOutcome outcome = new StopLoop(CycleStatus.Failed, "gate_rejected");

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Failed, stop.FinalStatus);
        Assert.Equal("gate_rejected", stop.Reason);
    }

    [Fact]
    public void CycleResult_CarriesStatusReasonAndCycleNumber()
    {
        var result = new CycleResult(CycleStatus.Ok, null, CycleNumber: 2);

        Assert.Equal(CycleStatus.Ok, result.Status);
        Assert.Null(result.Reason);
        Assert.Equal(2, result.CycleNumber);
    }
}
