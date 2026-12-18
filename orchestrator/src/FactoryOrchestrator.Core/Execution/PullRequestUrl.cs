using System.Text.RegularExpressions;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>A GitHub pull request named by its web URL: owner/name plus number.</summary>
public sealed record PullRequestRef(string Repo, int Number)
{
    private static readonly Regex Shape = new(
        @"^https?://[^/]+/(?<repo>[^/]+/[^/]+)/pull/(?<number>[0-9]+)(?:[/?#].*)?$", RegexOptions.Compiled);

    public static bool TryParse(string? url, out PullRequestRef parsed)
    {
        var match = url is null ? Match.Empty : Shape.Match(url);
        parsed = match.Success ? new PullRequestRef(match.Groups["repo"].Value, int.Parse(match.Groups["number"].Value)) : null!;
        return match.Success;
    }
}
