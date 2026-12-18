namespace FactoryOrchestrator.Core.Models;

/// <summary>
/// Derives a clone URL from an owner/name slug when the caller didn't provide one.
/// HTTPS form, not SSH: factory/docker/entrypoint.sh substitutes a GITHUB_TOKEN
/// into https://-prefixed URLs to authenticate the clone, and the sandbox image
/// has no ssh client. SSH URLs would silently fail at clone time.
/// Returning null on a malformed slug keeps the failure visible — callers must
/// reject empty results rather than fabricate URLs from garbage.
/// </summary>
public static class RepoUrlResolver
{
    public static string? DeriveFromSlug(string? slug)
    {
        if (string.IsNullOrWhiteSpace(slug)) return null;
        var parts = slug.Trim().Split('/');
        if (parts.Length != 2) return null;
        if (string.IsNullOrWhiteSpace(parts[0]) || string.IsNullOrWhiteSpace(parts[1])) return null;
        return $"https://github.com/{parts[0]}/{parts[1]}.git";
    }
}
