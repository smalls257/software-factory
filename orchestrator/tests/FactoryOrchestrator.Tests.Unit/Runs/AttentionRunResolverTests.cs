using FactoryOrchestrator.Application.Runs;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class AttentionRunResolverTests
{
    [Fact]
    public void ValidRunId_IsAccepted()
    {
        var id = Guid.NewGuid();
        Assert.Equal(id, AttentionRunResolver.Resolve(id.ToString()).RunId);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("not-a-guid")]
    [InlineData("00000000-0000-0000-0000-000000000000")]
    public void MissingOrInvalidRunId_IsRejectedNotDefaultedToEmptyGuid(string? raw)
    {
        var target = AttentionRunResolver.Resolve(raw);
        Assert.Null(target.RunId);
        Assert.Contains("run_id", target.Error);
    }
}
