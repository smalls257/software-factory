-- Script nodes: a catalog action with `runtime` and `source_code` and no function_ref is run
-- by the worker inside the run's sandbox (factory/script_node.py). NULL = not a script node.
ALTER TABLE catalog_nodes
    ADD COLUMN IF NOT EXISTS runtime TEXT;
