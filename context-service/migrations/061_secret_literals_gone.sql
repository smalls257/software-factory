-- Refuse to boot while any secret-shaped literal remains, then drop the legacy secret tables.
-- The exception lists owner/env_key pairs only, never a value. Mirrors secret_literal_problem in
-- src/core/secret_refs.py and unlisted_literal_problem in src/core/env_allowlist.py (the write-time rule
-- that only listed keys may hold a plain value); change all three together. Without the second mirror a
-- legacy literal under an unlisted key ({"CUSTOM_VAR": "correct-horse"}) would outlive this migration and
-- keep being copied into every pin closure.
-- Why refuse instead of rewriting: a literal left here is a key only the operator's export can save,
-- so the safe move is to stop and name it (Silent Fallback: never a quiet "migration complete").

-- Shannon entropy per character, as _entropy_bits in secret_refs.py computes it.
CREATE OR REPLACE FUNCTION pg_temp.entropy_bits(val text) RETURNS double precision LANGUAGE sql AS $$
    SELECT COALESCE(-sum((n::numeric / length(val)) * log(2::numeric, n::numeric / length(val)))::double precision, 0)
      FROM (SELECT count(*) AS n FROM regexp_split_to_table(val, '') AS c GROUP BY c) AS counts
$$;

-- A bare key under any env key: 40+ base64url characters with all three classes, at most one separator in
-- ten, and high entropy. Model ids (hyphenated words, `/` or `.` segments) fail the alphabet or separator test.
CREATE OR REPLACE FUNCTION pg_temp.opaque_key(val text) RETURNS boolean LANGUAGE sql AS $$
    SELECT val ~ '^[A-Za-z0-9_-]{40,}$' AND val ~ '[A-Z]' AND val ~ '[a-z]' AND val ~ '[0-9]'
       AND (length(val) - length(translate(val, '-_', ''))) * 10 <= length(val)
       AND pg_temp.entropy_bits(val) >= 4.0
$$;

-- Keys whose job is known to be non-secret, as _NON_SECRET_KEY in env_allowlist.py.
CREATE OR REPLACE FUNCTION pg_temp.non_secret_key(env_key text) RETURNS boolean LANGUAGE sql AS $$
    SELECT lower(replace(env_key, '-', '_')) ~ '^(pi_(provider|model|base_url|context_window|timeout_seconds|max_turns|max_tokens|toolchain|version|offline|turn_budget_seconds|stdin_close_grace_seconds|supports_usage_in_streaming)|(openai_)?(base_url|host)|[a-z0-9_]*_(base_url|host|model|model_id|provider|context_window|region)|(factory_)?auth_mode|log_level|accept|content_type|user_agent)$'
$$;

CREATE OR REPLACE FUNCTION pg_temp.is_secret_literal(env_key text, val jsonb) RETURNS boolean LANGUAGE sql AS $$
    SELECT jsonb_typeof(val) = 'string' AND (val #>> '{}') <> '' AND (val #>> '{}') <> 'local'
       AND lower(val #>> '{}') NOT IN ('0', '1', 'true', 'false', 'yes', 'no', 'on', 'off')
       AND NOT (val #>> '{}') ~ '^secret://[A-Za-z][A-Za-z0-9_]{0,63}$'
       AND (NOT pg_temp.non_secret_key(env_key)
            OR lower(replace(env_key, '-', '_')) ~ '(^|_)(key|token|secret|pass|passwd|pwd|password|auth|credentials?|cookie|pem|authorization)$'
            -- A URL carrying user:password@ or a credential query parameter is a literal under any key.
            OR (val #>> '{}') ~ '^[A-Za-z][A-Za-z0-9+.-]*://[^/?#[:space:]@:]*:(?![0-9]+([/?#]|$))[^@[:space:]]*@'
            OR (val #>> '{}') ~* '[?&;#][^=&;#[:space:]]*(password|passwd|pwd|pass|token|secret|key|sig|signature|auth|credentials?|cookie)=[^&;#[:space:]]'
            OR (val #>> '{}') ~ '^(ghp_|github_pat_|gho_|sk-|AKIA|-----BEGIN|xox[abp]-|Bearer\s+\S{20,})'
            OR (val #>> '{}') ~ '^eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$'
            OR (val #>> '{}') ~ '^[0-9a-fA-F]{64,}$'
            OR pg_temp.opaque_key(val #>> '{}'))
$$;

CREATE OR REPLACE FUNCTION pg_temp.literal_keys(env jsonb, prefix text) RETURNS SETOF text LANGUAGE sql AS $$
    SELECT prefix || k FROM jsonb_each(CASE WHEN jsonb_typeof(env) = 'object' THEN env ELSE '{}'::jsonb END) AS e(k, v)
     WHERE pg_temp.is_secret_literal(k, v)
$$;

CREATE OR REPLACE FUNCTION pg_temp.closure_literal_keys(doc jsonb) RETURNS SETOF text LANGUAGE plpgsql AS $$
DECLARE k text; v jsonb; item jsonb;
BEGIN
    IF jsonb_typeof(doc) = 'array' THEN
        FOR item IN SELECT * FROM jsonb_array_elements(doc) LOOP RETURN QUERY SELECT * FROM pg_temp.closure_literal_keys(item); END LOOP;
    ELSIF jsonb_typeof(doc) = 'object' THEN
        FOR k, v IN SELECT * FROM jsonb_each(doc) LOOP
            IF k IN ('env_vars', 'headers') AND jsonb_typeof(v) = 'object' THEN
                RETURN QUERY SELECT * FROM pg_temp.literal_keys(v, '');
            ELSE
                RETURN QUERY SELECT * FROM pg_temp.closure_literal_keys(v);
            END IF;
        END LOOP;
    END IF;
END $$;

DO $$
DECLARE leftovers text;
BEGIN
    SELECT string_agg(owner_key, ', ' ORDER BY owner_key) INTO leftovers FROM (
        SELECT 'provider/' || p.id || ' ' || lit AS owner_key FROM providers p, LATERAL pg_temp.literal_keys(p.env_vars, '') AS lit
        UNION
        SELECT 'provider/' || p.id || ' ' || lit FROM providers p, LATERAL jsonb_each(CASE WHEN jsonb_typeof(p.engines) = 'object' THEN p.engines ELSE '{}'::jsonb END) AS b(eid, blk),
               LATERAL pg_temp.literal_keys(blk -> 'env_vars', eid || '.') AS lit
        UNION
        SELECT 'mcp/' || s.name || ' ' || lit FROM mcp_servers s, LATERAL pg_temp.literal_keys(s.env_vars, '') AS lit
        UNION
        SELECT 'mcp/' || s.name || ' ' || lit FROM mcp_servers s, LATERAL pg_temp.literal_keys(s.headers, '') AS lit
        UNION
        SELECT 'pin/' || left(p.id::text, 8) || ' ' || lit FROM pins p, LATERAL pg_temp.closure_literal_keys(p.closure) AS lit
    ) found;
    IF leftovers IS NOT NULL THEN
        RAISE EXCEPTION 'secret literals remain in the registry (re-run the export tool or move each value behind a secret:// reference, then restart): %', leftovers;
    END IF;
END $$;

DROP TABLE IF EXISTS secret_audit_log;
DROP TABLE IF EXISTS secrets;
DROP TABLE IF EXISTS secret_exports;
