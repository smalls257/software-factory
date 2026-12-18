using FactoryOrchestrator.Infrastructure.Persistence;

namespace FactoryOrchestrator.Tests.Unit.Analytics;

public class AgentStepStatsAggregatorTests
{
    private static StepGroupRow Row(string node, string status, string? by, bool firing, int n) =>
        new(node, status, by, firing, n);

    [Fact]
    public void LoopAgentRunByAHumanSubmittedTask_CountsAsManualCompletedAndFailed()
    {
        var stats = AgentStepStatsAggregator.Aggregate([
            Row("coder", "completed", "human", false, 16),
            Row("coder", "failed", "human", false, 1),
        ]);
        var coder = Assert.Single(stats);
        Assert.Equal(("coder", 17, 0, 17, 0, 16, 1),
            (coder.AgentName, coder.TotalInvocations, coder.AutonomousInvocations,
             coder.ManualInvocations, coder.UnknownInvocations, coder.StepsCompleted, coder.StepsFailed));
    }

    [Theory]
    [InlineData("human", false, InvocationOrigin.Manual)]
    [InlineData("human", true, InvocationOrigin.Autonomous)]
    [InlineData("architect", false, InvocationOrigin.Autonomous)]
    [InlineData(null, false, InvocationOrigin.Unknown)]
    [InlineData("  ", false, InvocationOrigin.Unknown)]
    public void OriginOf_NeverFoldsUnknownIntoManual(string? by, bool firing, InvocationOrigin expected) =>
        Assert.Equal(expected, AgentStepStatsAggregator.OriginOf(by, firing));

    [Fact]
    public void UnknownOriginIsReportedSeparately()
    {
        var stats = AgentStepStatsAggregator.Aggregate([Row("reviewer", "completed", null, false, 3)]);
        Assert.Equal(3, stats[0].UnknownInvocations);
        Assert.Equal(0, stats[0].ManualInvocations);
    }

    [Fact]
    public void BusiestAgentsComeFirst()
    {
        var stats = AgentStepStatsAggregator.Aggregate([
            Row("a", "completed", "human", false, 1), Row("b", "completed", "human", false, 5)]);
        Assert.Equal(["b", "a"], stats.Select(s => s.AgentName));
    }
}
