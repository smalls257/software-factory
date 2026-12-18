namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Migrations 84 and 85: the webhook replay ledger gets its own table, so pruning the delivery log cannot
/// make a captured delivery runnable again. Kept apart from Migrations.cs so that list does not grow.
/// </summary>
internal static class WebhookReplayMigrations
{
    internal static IEnumerable<(int version, string sql)> All =>
    [
        (84, """
            CREATE TABLE IF NOT EXISTS webhook_replay_keys (
                replay_key    TEXT PRIMARY KEY,
                first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_webhook_replay_keys_first_seen ON webhook_replay_keys (first_seen_at);
            -- Keys the delivery log already proved handled carry over, so deploying does not reopen them.
            INSERT INTO webhook_replay_keys (replay_key)
            SELECT delivery_id FROM webhook_events WHERE handled AND delivery_id LIKE 'body-sha256:%'
            ON CONFLICT (replay_key) DO NOTHING;
            """),
        (85, """
            -- A claim without handled_at is a lease: a process killed mid-handler must not leave its delivery permanently "claimed".
            ALTER TABLE webhook_replay_keys ADD COLUMN IF NOT EXISTS handled_at TIMESTAMPTZ;
            -- Every key present before this column existed was either proven handled (84's carry-over) or claimed by a
            -- handler of unknown fate; keeping them held is the conservative reading, as before this migration.
            UPDATE webhook_replay_keys SET handled_at = first_seen_at WHERE handled_at IS NULL;
            """),
    ];
}
