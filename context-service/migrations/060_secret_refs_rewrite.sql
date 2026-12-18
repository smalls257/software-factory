-- Replace stored secret literals with secret:// references, but only values the operator exported
-- (matched by a keyed digest in secret_exports). A literal changed after the export is left in place so that
-- 061 refuses to boot over it instead of silently dropping the only copy of a key.
-- Scope: providers.env_vars, providers.engines.*.env_vars (export key "<engine>.<KEY>"),
-- mcp_servers.env_vars/headers, pins.closure (owner from the enclosing resolved_provider.id or MCP name).
-- Idempotent: the export tool applies this same file right after exporting, before this service boots.
-- pins.content_hash is deliberately left as stored (M3): nothing re-verifies it, and re-cutting a
-- pin would change the identity of a run suspended at a gate.

CREATE OR REPLACE FUNCTION pg_temp.exported_ref(kind text, owner text, env_key text, val jsonb)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE exported_name text;
BEGIN
    -- 'local' is the keyless placeholder, not a secret, whatever the ledger says.
    IF jsonb_typeof(val) <> 'string' OR (val #>> '{}') = 'local' THEN RETURN val; END IF;
    SELECT secret_name INTO exported_name FROM secret_exports
     WHERE owner_kind = kind AND owner_id = owner AND secret_exports.env_key = exported_ref.env_key
       -- The key exists only inside the export transaction (set by the export tool); at a normal boot it is
       -- NULL, nothing matches, and 061 refuses to boot over any literal that was never exported.
       AND value_sha256 = encode(sha256(convert_to(current_setting('factory.export_key', true) || ':' || (val #>> '{}'), 'UTF8')), 'hex');
    RETURN CASE WHEN exported_name IS NULL THEN val ELSE to_jsonb('secret://' || exported_name) END;
END $$;

CREATE OR REPLACE FUNCTION pg_temp.rewrite_env(env jsonb, kind text, owner text, key_prefix text)
RETURNS jsonb LANGUAGE sql AS $$
    SELECT CASE WHEN jsonb_typeof(env) <> 'object' THEN env ELSE
        COALESCE((SELECT jsonb_object_agg(k, pg_temp.exported_ref(kind, owner, key_prefix || k, v)) FROM jsonb_each(env) AS e(k, v)), '{}'::jsonb)
    END
$$;

CREATE OR REPLACE FUNCTION pg_temp.rewrite_engines(engines jsonb, provider_id text)
RETURNS jsonb LANGUAGE sql AS $$
    SELECT CASE WHEN jsonb_typeof(engines) <> 'object' THEN engines ELSE
        COALESCE((SELECT jsonb_object_agg(eid,
            CASE WHEN jsonb_typeof(block -> 'env_vars') = 'object'
                 THEN jsonb_set(block, '{env_vars}', pg_temp.rewrite_env(block -> 'env_vars', 'provider', provider_id, eid || '.'))
                 ELSE block END)
          FROM jsonb_each(engines) AS b(eid, block)), '{}'::jsonb)
    END
$$;

CREATE OR REPLACE FUNCTION pg_temp.scrub(doc jsonb) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE cleaned jsonb;
BEGIN
    IF jsonb_typeof(doc) = 'array' THEN
        RETURN COALESCE((SELECT jsonb_agg(pg_temp.scrub(item)) FROM jsonb_array_elements(doc) AS a(item)), '[]'::jsonb);
    END IF;
    IF jsonb_typeof(doc) <> 'object' THEN RETURN doc; END IF;
    cleaned := COALESCE((SELECT jsonb_object_agg(k, pg_temp.scrub(v)) FROM jsonb_each(doc) AS o(k, v)), '{}'::jsonb);
    IF cleaned ? 'agent_provider' AND cleaned ? 'env_vars' AND cleaned ? 'id' THEN
        cleaned := jsonb_set(cleaned, '{env_vars}', pg_temp.rewrite_env(cleaned -> 'env_vars', 'provider', cleaned ->> 'id', ''));
        IF cleaned ? 'engines' THEN
            cleaned := jsonb_set(cleaned, '{engines}', pg_temp.rewrite_engines(cleaned -> 'engines', cleaned ->> 'id'));
        END IF;
    ELSIF cleaned ? 'transport' AND cleaned ? 'name' THEN
        IF cleaned ? 'env_vars' THEN
            cleaned := jsonb_set(cleaned, '{env_vars}', pg_temp.rewrite_env(cleaned -> 'env_vars', 'mcp', cleaned ->> 'name', ''));
        END IF;
        IF cleaned ? 'headers' THEN
            cleaned := jsonb_set(cleaned, '{headers}', pg_temp.rewrite_env(cleaned -> 'headers', 'mcp', cleaned ->> 'name', ''));
        END IF;
    END IF;
    RETURN cleaned;
END $$;

UPDATE providers
   SET env_vars = pg_temp.rewrite_env(env_vars, 'provider', id, ''),
       engines  = pg_temp.rewrite_engines(engines, id)
 WHERE env_vars IS DISTINCT FROM pg_temp.rewrite_env(env_vars, 'provider', id, '')
    OR engines  IS DISTINCT FROM pg_temp.rewrite_engines(engines, id);

UPDATE mcp_servers
   SET env_vars = pg_temp.rewrite_env(env_vars, 'mcp', name, ''),
       headers  = pg_temp.rewrite_env(headers, 'mcp', name, '')
 WHERE env_vars IS DISTINCT FROM pg_temp.rewrite_env(env_vars, 'mcp', name, '')
    OR headers  IS DISTINCT FROM pg_temp.rewrite_env(headers, 'mcp', name, '');

UPDATE pins SET closure = pg_temp.scrub(closure)
 WHERE closure IS DISTINCT FROM pg_temp.scrub(closure);
