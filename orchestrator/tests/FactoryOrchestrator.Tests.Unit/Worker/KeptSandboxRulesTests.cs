using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public sealed class KeptSandboxRulesTests
{
    [Fact]
    public void TheMarker_IsTheWorkersKeptDisplayNameForThisRunAndExpiry()
    {
        var runId = Guid.Parse("0a1b2c3d-1111-2222-3333-444455556666");
        var expiry = new DateTimeOffset(2026, 12, 18, 14, 30, 5, TimeSpan.FromHours(2));

        Assert.Equal("kept-until-20261218T123005Z-0a1b2c3d", KeptSandboxRules.MarkerFor(runId, expiry));
    }
}
