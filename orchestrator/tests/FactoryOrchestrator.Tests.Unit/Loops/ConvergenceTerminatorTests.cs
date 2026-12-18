using System.Text.Json;
using FactoryOrchestrator.Core.Loops;
using FactoryOrchestrator.Core.Loops.Plugs;

namespace FactoryOrchestrator.Tests.Unit.Loops;

public class ConvergenceTerminatorTests
{
    private const string MetricName = "open_findings";

    private static ProjectLoopSnapshot Snap(JsonElement? convergence, int? maxCycles = 10) => new(
        Id: Guid.NewGuid(), LoopId: Guid.NewGuid(), Version: 1,
        CycleConfig: new CycleConfig(MaxCycles: maxCycles, Convergence: convergence));

    private static JsonElement Conv(string metric, double threshold, int window)
    {
        var json = $"{{\"metric\":\"{metric}\",\"threshold\":{threshold},\"window\":{window}}}";
        return JsonDocument.Parse(json).RootElement;
    }

    private static IReadOnlyDictionary<string, IConvergenceMetric> Metrics(double currentValue = 0.0) =>
        new Dictionary<string, IConvergenceMetric>
        {
            [MetricName] = new ConstantMetric(currentValue),
        };

    private static CycleResult OkCycle() =>
        new(CycleStatus.Ok, null, CycleNumber: 0);

    [Fact]
    public void Inner_StopLoop_IsForwardedUnchanged()
    {
        var inner = new StubTerminator(new StopLoop(CycleStatus.Ok, "max_cycles_reached"));
        var term = new ConvergenceTerminator(inner, Metrics(), Array.Empty<double>());

        var outcome = term.Decide(OkCycle(), Snap(Conv(MetricName, 1, 2)));

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Ok, stop.FinalStatus);
        Assert.Equal("max_cycles_reached", stop.Reason);
    }

    [Fact]
    public void Inner_StopLoop_Failed_IsForwardedUnchanged()
    {
        var inner = new StubTerminator(new StopLoop(CycleStatus.Failed, "node blew up"));
        var term = new ConvergenceTerminator(inner, Metrics(), Array.Empty<double>());

        var outcome = term.Decide(OkCycle(), Snap(Conv(MetricName, 1, 2)));

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Failed, stop.FinalStatus);
        Assert.Equal("node blew up", stop.Reason);
    }

    [Fact]
    public void ConvergenceNull_ForwardsInnerContinueAsNew()
    {
        var inner = new StubTerminator(new ContinueAsNew(1));
        var term = new ConvergenceTerminator(inner, Metrics(), Array.Empty<double>());

        var outcome = term.Decide(OkCycle(), Snap(convergence: null));

        var cont = Assert.IsType<ContinueAsNew>(outcome);
        Assert.Equal(1, cont.NextCycleNumber);
    }

    [Fact]
    public void HistoryShorterThanWindow_ForwardsContinueAsNew()
    {
        var inner = new StubTerminator(new ContinueAsNew(1));
        var term = new ConvergenceTerminator(inner, Metrics(), prior: new double[] { 0.0 });

        var outcome = term.Decide(OkCycle(), Snap(Conv(MetricName, 1, 3)));

        Assert.IsType<ContinueAsNew>(outcome);
    }

    [Fact]
    public void WindowFull_AllBelowThreshold_StopsConverged()
    {
        var inner = new StubTerminator(new ContinueAsNew(2));
        var term = new ConvergenceTerminator(inner, Metrics(), prior: new double[] { 0.0 });

        var outcome = term.Decide(OkCycle(), Snap(Conv(MetricName, 1, 2)));

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal(CycleStatus.Ok, stop.FinalStatus);
        Assert.Equal($"converged:{MetricName}", stop.Reason);
    }

    [Fact]
    public void WindowFull_OneAtOrAboveThreshold_ForwardsContinueAsNew()
    {
        var inner = new StubTerminator(new ContinueAsNew(2));
        var term = new ConvergenceTerminator(inner, Metrics(), prior: new double[] { 1.0 });

        var outcome = term.Decide(OkCycle(), Snap(Conv(MetricName, 1, 2)));

        Assert.IsType<ContinueAsNew>(outcome);
    }

    [Fact]
    public void HistoryLongerThanWindow_TruncatesAndStillStops()
    {
        var inner = new StubTerminator(new ContinueAsNew(2));
        var term = new ConvergenceTerminator(inner, Metrics(), prior: new double[] { 5.0, 5.0, 0.0 });

        var outcome = term.Decide(OkCycle(), Snap(Conv(MetricName, 1, 2)));

        var stop = Assert.IsType<StopLoop>(outcome);
        Assert.Equal($"converged:{MetricName}", stop.Reason);
    }

    [Fact]
    public void UnknownMetric_Throws()
    {
        var inner = new StubTerminator(new ContinueAsNew(1));
        var term = new ConvergenceTerminator(inner, Metrics(), Array.Empty<double>());

        var ex = Assert.Throws<InvalidOperationException>(() =>
            term.Decide(OkCycle(), Snap(Conv("not_a_real_metric", 1, 2))));

        Assert.Contains("not_a_real_metric", ex.Message);
    }

    private sealed class ConstantMetric(double value) : IConvergenceMetric
    {
        public double Compute(CycleResult cycleResult, ProjectLoopSnapshot snapshot) => value;
    }

    private sealed class StubTerminator(CycleTerminationOutcome outcome) : ICycleTerminator
    {
        public CycleTerminationOutcome Decide(CycleResult cycleResult, ProjectLoopSnapshot snapshot) => outcome;
    }
}
