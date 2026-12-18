using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface IJiraClient
{
    Task<string> CreateIssueAsync(string projectKey, string summary,
        string description, string issueType, string? epicKey = null,
        CancellationToken ct = default);
    Task AddCommentAsync(string issueKey, string body,
        CancellationToken ct = default);
    Task LinkPrAsync(string issueKey, string prUrl,
        CancellationToken ct = default);
    Task<JiraIssue> GetIssueAsync(string issueKey,
        CancellationToken ct = default);
    Task<IReadOnlyList<JiraIssue>> SearchProjectIssuesAsync(string projectKey,
        CancellationToken ct = default);
    Task<IReadOnlyList<JiraIssue>> SearchIssuesAsync(string jql,
        CancellationToken ct = default);
}
