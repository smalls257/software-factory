using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class AttachmentEventTests
{
    [Fact]
    public void SuppliedFields_AreDerivedFromTheEventRecord()
    {
        Assert.Equal(new HashSet<string> { "repo", "branch", "commit_sha" }, new FiringSpec.BranchMerge("main").SuppliedFields);
        Assert.Contains("issue_key", new FiringSpec.JiraTransition("ABC", null).SuppliedFields);
        Assert.Empty(new FiringSpec.Manual().SuppliedFields);
    }

    [Fact]
    public void Fields_UseTheSameNamesAsSuppliedFields()
    {
        var evt = new BranchMergeEvent("me/app", "main", "abc123");
        Assert.Equal(new FiringSpec.BranchMerge("main").SuppliedFields, evt.Fields().Keys.ToHashSet());
        Assert.Equal("abc123", evt.Fields()["commit_sha"]);
    }

    [Fact]
    public void BranchMerge_MatchesRepoCaseInsensitivelyAndBranchExactly()
    {
        var spec = new FiringSpec.BranchMerge("main");
        Assert.True(spec.Matches(new BranchMergeEvent("Me/App", "main", "s"), "me/app"));
        Assert.False(spec.Matches(new BranchMergeEvent("me/app", "dev", "s"), "me/app"));
        Assert.False(spec.Matches(new BranchMergeEvent("other/app", "main", "s"), "me/app"));
    }

    [Fact]
    public void JiraTransition_WithNoTargetStatus_MatchesAnyTransitionInTheProject()
    {
        var evt = new JiraTransitionEvent("ABC", "ABC-1", "To Do", "Ready", "Fix login");
        Assert.True(new FiringSpec.JiraTransition("ABC", null).Matches(evt, "me/app"));
        Assert.True(new FiringSpec.JiraTransition("ABC", "ready").Matches(evt, "me/app"));
        Assert.False(new FiringSpec.JiraTransition("ABC", "Done").Matches(evt, "me/app"));
        Assert.False(new FiringSpec.JiraTransition("XYZ", null).Matches(evt, "me/app"));
    }

    [Fact]
    public void Resolve_SubstitutesEventFieldsAndKeepsLiterals()
    {
        var bindings = new Dictionary<string, TriggerBinding>
        {
            ["sha"] = new TriggerBinding.FromEvent("commit_sha"),
            ["stack"] = new TriggerBinding.Literal(System.Text.Json.JsonSerializer.SerializeToElement("dotnet")),
        };
        var resolved = TriggerBindings.Resolve(bindings, new Dictionary<string, string> { ["commit_sha"] = "abc" });
        Assert.Equal("abc", resolved["sha"]);
        Assert.Equal("dotnet", ((System.Text.Json.JsonElement)resolved["stack"]!).GetString());
    }

    [Fact]
    public void ExactLoopRef_RefusesABareNameOrNonIntegerVersion()
    {
        Assert.True(ExactLoopRef.TryParse("sf-acceptance@4", out var parsed));
        Assert.Equal(new ExactLoopRef("sf-acceptance", 4), parsed);
        Assert.False(ExactLoopRef.TryParse("sf-acceptance", out _));
        Assert.False(ExactLoopRef.TryParse("sf-acceptance@latest", out _));
    }

    [Theory]
    [InlineData("x@99999999999")]
    [InlineData("x@\u0664")]
    [InlineData("x@4\n")]
    public void ExactLoopRef_MalformedVersion_ReturnsFalseWithoutThrowing(string raw)
    {
        Assert.False(ExactLoopRef.TryParse(raw, out _));
    }
}
