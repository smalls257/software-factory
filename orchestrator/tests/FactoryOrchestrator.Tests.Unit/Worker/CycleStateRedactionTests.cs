using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class CycleStateRedactionTests
{
    [Fact]
    public void RemovesProviderEnv_AndKeepsTheRest()
    {
        var redacted = CycleStateRedaction.WithoutProviderEnv("""{"provider_env":{"K":"v"},"keep":1}""");

        Assert.Equal("""{"keep":1}""", redacted);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("[1]")]
    [InlineData("""{"keep":1}""")]
    public void LeavesOtherShapesUntouched(string? json) =>
        Assert.Equal(json, CycleStateRedaction.WithoutProviderEnv(json));
}
