namespace FactoryOrchestrator.Core.Models;

public class JiraIntakeFilter
{
    public List<string> IssueTypes { get; set; } = [];
    public List<string> Statuses { get; set; } = [];
    public List<string> IncludeLabels { get; set; } = [];
    public List<string> ExcludeLabels { get; set; } = [];
    public string? ParentEpic { get; set; }
    public string IntakeMode { get; set; } = "manual_queue";
}
