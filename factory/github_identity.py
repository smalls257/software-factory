"""Who the factory says it is on GitHub.

Violation prevented: Leaky Narrative. Comments, reviews and commits used to hard-code an App bot
link, which is false when a developer's personal access token did the work. Every signature now
goes through here so the text follows the identity that actually acted.
"""

from __future__ import annotations

from functools import lru_cache

import httpx

from factory.github_app import active_auth_mode, get_bot_name

# Commits are authored by the factory agent in every mode: it has no GitHub account, so none is claimed.
# The token's user is the one who pushed them.
_COMMIT_AUTHOR = ("factory-bot", "bot@factory")


def commit_identity_args() -> list[str]:
    name, email = _COMMIT_AUTHOR
    return ["-c", f"user.name={name}", "-c", f"user.email={email}"]


@lru_cache(maxsize=8)
def token_login(token: str) -> str:
    """The GitHub user a token acts as. Raises when GitHub does not accept the token."""
    resp = httpx.get(
        "https://api.github.com/user",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        timeout=10,
    )
    if not resp.is_success:
        raise RuntimeError(
            f"GitHub rejected the token (GET /user returned {resp.status_code}). "
            "Check that GITHUB_TOKEN is a valid, unexpired personal access token."
        )
    return resp.json()["login"]


def signature(identity: str, token: str) -> str:
    """The closing line of a comment the factory posts, truthful about who posted it."""
    if active_auth_mode() == "pat":
        return f"> 🤖 Posted by Software Factory with the personal access token of `{token_login(token)}`"
    bot = get_bot_name(identity)
    return f"> 🤖 [{bot}](https://github.com/apps/{bot.removesuffix('[bot]')})"
