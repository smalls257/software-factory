# factory/scripts/

Factory-internal Python utilities. These scripts import `factory.*`
modules and run inside the factory container or in a Python venv that
has the factory package installed.

Operator-level shell scripts that act on the deployed stack from the
outside live in the repo-root `scripts/` directory. Keep the split
intentional — putting an internal utility at the root, or a deploy
script under `factory/`, blurs the framework-vs-deployment seam.
