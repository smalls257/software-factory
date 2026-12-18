using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class KeptSandboxTests
{
    private static readonly KeptSandbox Reported =
        new("octo-factory-abc123", new DateTimeOffset(2026, 12, 18, 14, 30, 0, TimeSpan.Zero));

    [Fact]
    public void ARunThatEndedFailed_KeepsTheReportedSandbox() =>
        Assert.Equal(Reported, KeptSandbox.ForRunEnd(RunStatus.Failed, Reported));

    [Theory]
    [InlineData(RunStatus.Completed)]
    [InlineData(RunStatus.Cancelled)]
    public void ARunThatDidNotFail_NeverKeepsASandbox(RunStatus status) =>
        Assert.Null(KeptSandbox.ForRunEnd(status, Reported));

    [Fact]
    public void ACompletedRun_NeverKeepsASandbox() =>
        Assert.Null(KeptSandbox.ForRunEnd(RunStatus.Completed, Reported));

    [Fact]
    public void ARunThatEndedFailed_WithNothingReported_KeepsNothing() =>
        Assert.Null(KeptSandbox.ForRunEnd(RunStatus.Failed, null));
}
