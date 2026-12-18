-- Replace placeholder {"description": "..."} edge conditions with real
-- evaluatable {field, op, value} conditions. The evaluator returns None for
-- any dict that only contains a "description" key, which caused every non-
-- coder run to fail with "No outbound edge resolved for node 'coder'".
--
-- Idempotent: each UPDATE matches on (source, target, style) AND requires the
-- JSONB condition to still carry the "description" key. Rows that have
-- already been migrated (or that ship with real conditions) are untouched.

BEGIN;

-- coder → quality (default)
UPDATE blueprint_edges
SET condition = '{"field": "error", "op": "is_null"}'::jsonb
WHERE source = 'coder' AND target = 'quality' AND style = 'default'
  AND condition ? 'description';

-- coder → coder (retry)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "error", "op": "is_not_null"}, {"field": "attempt", "op": "lte", "value": 3}]}'::jsonb
WHERE source = 'coder' AND target = 'coder' AND style = 'retry'
  AND condition ? 'description';

-- coder → escalate (escalation)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "error", "op": "is_not_null"}, {"field": "attempt", "op": "gt", "value": 3}]}'::jsonb
WHERE source = 'coder' AND target = 'escalate' AND style = 'escalation'
  AND condition ? 'description';

-- quality → test_writer (default)
UPDATE blueprint_edges
SET condition = '{"field": "quality_passed", "op": "eq", "value": true}'::jsonb
WHERE source = 'quality' AND target = 'test_writer' AND style = 'default'
  AND condition ? 'description';

-- quality → coder (feedback)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "quality_passed", "op": "eq", "value": false}, {"field": "quality_attempt", "op": "lte", "value": 2}]}'::jsonb
WHERE source = 'quality' AND target = 'coder' AND style = 'feedback'
  AND condition ? 'description';

-- quality → test_writer (escalation)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "quality_passed", "op": "eq", "value": false}, {"field": "quality_attempt", "op": "gt", "value": 2}]}'::jsonb
WHERE source = 'quality' AND target = 'test_writer' AND style = 'escalation'
  AND condition ? 'description';

-- gate → pr (default)
UPDATE blueprint_edges
SET condition = '{"field": "gate_passed", "op": "eq", "value": true}'::jsonb
WHERE source = 'gate' AND target = 'pr' AND style = 'default'
  AND condition ? 'description';

-- gate → coder (retry)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "gate_passed", "op": "eq", "value": false}, {"field": "attempt", "op": "lte", "value": 3}]}'::jsonb
WHERE source = 'gate' AND target = 'coder' AND style = 'retry'
  AND condition ? 'description';

-- gate → escalate (escalation)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "gate_passed", "op": "eq", "value": false}, {"field": "attempt", "op": "gt", "value": 3}]}'::jsonb
WHERE source = 'gate' AND target = 'escalate' AND style = 'escalation'
  AND condition ? 'description';

-- pr → reviewer (default)
UPDATE blueprint_edges
SET condition = '{"field": "pr_url", "op": "is_not_null"}'::jsonb
WHERE source = 'pr' AND target = 'reviewer' AND style = 'default'
  AND condition ? 'description';

-- pr → escalate (escalation)
UPDATE blueprint_edges
SET condition = '{"field": "pr_url", "op": "is_null"}'::jsonb
WHERE source = 'pr' AND target = 'escalate' AND style = 'escalation'
  AND condition ? 'description';

-- classify_pr → auto_merge (default)
UPDATE blueprint_edges
SET condition = '{"field": "pr_classification", "op": "eq", "value": "auto_merge"}'::jsonb
WHERE source = 'classify_pr' AND target = 'auto_merge' AND style = 'default'
  AND condition ? 'description';

-- classify_pr → human_gate (default)
UPDATE blueprint_edges
SET condition = '{"field": "pr_classification", "op": "eq", "value": "needs_human_review"}'::jsonb
WHERE source = 'classify_pr' AND target = 'human_gate' AND style = 'default'
  AND condition ? 'description';

-- auto_merge → END (default)
UPDATE blueprint_edges
SET condition = '{"field": "pr_merged", "op": "eq", "value": true}'::jsonb
WHERE source = 'auto_merge' AND target = 'END' AND style = 'default'
  AND condition ? 'description';

-- auto_merge → escalate (escalation)
UPDATE blueprint_edges
SET condition = '{"field": "pr_merged", "op": "eq", "value": false}'::jsonb
WHERE source = 'auto_merge' AND target = 'escalate' AND style = 'escalation'
  AND condition ? 'description';

-- human_gate → END (default) — pre-merged on GitHub
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "gate_passed", "op": "eq", "value": true}, {"field": "pr_merged", "op": "eq", "value": true}]}'::jsonb
WHERE source = 'human_gate' AND target = 'END' AND style = 'default'
  AND condition ? 'description';

-- human_gate → auto_merge (default) — approved
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "gate_passed", "op": "eq", "value": true}, {"field": "pr_merged", "op": "eq", "value": false}]}'::jsonb
WHERE source = 'human_gate' AND target = 'auto_merge' AND style = 'default'
  AND condition ? 'description';

-- human_gate → coder (feedback)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "gate_passed", "op": "eq", "value": false}, {"field": "feedback_iteration", "op": "lte", "value": 5}]}'::jsonb
WHERE source = 'human_gate' AND target = 'coder' AND style = 'feedback'
  AND condition ? 'description';

-- human_gate → escalate (escalation)
UPDATE blueprint_edges
SET condition = '{"and": [{"field": "gate_passed", "op": "eq", "value": false}, {"field": "feedback_iteration", "op": "gt", "value": 5}]}'::jsonb
WHERE source = 'human_gate' AND target = 'escalate' AND style = 'escalation'
  AND condition ? 'description';

COMMIT;
