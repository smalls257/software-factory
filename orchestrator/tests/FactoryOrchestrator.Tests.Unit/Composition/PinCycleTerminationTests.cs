using System.Text.Json;
using FactoryOrchestrator.Core.Loops;
using FactoryOrchestrator.Infrastructure.Composition;

namespace FactoryOrchestrator.Tests.Unit.Composition;

public class PinCycleTerminationTests
{
    private static PinClosure Closure(string? repeatJson, params string[] outputs) =>
        new("coder", [], [],
            repeatJson is null ? null : JsonSerializer.Deserialize<JsonElement>(repeatJson),
            outputs.ToList());

    [Fact]
    public void NoRepeatConfigStopsAfterTheFirstCycle()
    {
        var outcome = PinCycleTermination.Decide(
            Closure(null), cycleNumber: 0, cycleFailed: false, failureReason: null,
            new Dictionary<string, object?>(), []);

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal("completed", stop.Reason);
    }

    [Fact]
    public void ContinuesWhileUnderBudget()
    {
        var outcome = PinCycleTermination.Decide(
            Closure("""{"max_cycles": 3}"""), cycleNumber: 0, cycleFailed: false,
            failureReason: null, new Dictionary<string, object?>(), []);

        Assert.Equal(1, Assert.IsType<ContinueAsNew>(outcome).NextCycleNumber);
    }

    [Fact]
    public void StopsAtTheBudget()
    {
        var outcome = PinCycleTermination.Decide(
            Closure("""{"max_cycles": 3}"""), cycleNumber: 2, cycleFailed: false,
            failureReason: null, new Dictionary<string, object?>(), []);

        Assert.Equal("max_cycles_reached", Assert.IsType<StopLoop>(outcome).Reason);
    }

    [Fact]
    public void AFailedCycleStopsTheLoopCarryingItsReason()
    {
        // A repeat loop that swallows a failed cycle and tries again is a retry
        // nobody asked for.
        var outcome = PinCycleTermination.Decide(
            Closure("""{"max_cycles": 5}"""), cycleNumber: 0, cycleFailed: true,
            failureReason: "coder failed", new Dictionary<string, object?>(), []);

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Failed, stop.FinalStatus);
        Assert.Equal("coder failed", stop.Reason);
    }

    [Fact]
    public void ConvergesWhenADeclaredOutputStaysBelowThresholdForTheWindow()
    {
        // The metric's name IS the declared output it reads: convergence can
        // only observe state the author declared, same rule as the carry.
        var closure = Closure(
            """{"max_cycles": 9, "convergence": {"metric": "open_findings", "threshold": 1, "window": 2}}""",
            "open_findings");

        var outcome = PinCycleTermination.Decide(
            closure, cycleNumber: 3, cycleFailed: false, failureReason: null,
            new Dictionary<string, object?> { ["open_findings"] = 0L },
            convergenceHistory: [0.0]);

        Assert.Equal("converged:open_findings", Assert.IsType<StopLoop>(outcome).Reason);
    }

    [Fact]
    public void DoesNotConvergeBeforeTheWindowIsFull()
    {
        var closure = Closure(
            """{"max_cycles": 9, "convergence": {"metric": "open_findings", "threshold": 1, "window": 2}}""",
            "open_findings");

        var outcome = PinCycleTermination.Decide(
            closure, cycleNumber: 0, cycleFailed: false, failureReason: null,
            new Dictionary<string, object?> { ["open_findings"] = 0L }, convergenceHistory: []);

        Assert.IsType<ContinueAsNew>(outcome);
    }

    [Fact]
    public void AConvergenceMetricNamingAnUndeclaredOutputThrows()
    {
        var closure = Closure(
            """{"max_cycles": 9, "convergence": {"metric": "not_declared", "threshold": 1, "window": 2}}""",
            "open_findings");

        Assert.Throws<InvalidOperationException>(() => PinCycleTermination.Decide(
            closure, cycleNumber: 0, cycleFailed: false, failureReason: null,
            new Dictionary<string, object?>(), []));
    }

    [Fact]
    public void NextHistoryAppendsThisCyclesMetricValue()
    {
        var closure = Closure(
            """{"convergence": {"metric": "open_findings", "threshold": 1, "window": 2}}""",
            "open_findings");

        var history = PinCycleTermination.NextHistory(
            closure, new Dictionary<string, object?> { ["open_findings"] = 2L }, [5.0]);

        Assert.Equal(new[] { 5.0, 2.0 }, history);
    }
}
