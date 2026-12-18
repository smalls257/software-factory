using System.Text.Json;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Composition;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class CycleCompletionPlannerTests
{
    private static PinClosure Closure(string? repeatConfig, params string[] outputs) => new(
        "coder", [], [], repeatConfig is null ? null : JsonDocument.Parse(repeatConfig).RootElement.Clone(), [.. outputs]);

    private static CycleCompleteRequest Finished(string outputs = "{}", CycleOutcome outcome = CycleOutcome.Ok, string? error = null) =>
        new(WorkerFixtures.Lease, outcome, error, null, "END", outputs, null, null, 0);

    private static CyclePlan Plan(PinClosure closure, int cycle, CycleCompleteRequest request,
        string carry = "{}", params double[] history) =>
        CycleCompletionPlanner.Plan(closure, cycle, request, carry, history);

    [Fact]
    public void WithoutARepeatConfig_TheLoopRunsOnceAndStopsCompleted()
    {
        var stop = Assert.IsType<CyclePlan.Stop>(Plan(Closure(null), 0, Finished()));

        Assert.Equal(RunStatus.Completed, stop.FinalStatus);
        Assert.Equal("completed", stop.TerminationReason);
        Assert.Equal("ok", stop.Record.Status);
    }

    [Fact]
    public void UnderTheCycleBudget_ContinuesWithTheDeclaredOutputsAsCarry()
    {
        var plan = Plan(Closure("""{"max_cycles":3}""", "score"), 0, Finished("""{"score":5,"scratch":"dropped"}"""));

        var next = Assert.IsType<CyclePlan.Continue>(plan);
        Assert.Equal(1, next.NextCycle);
        using var carry = JsonDocument.Parse(next.CarryJson);
        Assert.Equal(5, carry.RootElement.GetProperty("score").GetInt64());
        Assert.False(carry.RootElement.TryGetProperty("scratch", out _));
        Assert.Null(next.Record.TerminationReason);
    }

    [Fact]
    public void ACycleThatDidNotTouchADeclaredOutput_KeepsWhatThePreviousCycleCarried()
    {
        var plan = Plan(Closure("""{"max_cycles":3}""", "score"), 1, Finished("{}"), carry: """{"score":1}""");

        using var carry = JsonDocument.Parse(Assert.IsType<CyclePlan.Continue>(plan).CarryJson);
        Assert.Equal(1, carry.RootElement.GetProperty("score").GetInt64());
    }

    [Fact]
    public void AtTheCycleBudget_StopsCompletedWithTheBudgetAsTheReason()
    {
        var stop = Assert.IsType<CyclePlan.Stop>(Plan(Closure("""{"max_cycles":3}"""), 2, Finished()));

        Assert.Equal(RunStatus.Completed, stop.FinalStatus);
        Assert.Equal("max_cycles_reached", stop.TerminationReason);
    }

    [Fact]
    public void AFailedCycle_StopsTheRunFailed_KeepingTheSentenceOnTheErrorAndTheTokenOnTheReason()
    {
        var stop = Assert.IsType<CyclePlan.Stop>(
            Plan(Closure("""{"max_cycles":3}"""), 1, Finished(outcome: CycleOutcome.Failed, error: "node pr failed: 403")));

        Assert.Equal(RunStatus.Failed, stop.FinalStatus);
        Assert.Equal("node pr failed: 403", stop.RunError);
        Assert.Equal("cycle_failed", stop.TerminationReason);
        Assert.Equal("failed", stop.Record.Status);
        Assert.Equal("node pr failed: 403", stop.Record.Error);
    }

    [Fact]
    public void WhenTheMetricStaysUnderTheThresholdForTheWindow_StopsConvergedAndRecordsTheMeasurement()
    {
        var closure = Closure("""{"max_cycles":10,"convergence":{"metric":"delta","threshold":0.1,"window":2}}""", "delta");

        var stop = Assert.IsType<CyclePlan.Stop>(Plan(closure, 2, Finished("""{"delta":0.02}"""), history: [0.05]));

        Assert.Equal(RunStatus.Completed, stop.FinalStatus);
        Assert.Equal("converged:delta", stop.TerminationReason);
        Assert.Equal("delta", stop.Record.ConvergenceMetric);
        Assert.Equal(0.02, stop.Record.ConvergenceValue);
    }

    [Fact]
    public void WhenTheMetricIsStillMoving_ContinuesAndRecordsTheMeasurement()
    {
        var closure = Closure("""{"max_cycles":10,"convergence":{"metric":"delta","threshold":0.1,"window":2}}""", "delta");

        var next = Assert.IsType<CyclePlan.Continue>(Plan(closure, 1, Finished("""{"delta":0.9}"""), history: [0.05]));

        Assert.Equal(0.9, next.Record.ConvergenceValue);
    }

    [Fact]
    public void ADeclaredMetricTheCycleNeverProduced_FailsTheRunWithTheReason_InsteadOfThrowing()
    {
        var closure = Closure("""{"max_cycles":10,"convergence":{"metric":"delta","threshold":0.1,"window":2}}""", "delta");

        var stop = Assert.IsType<CyclePlan.Stop>(Plan(closure, 0, Finished("{}")));

        Assert.Equal(RunStatus.Failed, stop.FinalStatus);
        Assert.Contains("delta", stop.RunError);
        Assert.Equal("cycle_failed", stop.TerminationReason);
    }

    [Fact]
    public void AMalformedConvergenceConfig_FailsTheRun_InsteadOfThrowing()
    {
        var closure = Closure("""{"max_cycles":10,"convergence":{"metric":"delta"}}""", "delta");

        var stop = Assert.IsType<CyclePlan.Stop>(Plan(closure, 0, Finished("""{"delta":1}""")));

        Assert.Equal(RunStatus.Failed, stop.FinalStatus);
        Assert.Contains("convergence.threshold", stop.RunError);
    }
}
