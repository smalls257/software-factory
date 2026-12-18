using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.GitHub;

/// <summary>
/// Default <see cref="IGitHubAppTokenProvider"/>. Supports explicit GitHub App mode
/// (RS256 JWT exchanged for a cached installation token), PAT mode (<c>GITHUB_TOKEN</c> or
/// <c>GH_TOKEN</c>), or auto mode (prefers App when full App credentials exist, otherwise falls
/// back to a valid PAT). Mode and credentials come from the environment only: a runtime override
/// stored in the database was plaintext custody and swapped identity under running work.
/// </summary>
public sealed class GitHubAppTokenProvider : IGitHubAppTokenProvider, IDisposable
{
    private static readonly TimeSpan RefreshSkew = TimeSpan.FromSeconds(60);

    private readonly HttpClient _http;
    private readonly ILogger<GitHubAppTokenProvider> _logger;
    private readonly Func<string, string?> _getEnv;
    private readonly SemaphoreSlim _refreshLock = new(1, 1);
    private readonly object _stateLock = new();
    private string? _cachedToken;
    private DateTimeOffset _expiresAt;

    public GitHubAppTokenProvider(HttpClient http, ILogger<GitHubAppTokenProvider> logger)
        : this(http, logger, Environment.GetEnvironmentVariable)
    {
    }

    internal GitHubAppTokenProvider(HttpClient http, ILogger<GitHubAppTokenProvider> logger, Func<string, string?> getEnv)
    {
        _http = http;
        _logger = logger;
        _getEnv = getEnv;
    }

    public string ActiveAuthMode => GetAuthMode();

    public string ConfiguredAuthMode =>
        ConfiguredModeFromEnv() is ("auto" or "pat" or "app") and var valid ? valid : "auto";

    public bool HasEnvPat => GitHubTokenHelpers.TryResolveEnvPat(_getEnv, out _);

    public bool HasAppCredentials => GitHubTokenHelpers.HasAppCredentials(_getEnv);

    public string? ResolvePatToken() => TryResolvePatToken(out var token) ? token : null;

    public string GetAuthMode() =>
        ConfiguredModeFromEnv() switch
        {
            "pat" => TryResolvePatToken(out _) ? "pat" : "unconfigured",
            "app" => HasAppCredentials ? "app" : "unconfigured",
            "auto" => ResolveAutoAuthMode(),
            _ => "unconfigured",
        };

    public async Task<string> GetInstallationTokenAsync(CancellationToken ct = default)
    {
        var configuredMode = ConfiguredModeFromEnv();
        return configuredMode switch
        {
            "pat" => RequirePatToken(),
            "app" => await GetAppTokenAsync(ct),
            "auto" => await GetAutoTokenAsync(ct),
            _ => throw new InvalidOperationException(
                $"Unsupported GITHUB_AUTH_MODE '{configuredMode}'. Expected 'app', 'pat', or 'auto'."),
        };
    }

    private string ConfiguredModeFromEnv() =>
        GitHubTokenHelpers.NormalizeAuthMode(_getEnv("GITHUB_AUTH_MODE"));

    private string ResolveAutoAuthMode()
    {
        if (HasAppCredentials) return "app";
        return TryResolvePatToken(out _) ? "pat" : "unconfigured";
    }

    private async Task<string> GetAutoTokenAsync(CancellationToken ct)
    {
        if (HasAppCredentials) return await GetAppTokenAsync(ct);
        if (TryResolvePatToken(out var pat)) return pat;
        return await GetAppTokenAsync(ct);
    }

    private bool TryResolvePatToken(out string token) =>
        GitHubTokenHelpers.TryResolveEnvPat(_getEnv, out token);

    private string RequirePatToken() =>
        TryResolvePatToken(out var token)
            ? token
            : throw new InvalidOperationException("GitHub PAT not configured: GITHUB_TOKEN or GH_TOKEN required");

    private async Task<string> GetAppTokenAsync(CancellationToken ct)
    {
        if (TryGetCachedToken(out var cached)) return cached;
        await _refreshLock.WaitAsync(ct);
        try { return await RefreshUnderLockAsync(ct); }
        finally { _refreshLock.Release(); }
    }

    private async Task<string> RefreshUnderLockAsync(CancellationToken ct)
    {
        if (TryGetCachedToken(out var cached)) return cached;
        var (token, expiresAt) = await GitHubTokenHelpers.MintInstallationTokenAsync(_http, _logger, _getEnv, ct);
        StoreCachedToken(token, expiresAt);
        _logger.LogInformation("Minted GitHub App installation token; expires {ExpiresAt:o}", expiresAt);
        return token;
    }

    private bool TryGetCachedToken(out string token)
    {
        lock (_stateLock)
        {
            var fresh = _cachedToken is not null && DateTimeOffset.UtcNow + RefreshSkew < _expiresAt;
            token = fresh ? _cachedToken! : "";
            return fresh;
        }
    }

    private void StoreCachedToken(string token, DateTimeOffset expiresAt)
    {
        lock (_stateLock)
        {
            _cachedToken = token;
            _expiresAt = expiresAt;
        }
    }

    public void Dispose() => _refreshLock.Dispose();
}
