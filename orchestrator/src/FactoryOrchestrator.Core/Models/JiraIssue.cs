namespace FactoryOrchestrator.Core.Models;

public record JiraIssue(
    string Key,
    string Summary,
    string Description,
    string Status,
    string IssueType,
    string? EpicKey,
    IReadOnlyList<string> Labels);
