using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Returns a fixed two-issue list so JiraIssuesController tests run without a
/// live Jira tenant. PROJ-1 and PROJ-2 cover the brief-status join scenarios.
///
/// AddCommentAsync calls are recorded so webhook tests can assert the brief
/// comment was posted without a live Jira tenant.
/// </summary>
public sealed class FakeJiraClient : IJiraClient
{
    private readonly List<(string IssueKey, string Body)> _comments = [];

    /// <summary>Snapshot of all AddCommentAsync calls recorded since last <see cref="ClearComments"/>.</summary>
    public IReadOnlyList<(string IssueKey, string Body)> RecordedComments => _comments;

    public void ClearComments() => _comments.Clear();

    public Task<string> CreateIssueAsync(string projectKey, string summary,
        string description, string issueType, string? epicKey = null,
        CancellationToken ct = default) =>
        Task.FromResult($"{projectKey}-99");

    public Task AddCommentAsync(string issueKey, string body,
        CancellationToken ct = default)
    {
        _comments.Add((issueKey, body));
        return Task.CompletedTask;
    }

    public Task LinkPrAsync(string issueKey, string prUrl,
        CancellationToken ct = default) =>
        Task.CompletedTask;

    public Task<JiraIssue> GetIssueAsync(string issueKey,
        CancellationToken ct = default) =>
        Task.FromResult(new JiraIssue(
            Key: issueKey,
            Summary: "Issue one",
            Description: "",
            Status: "To Do",
            IssueType: "Story",
            EpicKey: null,
            Labels: []));

    public Task<IReadOnlyList<JiraIssue>> SearchProjectIssuesAsync(string projectKey,
        CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<JiraIssue>>(
        [
            new JiraIssue($"{projectKey}-1", "Issue one", "", "To Do", "Story", null, []),
            new JiraIssue($"{projectKey}-2", "Issue two", "", "To Do", "Story", null, []),
        ]);

    public Task<IReadOnlyList<JiraIssue>> SearchIssuesAsync(string jql,
        CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<JiraIssue>>([]);
}
