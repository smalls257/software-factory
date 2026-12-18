using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Replaces the real GitHubService in tests so PR comment posts and line-comment
/// lookups never hit api.github.com. Records every call for assertion.
/// </summary>
public sealed class FakeGitHubPrService : IGitHubPrService
{
    private readonly List<PostedComment> _posted = new();
    private readonly Dictionary<(string Repo, int PrNumber), IReadOnlyList<PrReviewComment>> _comments = new();
    private readonly Dictionary<(string Repo, int PrNumber), PrSummary> _summaries = new();
    private readonly HashSet<(string Repo, int PrNumber)> _failingSummaries = new();

    public IReadOnlyList<PostedComment> Posted => _posted;

    public void SeedLineComments(string repo, int prNumber, IReadOnlyList<PrReviewComment> comments) =>
        _comments[(repo, prNumber)] = comments;

    public void SeedPrSummary(string repo, int prNumber, PrSummary summary) =>
        _summaries[(repo, prNumber)] = summary;

    /// <summary>Simulates a GitHub API failure (rate limit, outage, deleted PR) for this PR.</summary>
    public void SeedPrSummaryFailure(string repo, int prNumber) =>
        _failingSummaries.Add((repo, prNumber));

    public Task<PrSummary> GetPullRequestSummaryAsync(string repo, int prNumber, CancellationToken ct = default)
    {
        if (_failingSummaries.Contains((repo, prNumber)))
            throw new HttpRequestException($"simulated GitHub failure for {repo}#{prNumber}");
        if (_summaries.TryGetValue((repo, prNumber), out var summary))
            return Task.FromResult(summary);
        throw new HttpRequestException($"no seeded PR summary for {repo}#{prNumber}");
    }

    public Task PostPrCommentAsync(string repo, int prNumber, string body, CancellationToken ct = default)
    {
        _posted.Add(new PostedComment(repo, prNumber, body));
        return Task.CompletedTask;
    }

    public Task<IReadOnlyList<PrReviewComment>> GetPrReviewCommentsAsync(
        string repo, int prNumber, CancellationToken ct = default)
    {
        var result = _comments.TryGetValue((repo, prNumber), out var c)
            ? c
            : Array.Empty<PrReviewComment>();
        return Task.FromResult(result);
    }
}

public record PostedComment(string Repo, int PrNumber, string Body);
