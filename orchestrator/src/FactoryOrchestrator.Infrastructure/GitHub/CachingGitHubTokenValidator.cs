using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.GitHub;

/// <summary>
/// Remembers a verdict briefly so a caller that checks the same token repeatedly does not
/// call GitHub each time. Unreachable is never remembered: an outage must not outlive itself.
/// Keys are hashes, so a token never sits in memory as a dictionary key.
/// </summary>
public sealed class CachingGitHubTokenValidator(IGitHubTokenValidator inner, TimeProvider clock) : IGitHubTokenValidator
{
    public static readonly TimeSpan VerdictLifetime = TimeSpan.FromSeconds(60);

    private readonly ConcurrentDictionary<string, (GitHubTokenCheck Check, DateTimeOffset Expires)> _verdicts = new();

    public async Task<GitHubTokenCheck> CheckAsync(string token, CancellationToken ct = default)
    {
        var key = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(token)));
        if (_verdicts.TryGetValue(key, out var known) && known.Expires > clock.GetUtcNow())
            return known.Check;
        var check = await inner.CheckAsync(token, ct);
        if (check.Outcome != GitHubTokenOutcome.Unreachable)
            _verdicts[key] = (check, clock.GetUtcNow() + VerdictLifetime);
        return check;
    }
}
