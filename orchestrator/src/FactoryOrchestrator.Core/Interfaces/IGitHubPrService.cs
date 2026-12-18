namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Abstracts the GitHub PR interactions needed by Application-layer webhook handlers.
/// Implemented by GitHubService in the Api layer.
/// </summary>
public interface IGitHubPrService
{
    Task PostPrCommentAsync(string repo, int prNumber, string body, CancellationToken ct = default);
    Task<IReadOnlyList<PrReviewComment>> GetPrReviewCommentsAsync(string repo, int prNumber, CancellationToken ct = default);

    /// <summary>
    /// Fetches the title, head branch, and diff stats GitHub itself computed for
    /// the PR — the authoritative counts, not a value the factory recomputed and
    /// risked drifting from what's actually on the branch. Throws on failure so
    /// callers can distinguish "measured: zero" from "never looked".
    /// </summary>
    Task<PrSummary> GetPullRequestSummaryAsync(string repo, int prNumber, CancellationToken ct = default);
}

public record PrReviewComment(string Path, int Line, string Body, string AuthorAssociation = "");
public record PrSummary(string Title, string Branch, int Additions, int Deletions, int ChangedFiles);
