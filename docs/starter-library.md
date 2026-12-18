# Starter library

The factory ships with a ready set of actions, agents and loops. A plain `git clone` includes
all of it. Nothing to install or import.

## What is in it

- **Actions** are the steps a loop can call, such as `open_pull_request` or `check_python`.
  They are Python modules in `factory/nodes/` and `factory/catalog_nodes/`. Each exports an
  `ACTION` descriptor, and one JSON manifest per action lives in
  `context-service/src/seed_data/actions/`.
- **The starter kit** is the `starter-kit/` folder: agents, loops, skills and prompts, plus
  `kit.json`, which lists the action versions its loops need. It is built from `agents-src/`
  and `loops-src/` with `python starter-kit/tools/build_kit.py`. Never edit `agents/`, `loops/`
  or `kit.json` by hand. `examples/` is teaching material and is never loaded.

## How it loads

When the context service starts (`context-service/src/library_boot.py`) it does two things.

1. It seeds every action manifest into the catalog. Each result is one of `created`, `updated`,
   `unchanged`, `conflict` (same version, different content: the row is left alone) or `ahead`
   (the database is newer than the manifest).
2. It syncs the kit. It checks that the platform has every action in `requires_actions` at that
   version or higher, checks each agent and loop against its lock in `starter-kit/.locks/`, then
   publishes skills, prompts, agents and loops (child loops first).

One bad item is reported and skipped. The rest still publish.

`docker-compose.yml` mounts `./starter-kit` at `/opt/starter-kit` (read-only) in the
context service.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `FACTORY_STARTER_KIT` | `required` | `required`: the service refuses to start if `kit.json` is missing. `disabled`: skip the kit and touch nothing. Any other value is an error. |
| `FACTORY_STARTER_KIT_DIR` | `/opt/starter-kit` | Where the service looks for the kit. |

An empty mount would otherwise look like an empty library, so the default is loud.
The error says: `starter kit not found at <dir>. Check that starter-kit/ is mounted there,
or set FACTORY_STARTER_KIT=disabled to run without it.`

## Use your own library instead

Either one works.

- Set `FACTORY_STARTER_KIT=disabled`, then register your own Git repository as an artifact
  source. `templates/starter-repo/` is a copy-ready layout and its README shows the calls.
- Keep the kit loader and point `FACTORY_STARTER_KIT_DIR` at a folder with the same layout
  (`kit.json`, `agents/`, `loops/`, `skills/`, `prompts/`), mounted into the container.

The actions still seed either way. Your loops can call them.

## Check that it worked

`GET /health/library` on the context service (port 8090 in `docker-compose.yml`) returns the
boot result: `status`, per-action outcomes, `ahead`, `conflicts` and the kit report (counts and
problems). Status is `ok`, `disabled` (HTTP 200), `degraded` (HTTP 503: an action conflict or a
kit problem) or `pending` (503, boot not finished).

`scripts/verify_library.py` goes further. It compares every manifest to the catalog by name and
exact version, and dry-run pins every loop:

```
CONTEXT_SERVICE_API_KEY=... python scripts/verify_library.py --base-url http://localhost:8090
```

It prints `PASS` or `FAIL` for `health`, `actions`, `loops-present` and `loops-resolve`, and
exits 1 on any failure.

## Naming rules

`python scripts/lint_library_names.py [--kit starter-kit]` enforces these:

- N1: actions, agents and loops use `snake_case`. Skills and prompts use `kebab-case`.
- N2: no whole word from `uat`, `pw`, `tmp`, `node`, `helper`, `handle`, `process`.
- N3: no number of four or more digits, no `test1`-style words, and the name does not end in `test`.
- N4: action names have at least two words.
- N5: an action name starts with `check_` if and only if it writes `check_outcome`.
- N6: title is 3 to 40 characters, starts with a capital, has no `_`.
- N7: description is at least 40 characters and contains `Use when` and `Do not use`.
- N8: the name is not in `scripts/gates/retired_names.txt`. A retired name must never be reused.

## What `build_feature` does

Coder, test writer, then the check for the run's `stack` (`python`, `typescript`, `dotnet` or `go`). A failed check
goes back to the coder, at most twice in total. A check that could not run goes to a person. Once the check passes it commits,
opens the pull request, and the reviewer agent's verdict is posted on GitHub as an approval or a change request.
Low-risk pull requests merge; the rest wait for a person, and approving the run merges them.

A project needs a default loop (`build_feature@6`) before a task or an issue can run on it.

## Add an action

1. Add `factory/nodes/<name>.py` or `factory/catalog_nodes/<name>.py` and export `ACTION`.
   For a `check_*` action, build it on `factory.checks` and add `good`, `bad` and `empty`
   fixtures under `factory/tests/checks/fixtures/<name>/`.
2. Run `python scripts/gen_action_manifests.py`. It writes the manifest. `--check` verifies.
3. Run `python scripts/lint_library_names.py`.
4. Add a test. The rules for each folder are in its `AGENTS.md`.

Changing an existing action needs a version bump in `ACTION`. The generator refuses with
"bump the version of <name>" when the content changed but the version did not. Then bump
the version in every kit loop that calls it, and rebuild the kit.

## Bump a kit item

Change the source in `starter-kit/agents-src/` or `loops-src/`, raise its `version` (agents)
or `VERSION` (loops), and run `python starter-kit/tools/build_kit.py`. A published
version of an agent or loop is never rewritten, so a change without a bump would never reach a
running platform. The build refuses it with "changed without a version bump". The kit holds one version of each item. If other kit items reference the one
you bumped, bump those in the same change. Check with `python starter-kit/tools/build_kit.py --check`
and `python -m pytest starter-kit/tests`.

## Old names to new names

| Old | New |
|---|---|
| `pr` | `open_pull_request` |
| `commit` | `commit_and_push` |
| `classify_pr` | `score_pull_request_risk` |
| `auto_merge` | `merge_pull_request` |
| `human_gate` | `wait_for_approval` |
| `escalate` | `publish_failed_work` |
| `quality` | `check_code_quality` |
| `gate`, `gate_dotnet` | `check_dotnet` |
| `gate_python` | `check_python` |
| `gate_typescript` | `check_typescript` |
| `gate_go` | `check_go` |
| `raise_attention` | `ask_for_help` |
| `file_bug` | `open_issue` |
| `http_health_probe` | `check_health_url` |
| `trigger_github_workflow` | `start_github_workflow` |
| `poll_github_workflow` | `wait_for_github_workflow` |
| `dispatch_agent` | `run_agents` |
| `deploy_ssh_compose` | `deploy_over_ssh` |
| `rollback_compose` | `rollback_over_ssh` |
| `deploy_local_compose` | `deploy_to_local_docker` |
| `rollback_local_compose` | `rollback_local_docker` |
| `feature_pr` | `build_feature` |
| `pr_auto_review` | `review_pull_request` |
| `discovery_triage` | `triage_ticket` |
| `prod_observer` | `watch_health` |
| `aws_gated_cicd` | `run_github_deploy` |
| `delivery_pipeline` | `deliver_feature` |
| `localhost_deploy` | `deploy_to_local_docker_with_rollback` |
| `ssh_deploy` | `deploy_over_ssh_with_rollback` |
| `reviewer` (agent) | `pull_request_reviewer`; ticket triage now uses `ticket_triager` |
| `classify-pr` (agent role) | `pull_request_risk_scorer` |

`build_docker_image` keeps its name and is now version 2. These loops have no successor and are
gone: `converge_quality`, `standard-sdlc`, `phased_sdlc`, `intake`, `tracer`, `single_pass`,
`nested_ship`, `sf-acceptance`.
