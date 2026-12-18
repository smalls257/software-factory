-- Migration 046: content_hash uniqueness on loop_versions (composition core, slice 3).
--
-- WHY: publish_loop_version's dedupe path used to be SELECT existing-by-hash,
-- then SELECT MAX(version)+1, then INSERT — a read-then-write window with no
-- database-level guarantee behind it. Under READ COMMITTED, two concurrent
-- publishes of identical content can both observe "no existing row", both
-- compute the same next version from a stale MAX(), and both insert — two
-- version numbers sharing one content_hash. That is precisely the twin-
-- version outcome the dedupe check exists to prevent, and concurrent
-- publishes of identical content are the expected traffic here (a CI loop
-- republishing the same Loop on every run), not an edge case.
--
-- Migration 044 constrained (loop_id, version) but never (loop_id,
-- content_hash) — this migration closes that gap so the guarantee is
-- enforced by the database, not by applicaton-level timing. The repository's
-- insert now relies on this constraint (ON CONFLICT (loop_id, content_hash))
-- instead of a prior SELECT.
--
-- Migration 044 is already applied to the live database and is not edited
-- here. Guarded by a catalog check rather than a bare ALTER TABLE ADD
-- CONSTRAINT so re-running this file (the ledger only runs each migration
-- once, but the live-database migration tests apply it directly, repeatedly,
-- the same way test_migration_045_pins.py does) is a no-op the second time.
-- If loop_versions already holds rows with a duplicate (loop_id,
-- content_hash) pair, the ALTER below fails loudly with Postgres's own
-- unique-violation error rather than silently discarding or merging them —
-- that data would need a deliberate manual decision, not one a migration
-- makes implicitly.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'loop_versions_loop_id_content_hash_key'
    ) THEN
        ALTER TABLE loop_versions
            ADD CONSTRAINT loop_versions_loop_id_content_hash_key UNIQUE (loop_id, content_hash);
    END IF;
END $$;
