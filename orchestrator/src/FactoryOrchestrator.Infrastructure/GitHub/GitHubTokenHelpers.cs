using System.IdentityModel.Tokens.Jwt;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json.Serialization;
using Microsoft.Extensions.Logging;
using Microsoft.IdentityModel.Tokens;

namespace FactoryOrchestrator.Infrastructure.GitHub;

internal static class GitHubTokenHelpers
{
    private static readonly HashSet<string> PlaceholderTokens = new(StringComparer.OrdinalIgnoreCase)
    {
        "set-me", "placeholder", "changeme", "your-token", "your_token", "none",
    };

    private static readonly HashSet<string> PlaceholderAppIds = new(StringComparer.OrdinalIgnoreCase)
    {
        "placeholder", "changeme", "set-me", "your-app-id", "your_app_id", "app-id", "none",
    };

    public static string NormalizeAuthMode(string? raw) =>
        string.IsNullOrWhiteSpace(raw) ? "auto" : raw.Trim().ToLowerInvariant();

    public static bool IsSupportedAuthMode(string? mode) =>
        !string.IsNullOrWhiteSpace(mode)
        && mode.Trim().ToLowerInvariant() is "auto" or "pat" or "app";

    public static bool IsUnsetOrPlaceholderAppId(string? value)
    {
        if (string.IsNullOrWhiteSpace(value)) return true;
        var trimmed = value.Trim();
        return trimmed.All(c => c == '0')
            || (trimmed.StartsWith('<') && trimmed.EndsWith('>'))
            || PlaceholderAppIds.Contains(trimmed);
    }

    public static bool IsValidPat(string? value)
    {
        if (string.IsNullOrWhiteSpace(value)) return false;
        var trimmed = value.Trim();
        if (PlaceholderTokens.Contains(trimmed)) return false;
        if (trimmed.StartsWith('<') && trimmed.EndsWith('>')) return false;
        return !IsMaskedGhpPlaceholder(trimmed);
    }

    public static bool HasPrivateKeyConfigured(string? inlineKey, string? keyPath) =>
        !string.IsNullOrWhiteSpace(inlineKey)
        || (!string.IsNullOrWhiteSpace(keyPath) && File.Exists(keyPath.Trim()));

    public static bool HasAppCredentials(Func<string, string?> getEnv) =>
        !IsUnsetOrPlaceholderAppId(getEnv("GITHUB_APP_ID"))
        && !IsUnsetOrPlaceholderAppId(getEnv("GITHUB_APP_INSTALLATION_ID"))
        && HasPrivateKeyConfigured(getEnv("GITHUB_APP_PRIVATE_KEY"), getEnv("GITHUB_APP_PRIVATE_KEY_PATH"));

    public static bool TryResolveEnvPat(Func<string, string?> getEnv, out string token)
    {
        var candidate = IsValidPat(getEnv("GITHUB_TOKEN")) ? getEnv("GITHUB_TOKEN") : getEnv("GH_TOKEN");
        token = IsValidPat(candidate) ? candidate!.Trim() : "";
        return token.Length > 0;
    }

    public static async Task<(string Token, DateTimeOffset ExpiresAt)> MintInstallationTokenAsync(
        HttpClient http, ILogger logger, Func<string, string?> getEnv, CancellationToken ct)
    {
        var appId = RequireEnv(getEnv, "GITHUB_APP_ID");
        var installationId = RequireEnv(getEnv, "GITHUB_APP_INSTALLATION_ID");
        var pem = LoadPrivateKeyPem(getEnv);
        using var req = BuildExchangeRequest(installationId, SignAppJwt(appId, pem));
        logger.LogDebug("Exchanging GitHub App JWT for installation token (installation {InstallationId})", installationId);
        using var resp = await http.SendAsync(req, ct);
        return await ParseTokenResponseAsync(resp, logger, ct);
    }

    private static HttpRequestMessage BuildExchangeRequest(string installationId, string jwt)
    {
        var req = new HttpRequestMessage(HttpMethod.Post, $"/app/installations/{installationId}/access_tokens");
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", jwt);
        req.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        req.Headers.UserAgent.Add(new ProductInfoHeaderValue("FactoryOrchestrator", "1.0"));
        return req;
    }

    private static async Task<(string Token, DateTimeOffset ExpiresAt)> ParseTokenResponseAsync(
        HttpResponseMessage resp, ILogger logger, CancellationToken ct)
    {
        if (!resp.IsSuccessStatusCode)
        {
            var rawBody = await resp.Content.ReadAsStringAsync(ct);
            var body = rawBody.Length > 2048 ? rawBody[..2048] + "...[truncated]" : rawBody;
            logger.LogError("GitHub App token exchange failed {Status}: {Body}", (int)resp.StatusCode, body);
            throw new InvalidOperationException($"GitHub App token exchange failed: {(int)resp.StatusCode} {body}");
        }
        var parsed = await resp.Content.ReadFromJsonAsync<TokenExchangeResponse>(ct)
            ?? throw new InvalidOperationException("GitHub App token exchange returned empty body");
        return (parsed.Token, parsed.ExpiresAt);
    }

    // GitHub App JWT contract (docs.github.com/en/apps/.../generating-a-json-web-token-jwt):
    // iss (App ID), iat (backdated 60s for clock skew), nbf (mirrors iat), exp (<= 10m).
    // JwtSecurityToken(issuer, notBefore, expires, ...) omits iat, which GitHub rejects with 401.
    private static string SignAppJwt(string appId, string pem)
    {
        using var rsa = RSA.Create();
        rsa.ImportFromPem(pem);
        var key = new RsaSecurityKey(rsa.ExportParameters(true));
        var creds = new SigningCredentials(key, SecurityAlgorithms.RsaSha256);
        var nowUnix = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        var payload = BuildJwtPayload(appId, nowUnix - 60, nowUnix + (9 * 60));
        return new JwtSecurityTokenHandler().WriteToken(new JwtSecurityToken(new JwtHeader(creds), payload));
    }

    private static JwtPayload BuildJwtPayload(string appId, long issuedAt, long expiresAt) =>
        new() { ["iss"] = appId, ["iat"] = issuedAt, ["nbf"] = issuedAt, ["exp"] = expiresAt };

    private static string LoadPrivateKeyPem(Func<string, string?> getEnv)
    {
        var raw = getEnv("GITHUB_APP_PRIVATE_KEY");
        if (!string.IsNullOrEmpty(raw)) return raw;
        var path = getEnv("GITHUB_APP_PRIVATE_KEY_PATH");
        if (!string.IsNullOrEmpty(path) && File.Exists(path.Trim())) return File.ReadAllText(path.Trim());
        throw new InvalidOperationException("GitHub App not configured: set GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH");
    }

    private static string RequireEnv(Func<string, string?> getEnv, string name) =>
        getEnv(name) ?? throw new InvalidOperationException($"GitHub App not configured: {name} required");

    private static bool IsMaskedGhpPlaceholder(string trimmed) =>
        trimmed.Length >= 8
        && trimmed.StartsWith("ghp_", StringComparison.OrdinalIgnoreCase)
        && trimmed[4..].All(c => c is 'x' or 'X');

    private sealed record TokenExchangeResponse(
        [property: JsonPropertyName("token")] string Token,
        [property: JsonPropertyName("expires_at")] DateTimeOffset ExpiresAt);
}
