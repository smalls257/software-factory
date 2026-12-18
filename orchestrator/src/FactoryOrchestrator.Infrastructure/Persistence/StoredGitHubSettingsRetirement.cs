using System.Security.Cryptography;
using System.Text;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Guards migration 68. Violation prevented: Silent Fallback. The Studio-entered PAT and actions
/// token were stored only in factory_settings; deleting them at boot would destroy the only copy for an
/// operator whose environment holds a different (or no) token. A non-blank row is deleted only when the
/// replacement env variable holds the same text; otherwise boot refuses, naming the setting key. The
/// comparison runs here, not in the migration's SQL, so no token or token digest is ever written into
/// SQL text that a driver error might echo. A blank row holds no secret and never blocks boot.
/// Verified: equality after trimming. Not verified: that the token is still valid on GitHub.
/// </summary>
public static class StoredGitHubSettingsRetirement
{
    // Only variables the orchestrator service actually receives (docker-compose.yml), never the worker's GH_TOKEN.
    private static readonly (string SettingKey, string EnvName)[] Retired =
    [
        ("github.pat_token", "GITHUB_TOKEN"),
        ("github.factory_token", "FACTORY_GITHUB_ACTIONS_TOKEN"),
    ];

    public const int MigrationVersion = 68;

    public static string DeleteSql =>
        $"DELETE FROM factory_settings WHERE key IN ({string.Join(", ", Retired.Select(r => $"'{r.SettingKey}'"))});";

    public static async Task RefuseUnlessEnvHoldsTheStoredValuesAsync(NpgsqlConnection conn, Func<string, string?> getEnv)
    {
        var unmoved = new List<string>();
        foreach (var (settingKey, envName) in Retired)
        {
            var stored = await ReadStoredValueAsync(conn, settingKey);
            if (!string.IsNullOrWhiteSpace(stored) && !SameText(stored, getEnv(envName))) unmoved.Add(settingKey);
        }
        if (unmoved.Count > 0) throw new InvalidOperationException(RefusalMessage(unmoved));
    }

    private static async Task<string?> ReadStoredValueAsync(NpgsqlConnection conn, string settingKey)
    {
        await using var cmd = new NpgsqlCommand("SELECT value FROM factory_settings WHERE key = @key", conn);
        cmd.Parameters.AddWithValue("key", settingKey);
        return await cmd.ExecuteScalarAsync() as string;
    }

    private static bool SameText(string stored, string? fromEnv) =>
        !string.IsNullOrWhiteSpace(fromEnv) &&
        CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(stored.Trim()), Encoding.UTF8.GetBytes(fromEnv.Trim()));

    private static string RefusalMessage(IEnumerable<string> unmoved) =>
        $"refusing to delete stored GitHub credentials that the environment does not hold unchanged: {string.Join(", ", unmoved.Order())}. " +
        "Set the same value in env (GITHUB_TOKEN, FACTORY_GITHUB_ACTIONS_TOKEN) and restart.";
}
