using System.Text.Json;
using FactoryOrchestrator.Core.Loops.Plugs;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit.Loops.Plugs;

public class ConvergenceConfigTests
{
    [Fact]
    public void Parse_WellFormed_ReturnsValues()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"metric":"no_new_work","threshold":0.01,"window":3}""");

        ConvergenceConfig.Parse(json, out var metric, out var threshold, out var window);

        Assert.Equal("no_new_work", metric);
        Assert.Equal(0.01, threshold);
        Assert.Equal(3, window);
    }

    [Fact]
    public void Parse_MissingMetric_Throws()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"threshold":0.01,"window":3}""");

        var ex = Assert.Throws<InvalidOperationException>(() =>
            ConvergenceConfig.Parse(json, out _, out _, out _));
        Assert.Contains("metric", ex.Message);
    }

    [Fact]
    public void Parse_NullMetric_Throws()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"metric":null,"threshold":0.01,"window":3}""");

        var ex = Assert.Throws<InvalidOperationException>(() =>
            ConvergenceConfig.Parse(json, out _, out _, out _));
        Assert.Contains("metric", ex.Message);
    }

    [Fact]
    public void Parse_MissingThreshold_Throws()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"metric":"no_new_work","window":3}""");

        Assert.Throws<InvalidOperationException>(() =>
            ConvergenceConfig.Parse(json, out _, out _, out _));
    }

    [Fact]
    public void Parse_MissingWindow_Throws()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"metric":"no_new_work","threshold":0.01}""");

        Assert.Throws<InvalidOperationException>(() =>
            ConvergenceConfig.Parse(json, out _, out _, out _));
    }

    [Fact]
    public void Parse_WindowFractional_Throws()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"metric":"no_new_work","threshold":0.01,"window":3.5}""");

        var ex = Assert.Throws<InvalidOperationException>(() =>
            ConvergenceConfig.Parse(json, out _, out _, out _));
        Assert.Contains("convergence.window", ex.Message);
        Assert.Contains("must be an int", ex.Message);
    }

    [Fact]
    public void Parse_NonStringMetric_Throws()
    {
        var json = JsonSerializer.Deserialize<JsonElement>(
            """{"metric":5,"threshold":0.01,"window":3}""");

        var ex = Assert.Throws<InvalidOperationException>(() =>
            ConvergenceConfig.Parse(json, out _, out _, out _));
        Assert.Contains("convergence.metric", ex.Message);
        Assert.Contains("must be a string", ex.Message);
    }
}
