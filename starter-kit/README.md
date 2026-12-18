# Starter kit

Agents, loops, skills and prompts that ship with the factory. The folder is self-contained: the platform syncs it as-is.

## Layout

- `agents-src/<name>.md` and `agents-src/_base/*.md`: agent sources (frontmatter plus prompt). `extends: _base/<name>` puts the base text first and the agent's own text after it.
- `loops-src/<name>.py`: `@loop` DSL with `VERSION` and `TITLE` constants.
- `agents/`, `loops/`, `kit.json` `requires_actions`, `.locks/`: generated. Never edit by hand.
- `skills/`, `prompts/`: synced as written. `examples/`: never synced.

## Build

```
python tools/build_kit.py          # build everything and record locks
python tools/build_kit.py --check  # write nothing; exit 1 on stale, unlocked or unbumped content
```

A published `(name, version)` is immutable. Change a prompt or a loop, and you must bump its `version`, or the build fails with "changed without a version bump". Editing a base bumps every agent built on it.

The sync at boot does not overwrite operator changes. For agents, a version already in the registry is left alone, and a reused version with different content is refused and reported as a sync problem. A new agent version keeps the model binding and active flag an operator set on the latest one. Skills and prompts hold one row per name: the kit replaces a row only with a higher version, and never touches one an operator switched off.

Loop sources need `factory_sdk` importable (`PYTHONPATH=<repo>/sdk/src:<repo>`). Tests run with `python -m pytest tests -q`.
