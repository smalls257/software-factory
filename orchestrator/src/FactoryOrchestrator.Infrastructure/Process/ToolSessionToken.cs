using System.Globalization;
using System.Security.Cryptography;
using System.Text;

namespace FactoryOrchestrator.Infrastructure;

/// <summary>
/// Short-lived, read-only credential handed to helper containers instead of the machine key.
/// A helper runs agent-steered code and its config shows up in `docker inspect`, so whatever it holds
/// must open nothing but reads, and must expire. The signature is keyed by the machine key, so the
/// orchestrator verifies it with no extra stored secret and the key itself never leaves the service.
/// </summary>
public enum ToolTokenState { Valid, Expired, Invalid }

public static class ToolSessionToken
{
    public const string HeaderName = "X-Tool-Token";
    private static readonly TimeSpan Lifetime = TimeSpan.FromHours(4);

    public static string Issue(string machineKey, DateTimeOffset now)
    {
        var expiry = now.Add(Lifetime).ToUnixTimeSeconds().ToString(CultureInfo.InvariantCulture);
        return $"{expiry}.{Sign(machineKey, expiry)}";
    }

    public static bool IsValid(string machineKey, string token, DateTimeOffset now) =>
        Check(machineKey, token, now) == ToolTokenState.Valid;

    /// Expired is reported only for a token whose signature verifies, so a forged token learns nothing about expiry.
    public static ToolTokenState Check(string machineKey, string token, DateTimeOffset now)
    {
        var parts = token.Split('.');
        if (parts.Length != 2 || string.IsNullOrEmpty(machineKey)) return ToolTokenState.Invalid;
        if (!long.TryParse(parts[0], NumberStyles.None, CultureInfo.InvariantCulture, out var expiry)) return ToolTokenState.Invalid;
        var signed = CryptographicOperations.FixedTimeEquals(
            Encoding.ASCII.GetBytes(parts[1]), Encoding.ASCII.GetBytes(Sign(machineKey, parts[0])));
        if (!signed) return ToolTokenState.Invalid;
        return expiry < now.ToUnixTimeSeconds() ? ToolTokenState.Expired : ToolTokenState.Valid;
    }

    private static string Sign(string machineKey, string expiry)
    {
        using var hmac = new HMACSHA256(Encoding.UTF8.GetBytes(machineKey));
        return Convert.ToHexString(hmac.ComputeHash(Encoding.UTF8.GetBytes($"tool-session|{expiry}"))).ToLowerInvariant();
    }
}
