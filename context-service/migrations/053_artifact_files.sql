-- Migration 053: skills and plugins keep their whole directory, not just SKILL.md / the manifest.
--
-- WHY: a skill is a folder (SKILL.md plus scripts and references) and a plugin is a bundle of
-- files. Storing only the instructions meant an attached skill reached the agent as a
-- paragraph. `files` is a list of {"path": "relative/posix/path", "content": "text"}; the sync
-- caps it at 512 KB per artifact and fails loudly instead of truncating.
-- Existing rows get [] (they were stored without files).

ALTER TABLE skills ADD COLUMN IF NOT EXISTS files JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE plugins ADD COLUMN IF NOT EXISTS files JSONB NOT NULL DEFAULT '[]'::jsonb;
