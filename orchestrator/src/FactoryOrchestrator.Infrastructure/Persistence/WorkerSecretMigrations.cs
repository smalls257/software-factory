namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Migrations 66-68: the control plane stops holding secret values. Kept apart from Migrations.cs so
/// that numbered list does not grow with them; Migrations.ApplyAsync runs these after it.
/// </summary>
internal static class WorkerSecretMigrations
{
    internal static IEnumerable<(int version, string sql)> All =>
    [
        (66, """
            -- Which secret NAMES each worker can satisfy. Values never reach the control plane.
            CREATE TABLE IF NOT EXISTS worker_secret_readiness (
                worker_id    TEXT PRIMARY KEY,
                secret_names TEXT[] NOT NULL,
                github_mode  TEXT NULL,
                sources      TEXT[] NOT NULL DEFAULT '{}',
                reported_at  TIMESTAMPTZ NOT NULL
            );
            """),
        (67, """
            -- Run history no longer carries provider credentials: the worker stopped checkpointing them.
            UPDATE run_cycles SET state_json = state_json - 'provider_env' WHERE state_json ? 'provider_env';
            """),
        (StoredGitHubSettingsRetirement.MigrationVersion, StoredGitHubSettingsRetirement.DeleteSql),
    ];

    /// A check that must read environment variables cannot live in migration SQL without writing them into it.
    internal static Task PreflightAsync(Npgsql.NpgsqlConnection conn, int version, Func<string, string?> getEnv) =>
        version == StoredGitHubSettingsRetirement.MigrationVersion
            ? StoredGitHubSettingsRetirement.RefuseUnlessEnvHoldsTheStoredValuesAsync(conn, getEnv)
            : Task.CompletedTask;
}
