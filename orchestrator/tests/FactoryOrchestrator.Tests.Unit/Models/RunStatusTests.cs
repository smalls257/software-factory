using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Models;

public class RunStatusTests
{
    [Fact]
    public void WaitingGate_value_exists() =>
        Assert.True(Enum.IsDefined(typeof(RunStatus), "WaitingGate"));

    [Fact]
    public void WaitingGate_parses_case_insensitively()
    {
        Assert.True(Enum.TryParse<RunStatus>("waitinggate", ignoreCase: true, out var s));
        Assert.Equal(RunStatus.WaitingGate, s);
    }
}
