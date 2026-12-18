-- context-service/migrations/025_catalog_required_secrets.sql
-- Adds the declarative secret requirement field to catalog nodes.

ALTER TABLE catalog_nodes
    ADD COLUMN IF NOT EXISTS required_secrets JSONB NOT NULL DEFAULT '[]'::jsonb;
