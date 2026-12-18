namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Migration 83: trigger firings may be recorded as skipped for an untrusted author. Kept apart from
/// Migrations.cs so that numbered list does not grow; Migrations.ApplyAsync runs these after it.
/// The number is deliberately clear of the 69-82 range that parallel hardening streams may claim.
/// </summary>
internal static class TriggerAuthorMigrations
{
    internal static IEnumerable<(int version, string sql)> All =>
    [
        (83, """
            -- The outcome CHECK was written inline, so Postgres chose its name; find it by what it checks.
            DO $$
            DECLARE old_check TEXT;
            BEGIN
                SELECT conname INTO old_check FROM pg_constraint
                 WHERE conrelid = 'trigger_firings'::regclass AND contype = 'c'
                   AND pg_get_constraintdef(oid) LIKE '%skipped_paused%';
                IF old_check IS NOT NULL THEN
                    EXECUTE format('ALTER TABLE trigger_firings DROP CONSTRAINT %I', old_check);
                END IF;
            END $$;
            ALTER TABLE trigger_firings ADD CONSTRAINT trigger_firings_outcome_check
                CHECK (outcome IN ('pending','awaiting_approval','started','coalesced','superseded',
                    'skipped_paused','skipped_untrusted_author','rejected_payload','rejected_by_approver','dispatch_failed'));
            """),
    ];
}
