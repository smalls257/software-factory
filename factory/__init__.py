"""Software Factory — autonomous code generation pipeline.

The authoring surface lives in `factory_sdk`; this package is the worker-side
runtime and re-exports nothing from it, so importing `factory.*` never depends
on which SDK helpers happen to exist.
"""
