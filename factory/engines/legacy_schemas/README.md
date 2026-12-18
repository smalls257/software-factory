# Legacy submit schemas

One JSON Schema per shipped pi extension (`coder`, `test_writer`, `reviewer`, `ticket_triager`),
generated once from the TypeBox `*Params` definitions, then frozen.

Why this table exists: the kit's published agent versions (`coder@4`, `test_writer@4`,
`pull_request_reviewer@1`, `ticket_triager@1`) are immutable and carry no `output_contract.schema`;
their field list lives only in the TypeScript. `factory.engines.contract` treats the
`skills.pi_extension` path as a key into this table so those versions get a real submit schema on
either engine (design `docs/design/runtime-engine-choice.md`, section 6 item 2 and R11).

A contract naming one of these paths normalizes to a neutral contract (`pi_extension=None`): the
extension files were deleted in S14, so on `pi` such an agent uses the shared MCP submit server and
the generic `engine_tools.ts` extension for bounded bash. A path not in the table is a custom
extension and still loads on `pi` only.

Retirement: when the kit's agents are republished in the neutral shape (inline
`output_contract.schema`), delete this directory and the table in `contract.py`. The generator and
the TypeScript are gone, so `test_legacy_schemas.py` pins the stored copies by digest instead; those
digests were taken from copies verified equal to a fresh TypeBox generation just before deletion.
