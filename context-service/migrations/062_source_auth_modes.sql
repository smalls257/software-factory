-- Source sync authenticates with the service's own read-only token (auth_mode 'github_read') or
-- not at all. 'github_token' (a token minted by the orchestrator) is renamed; 'secret_ref' (any env
-- var the caller named) is gone, so its rows fall back to 'none' and fail loudly at the next sync if
-- the repo is private, instead of sending an env var nobody reviewed to a host nobody checked.
ALTER TABLE artifact_sources DROP CONSTRAINT IF EXISTS artifact_sources_auth_mode_check;
UPDATE artifact_sources SET auth_mode = 'github_read' WHERE auth_mode = 'github_token';
UPDATE artifact_sources SET auth_mode = 'none', auth_secret_ref = NULL WHERE auth_mode = 'secret_ref';
UPDATE artifact_sources SET auth_secret_ref = NULL WHERE auth_secret_ref IS NOT NULL;
ALTER TABLE artifact_sources ADD CONSTRAINT artifact_sources_auth_mode_check CHECK (auth_mode IN ('none', 'github_read'));
