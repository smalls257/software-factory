# Sharing this repository

Violation prevented: Forensic Coding in reverse. Every commit on the working branch
(`feat/worker-owned-secrets`, PR #26, and any branch cut from it) carries the operator's real name and
email in its author and committer fields. The tracked tree is scrubbed and a test keeps it that way,
but history cannot be scrubbed by a test, so the branch itself is never shareable.

## The rule

- **Never push this branch, or any branch descended from it, to a public or third-party remote.** Do not
  open a PR from it against a fork you do not control, and do not attach a bundle of it.
- **Share only the single-commit export:**

  ```
  scripts/export_shareable_commit.sh refs/share/<date>
  ```

  It writes one parentless commit holding `HEAD`'s tree under a neutral author, to a local ref under
  `refs/share/`. It never pushes. Publish that ref from a fresh clone or a new empty remote, never
  alongside the working history.
- A history rewrite of the working branch is not a substitute: old refs, the PR and local reflogs keep the
  identity.

## Before sharing: what the tests cover and what they cannot

`scripts/tests/test_sharing_hygiene.py` scans every tracked text file and every PNG metadata chunk
(`tEXt`, `zTXt`, `iTXt`, `eXIf`) for personal names, hosts and home paths. It cannot read pixels.

## Manual review of recaptured screenshots

Screenshots under `docs/user-guide/screenshots/` are captured from a live stack. After any recapture,
open every changed image and check by eye, because no test can:

1. The repository field reads `example-org/...` or `your-org/your-repo`, not a real account.
2. No host name, user name, organization or home path appears in a header, tab, tooltip or terminal line.
3. The alias layer (`scripts/_user_guide_demo_alias.mjs`) covered every page that was captured; add a
   pattern there for any new identifier, then recapture rather than editing the image.

## Your own identifiers

`scripts/tests/test_sharing_hygiene.py` reads the names it forbids (your GitHub user and orgs, your
machines' hostnames, your real name) from `~/.config/software-factory/personal-identifiers.txt`,
one regex per line, or from the file named by `FACTORY_PERSONAL_IDENTIFIERS_FILE`. Keep that file
outside the repo: a shared tree must not spell, or encode, the names it is guarding against.
Without the file the test still refuses macOS home paths.
