using System.Text.Json;
using FactoryOrchestrator.Core.Models;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit.Models;

public class PhaseNameTests
{
    [Fact]
    public void Equality_IsValueBased()
    {
        Assert.Equal(new PhaseName("Intake"), new PhaseName("Intake"));
        Assert.NotEqual(new PhaseName("Intake"), new PhaseName("Architecture"));
    }

    [Fact]
    public void ImplicitStringConversion_ReturnsValue()
    {
        string asString = new PhaseName("Intake");
        Assert.Equal("Intake", asString);
    }

    [Fact]
    public void JsonRoundtrip_AsRawString()
    {
        var phase = new PhaseName("Intake");
        var json = JsonSerializer.Serialize(phase);
        Assert.Equal("\"Intake\"", json);

        var back = JsonSerializer.Deserialize<PhaseName>(json);
        Assert.Equal(phase, back);
    }

    [Fact]
    public void JsonDeserialize_NullValue_Throws()
    {
        Assert.Throws<JsonException>(() => JsonSerializer.Deserialize<PhaseName>("null"));
    }
}
