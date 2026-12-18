using System.Text.Json;
using FactoryOrchestrator.Core.Loops;

namespace FactoryOrchestrator.Tests.Unit.Loops;

public class DeclaredOutputsCarryTests
{
    [Fact]
    public void CarriesOnlyDeclaredNames()
    {
        var outputs = new Dictionary<string, object?> { ["branch"] = "f/x", ["repo"] = "acme/app" };

        var carry = DeclaredOutputsCarry.Merge(new Dictionary<string, object?>(), outputs, ["branch"]);

        Assert.Equal(new[] { "branch" }, carry.Keys);
    }

    [Fact]
    public void APriorValueSurvivesACycleThatDidNotSetIt()
    {
        // Absent is not null: a cycle that never touched pr_url must not clear
        // the value the previous cycle carried.
        var prior = new Dictionary<string, object?> { ["pr_url"] = "http://pr/1" };
        var outputs = new Dictionary<string, object?> { ["branch"] = "f/x" };

        var carry = DeclaredOutputsCarry.Merge(prior, outputs, ["branch", "pr_url"]);

        Assert.Equal("http://pr/1", carry["pr_url"]);
        Assert.Equal("f/x", carry["branch"]);
    }

    [Fact]
    public void ANewValueOverwritesThePriorOne()
    {
        var prior = new Dictionary<string, object?> { ["branch"] = "f/old" };
        var outputs = new Dictionary<string, object?> { ["branch"] = "f/new" };

        var carry = DeclaredOutputsCarry.Merge(prior, outputs, ["branch"]);

        Assert.Equal("f/new", carry["branch"]);
    }

    [Fact]
    public void JsonElementValuesAreUnboxedToPrimitives()
    {
        // Temporal's default converter deserializes object? as JsonElement;
        // left boxed, `carry["branch"] as string` is null at every consumer.
        var outputs = new Dictionary<string, object?>
        {
            ["branch"] = JsonSerializer.Deserialize<JsonElement>("\"f/x\""),
        };

        var carry = DeclaredOutputsCarry.Merge(new Dictionary<string, object?>(), outputs, ["branch"]);

        Assert.Equal("f/x", carry["branch"]);
    }

    [Fact]
    public void NoDeclaredNamesMeansNothingCrossesTheBoundary()
    {
        var outputs = new Dictionary<string, object?> { ["branch"] = "f/x" };

        var carry = DeclaredOutputsCarry.Merge(new Dictionary<string, object?>(), outputs, []);

        Assert.Empty(carry);
    }
}
