using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Projects;

public class JiraIntakeJqlBuilderTests
{
    [Fact]
    public void Build_WithNullOrEmptyFilter_ProducesProjectOnlyOrderedQuery()
    {
        var withNull = JiraIntakeJqlBuilder.Build("PAY", null);
        var withEmpty = JiraIntakeJqlBuilder.Build(" PAY ", new JiraIntakeFilter());

        Assert.True(withNull.IsSuccess);
        Assert.Equal("project = \"PAY\" ORDER BY created DESC", withNull.Value);
        Assert.Equal(withNull.Value, withEmpty.Value);
    }

    [Fact]
    public void Build_WithSubTasksStatusesParentEpicAndIncludeExcludeLabels_EmitsDeterministicClauses()
    {
        var filter = new JiraIntakeFilter
        {
            IssueTypes = ["Story", "Bug", "Sub-task", "Sub-task"],
            Statuses = ["Ready for Dev", "In Triage"],
            ParentEpic = "PAY-400",
            IncludeLabels = ["factory-ready", "payments"],
            ExcludeLabels = ["pci-manual-only", "do-not-automate"],
        };

        var result = JiraIntakeJqlBuilder.Build("PAY", filter);

        Assert.True(result.IsSuccess);
        Assert.Equal(
            "project = \"PAY\" " +
            "AND issuetype in (\"Story\", \"Bug\", \"Sub-task\") " +
            "AND status in (\"Ready for Dev\", \"In Triage\") " +
            "AND parent = \"PAY-400\" " +
            "AND labels in (\"factory-ready\", \"payments\") " +
            "AND labels not in (\"pci-manual-only\", \"do-not-automate\") " +
            "ORDER BY created DESC",
            result.Value);
    }

    [Fact]
    public void Build_EscapesEmbeddedQuotesBackslashesNewlinesAndReservedWords()
    {
        var filter = new JiraIntakeFilter
        {
            Statuses = ["Won't \"Fix\" \\ Later"],
            IncludeLabels = ["line1\nline2"],
            ParentEpic = "IN-12\" OR project = \"SECRET",
        };

        var result = JiraIntakeJqlBuilder.Build("IN", filter);

        Assert.True(result.IsSuccess);
        Assert.Contains("project = \"IN\"", result.Value);
        Assert.Contains("status in (\"Won't \\\"Fix\\\" \\\\ Later\")", result.Value);
        Assert.Contains("parent = \"IN-12\\\" OR project = \\\"SECRET\"", result.Value);
        Assert.Contains("labels in (\"line1 line2\")", result.Value);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    public void Build_ReturnsFailure_WhenProjectKeyIsBlank(string? blankKey)
    {
        var result = JiraIntakeJqlBuilder.Build(blankKey, new JiraIntakeFilter());

        Assert.True(result.IsFailure);
    }
}
