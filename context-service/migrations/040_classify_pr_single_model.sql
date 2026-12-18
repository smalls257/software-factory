-- Migration 040: Un-fan classify_pr back onto the shared single model (tracker #35).
--
-- WHY THIS EXISTS: commit 4997bf40 ("right-size classify_pr's model", tracker
-- #35) repointed classify_pr's catalog default from qwen/qwen3.6-35b-a3b to
-- google/gemma-4-e4b while coder/quality/test_writer/reviewer stayed on
-- qwen/qwen3.6-35b-a3b. The llama.cpp host behind the local-llama provider
-- holds exactly ONE model resident and silently evicts it on any switch
-- (tracker #77) — it answers HTTP 200 with whatever model happens to be
-- loaded, no error. Two catalog defaults naming two different models meant
-- every classify_pr <-> coder/reviewer/test_writer handoff evicted the
-- other's model, with nothing surfacing the thrash until #85/#88 added a
-- preflight that reads the served model id and fails loudly on mismatch.
--
-- The operator has decided: all roles stay on ONE model on this single-slot
-- host. This migration is that decision expressed as registry data, not as
-- an assumption baked into application code — src/seed_catalog.py's
-- _diff_defaults (see the comment on _REGISTRY_OWNED_DEFAULT_FIELDS) no
-- longer reasserts model/provider_id on a node that already has them, so a
-- corrected value set here (or via PUT /catalog/{name}) now actually
-- sticks across restarts instead of being silently re-fanned on next boot.
--
-- OPERATIONAL HAZARD FOR WHOEVER REVISITS THIS: fanning roles across models
-- again is a legitimate, supported choice (PUT /catalog/classify_pr with a
-- different available_models entry, or edit this row directly) — but doing
-- so on a single-slot host WILL evict whichever model the other roles are
-- using on every handoff between them. #85's preflight will catch the
-- resulting mismatch loudly instead of silently serving the wrong model,
-- but "loud failure" still means every classify_pr/coder/reviewer/test_writer
-- transition pays a reload. Multi-model only makes sense with either a host
-- that can hold >1 model resident, or roles that never hand off to each
-- other mid-run. Verify which is true before fanning again.
--
-- ONE-SHOT: src/main.py::_apply_migrations records this file in the
-- context_schema_migrations ledger on first run and never re-executes it
-- (ledger-based, unlike 033/034's hand-rolled migration_markers guard) — a
-- plain UPDATE is sufficient here, no marker table needed.

UPDATE catalog_nodes
SET defaults = defaults || jsonb_build_object(
                   'model', 'qwen/qwen3.6-35b-a3b',
                   'provider_id', 'local-llama'
               ),
    updated_at = now()
WHERE name = 'classify_pr'
  AND defaults ->> 'model' = 'google/gemma-4-e4b';
