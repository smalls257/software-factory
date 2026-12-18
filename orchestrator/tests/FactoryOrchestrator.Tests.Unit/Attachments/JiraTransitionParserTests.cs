using System.Text.Json;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class JiraTransitionParserTests
{
    private static JsonElement Payload(string changelogItems) => JsonDocument.Parse($$$$"""
        {"webhookEvent":"jira:issue_updated","timestamp":1728500000000,
         "issue":{"id":"10001","key":"ABC-7","fields":{"summary":"Fix login","project":{"key":"ABC"}}},
         "changelog":{"items":[{{{{changelogItems}}}}]}}
        """).RootElement;

    [Fact]
    public void StatusChange_BecomesATransitionEvent()
    {
        var evt = JiraTransitionParser.TryParse(Payload("""{"field":"status","fromString":"To Do","toString":"Ready"}"""));
        Assert.Equal(new JiraTransitionEvent("ABC", "ABC-7", "To Do", "Ready", "Fix login"), evt);
    }

    [Fact]
    public void UpdateWithoutAStatusChange_IsNotATransition()
    {
        Assert.Null(JiraTransitionParser.TryParse(Payload("""{"field":"summary","fromString":"a","toString":"b"}""")));
    }

    [Fact]
    public void DedupeKey_IsIssueIdAndTimestamp()
    {
        Assert.Equal("jira:10001:1728500000000", JiraTransitionParser.DedupeKey(Payload("")));
    }

    private static JsonElement Raw(string json) => JsonDocument.Parse(json).RootElement;

    [Fact]
    public void MissingProjectField_IsNotATransitionAndSaysWhy()
    {
        var root = Raw("""{"timestamp":1,"issue":{"id":"1","key":"A-1","fields":{"summary":"s"}},"changelog":{"items":[{"field":"status","fromString":"a","toString":"b"}]}}""");
        Assert.Null(JiraTransitionParser.TryParse(root, out var problem));
        Assert.Contains("project", problem);
    }

    [Fact]
    public void MissingFromString_IsNotATransitionAndSaysWhy()
    {
        var root = Raw("""{"timestamp":1,"issue":{"id":"1","key":"A-1","fields":{"project":{"key":"A"}}},"changelog":{"items":[{"field":"status","toString":"b"}]}}""");
        Assert.Null(JiraTransitionParser.TryParse(root, out var problem));
        Assert.Contains("fromString", problem);
    }

    [Fact]
    public void NonArrayItems_IsNotATransition()
    {
        var root = Raw("""{"timestamp":1,"issue":{"id":"1"},"changelog":{"items":"oops"}}""");
        Assert.Null(JiraTransitionParser.TryParse(root));
    }

    [Fact]
    public void NonStringFieldName_DoesNotThrow()
    {
        var root = Raw("""{"changelog":{"items":[{"field":7},{"field":"status","fromString":"a","toString":"b"}]},"issue":{"id":"1","key":"A-1","fields":{"project":{"key":"A"}}}}""");
        Assert.NotNull(JiraTransitionParser.TryParse(root));
    }

    [Fact]
    public void NumericIssueId_StillMakesADedupeKey()
    {
        var root = Raw("""{"timestamp":5,"issue":{"id":10001}}""");
        Assert.Equal("jira:10001:5", JiraTransitionParser.DedupeKey(root));
    }

    [Fact]
    public void MissingIssueIdOrTimestamp_HasNoDedupeKeyRatherThanThrowing()
    {
        Assert.Null(JiraTransitionParser.DedupeKey(Raw("""{"timestamp":5,"issue":{}}""")));
        Assert.Null(JiraTransitionParser.DedupeKey(Raw("""{"issue":{"id":"1"}}""")));
    }
}
