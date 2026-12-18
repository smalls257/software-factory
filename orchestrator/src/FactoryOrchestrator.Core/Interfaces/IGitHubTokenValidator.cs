namespace FactoryOrchestrator.Core.Interfaces;

public enum GitHubTokenOutcome { Valid, Rejected, Unreachable }

/// <summary>What GitHub said about a token. <see cref="Problem"/> is the operator-facing reason, empty when valid.</summary>
public sealed record GitHubTokenCheck(GitHubTokenOutcome Outcome, string Login, string Problem)
{
    public static GitHubTokenCheck Valid(string login) => new(GitHubTokenOutcome.Valid, login, "");

    public static GitHubTokenCheck Unreachable(string detail) =>
        new(GitHubTokenOutcome.Unreachable, "", $"could not reach GitHub to check the token: {detail}");

    public static GitHubTokenCheck Rejected(int status) => new(GitHubTokenOutcome.Rejected, "", status switch
    {
        401 => "the token was rejected by GitHub: expired or revoked",
        _ => $"GitHub refused the token (GET /user returned {status})",
    });
}

/// <summary>
/// Asks GitHub whether a token still works. A seam so the settings switch and the registry credential
/// can be tested without a network, and so a dead token is refused before a worker clones with it.
/// </summary>
public interface IGitHubTokenValidator
{
    Task<GitHubTokenCheck> CheckAsync(string token, CancellationToken ct = default);
}

/// <summary>A token GitHub rejected was about to be handed out; carries GitHub's verdict as the message.</summary>
public sealed class GitHubTokenRejectedException(string problem) : InvalidOperationException(problem);
