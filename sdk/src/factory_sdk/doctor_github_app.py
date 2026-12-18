"""Doctor probes for the GitHub App credentials (private key and installation permissions).

Prevents a Paper Tiger in the preflight: both valid key forms (file path and raw PEM)
count as configured, so a correct CI setup is never reported as broken.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from factory_sdk.probe_result import ProbeResult, ProbeStatus



def probe_github_app_private_key(
    env: Mapping[str, str],
    exists: Callable[[str], bool] = lambda p: Path(p).is_file(),
) -> ProbeResult:
    """Pass when either the raw-string key or a real key file is configured.

    Two valid forms exist (see factory/.env.example): a file path for local
    dev, or the raw PEM string for CI where no filesystem secret is mounted.
    Doctor must recognize both — treating the raw-string form as a FAIL
    would be a false negative on every CI run that uses it correctly.
    """
    raw_key = env.get("GITHUB_APP_PRIVATE_KEY", "").strip()
    if raw_key:
        return ProbeResult(
            name="github_app_private_key",
            status=ProbeStatus.PASS,
            detail="GITHUB_APP_PRIVATE_KEY set (raw PEM string)",
            remediation="",
        )
    path = env.get("GITHUB_APP_PRIVATE_KEY_PATH", "").strip()
    if not path:
        return ProbeResult(
            name="github_app_private_key",
            status=ProbeStatus.FAIL,
            detail="neither GITHUB_APP_PRIVATE_KEY nor GITHUB_APP_PRIVATE_KEY_PATH is set",
            remediation="Set GITHUB_APP_PRIVATE_KEY_PATH in .env to your GitHub App's "
                        "downloaded .pem file (see docs/examples/software-factory.pem.example "
                        "for a throwaway placeholder to get `factory doctor` passing before "
                        "you register a real app), or set GITHUB_APP_PRIVATE_KEY to the raw "
                        "PEM string (useful in CI).",
        )
    if not exists(path):
        return ProbeResult(
            name="github_app_private_key",
            status=ProbeStatus.FAIL,
            detail=f"GITHUB_APP_PRIVATE_KEY_PATH={path} does not exist",
            remediation="Point GITHUB_APP_PRIVATE_KEY_PATH at a real file, or copy "
                        "docs/examples/software-factory.pem.example there as a placeholder.",
        )
    return ProbeResult(
        name="github_app_private_key",
        status=ProbeStatus.PASS,
        detail=f"GITHUB_APP_PRIVATE_KEY_PATH={path}",
        remediation="",
    )


_REQUIRED_APP_PERMISSIONS = ["contents", "pull_requests", "workflows", "actions", "secrets", "administration"]


def probe_github_app_permissions(
    env: Mapping[str, str],
    fetch_permissions: Callable[[str, str], dict[str, str] | None] | None = None,
) -> ProbeResult:
    """Pass when the GitHub App installation has Workflows permission."""
    app_id = env.get("GITHUB_APP_ID", "")
    installation_id = env.get("GITHUB_APP_INSTALLATION_ID", "")
    if not app_id or not installation_id:
        return ProbeResult(
            name="github_app_permissions",
            status=ProbeStatus.FAIL,
            detail="GITHUB_APP_ID or GITHUB_APP_INSTALLATION_ID not set",
            remediation="Set GITHUB_APP_ID and GITHUB_APP_INSTALLATION_ID in .env. "
                        "See .env.example for the GitHub App configuration section.",
        )
    if fetch_permissions is None:
        return ProbeResult(
            name="github_app_permissions",
            status=ProbeStatus.PASS,
            detail="GitHub App configured (permissions not checked at dev time)",
            remediation="",
        )
    perms = fetch_permissions(app_id, installation_id)
    if perms is None:
        return ProbeResult(
            name="github_app_permissions",
            status=ProbeStatus.FAIL,
            detail="Could not fetch installation permissions from GitHub API",
            remediation="Verify GITHUB_APP_ID and GITHUB_APP_INSTALLATION_ID are correct.",
        )
    missing = [p for p in _REQUIRED_APP_PERMISSIONS if perms.get(p) not in ("write", "admin")]
    if missing:
        return ProbeResult(
            name="github_app_permissions",
            status=ProbeStatus.FAIL,
            detail=f"GitHub App missing write permissions: {', '.join(missing)}",
            remediation="Go to GitHub → Settings → Developer settings → GitHub Apps → "
                        "your app → Permissions & events. Grant read/write access for: "
                        f"{', '.join(missing)}. The 'workflows' permission is required "
                        "for scaffold to push .github/workflows/ files.",
        )
    return ProbeResult(
        name="github_app_permissions",
        status=ProbeStatus.PASS,
        detail="GitHub App has all required permissions",
        remediation="",
    )
