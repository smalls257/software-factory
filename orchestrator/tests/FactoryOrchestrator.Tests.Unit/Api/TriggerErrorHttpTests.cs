using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Infrastructure.Persistence;

namespace FactoryOrchestrator.Tests.Unit.Api;

public class TriggerErrorHttpTests
{
    // A new TriggerError member without a mapping throws SwitchExpressionException here,
    // instead of becoming an anonymous 500 in production.
    [Fact]
    public void EveryTriggerError_MapsToAClientOrUnavailableStatus()
    {
        foreach (var error in Enum.GetValues<TriggerError>())
        {
            var status = TriggerErrorHttp.StatusFor(error);
            Assert.True(status is >= 400 and < 500 or 503, $"{error} maps to {status}");
        }
    }

    [Fact]
    public void UnsupportedLoopVersion_IsAnUnprocessableDraft() =>
        Assert.Equal(422, TriggerErrorHttp.StatusFor(TriggerError.LoopVersionUnsupported));

    [Fact]
    public void EveryTriggerError_HasADistinctSnakeCaseWireName()
    {
        var names = Enum.GetValues<TriggerError>().Select(TriggerWireNames.Of).ToList();
        Assert.Equal(names.Count, names.Distinct().Count());
        Assert.All(names, n => Assert.Matches("^[a-z]+(_[a-z]+)*$", n));
        Assert.Equal("missing_event_field", TriggerWireNames.Of(TriggerError.MissingEventField));
    }
}
