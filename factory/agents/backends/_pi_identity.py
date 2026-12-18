"""Model identity preflight: prove the served model is the pinned one before spending a run on it."""

from __future__ import annotations

import os

import httpx

from factory.agents.backends._pi_config import (
    _detect_base_url,
)


# ── Model identity preflight ─────────────────────────────────────────────────
#
# The model host holds ONE model resident and serves it whatever id was requested: a nonexistent id
# still gets HTTP 200. PIProducedNoTokens names that only after a whole attempt burned its budget, so
# this check runs BEFORE any turn: one minimal completion, compare the model id the body names.

_MODEL_IDENTITY_MAX_TOKENS = 1  # cheapest possible completion — only the header is read


# Connect and read are budgeted separately: a swap-router provider pages a model onto the GPU on
# first touch (warm probe 0.09s, cold page-in 59.8s), and one scalar made that look like a dead host.
# Connect stays short so an absent host fails in seconds; read carries the page-in with margin.
_MODEL_IDENTITY_CONNECT_TIMEOUT_SECONDS = float(
    os.environ.get("PI_MODEL_IDENTITY_CONNECT_TIMEOUT_SECONDS", "10")
)


_MODEL_IDENTITY_READ_TIMEOUT_SECONDS = float(
    os.environ.get("PI_MODEL_IDENTITY_READ_TIMEOUT_SECONDS", "180")
)


class ModelIdentityMismatch(RuntimeError):
    """The provider answered, but the response body named a different model
    than the one requested.

    This is the run-not-yet-started twin of PIProducedNoTokens: same root
    cause (tracker #77's silently-swapped model), caught before a single
    turn is spent instead of inferred afterward from a zero-token agent_end.
    Both ids are printed so the mismatch is legible without re-deriving it.
    """

    def __init__(self, *, log_label: str, requested: str, served: str) -> None:
        super().__init__(
            f"model identity mismatch [{log_label}]: requested {requested!r} "
            f"but the provider served {served!r} — refusing to start a run "
            "against the wrong model"
        )
        self.log_label = log_label
        self.requested = requested
        self.served = served


class ModelIdentityUnreachable(RuntimeError):
    """The preflight probe itself could not reach the provider.

    Deliberately a different exception from ModelIdentityMismatch. A network
    or config failure ("can't reach the host") and a provider silently
    routing to the wrong model ("reached it, wrong answer") have different
    remedies — collapsing them into one signal is the exact "one value
    meaning two things" defect this preflight exists to catch at the model
    layer; it must not reintroduce that ambiguity at its own boundary.
    """

    def __init__(self, *, log_label: str, base_url: str, reason: str) -> None:
        super().__init__(
            f"model identity preflight [{log_label}] could not reach "
            f"{base_url}: {reason}"
        )
        self.log_label = log_label
        self.base_url = base_url
        self.reason = reason


class ModelIdentityAnswerTimeout(RuntimeError):
    """The provider accepted the connection but never answered the probe.

    Distinct from ModelIdentityUnreachable for the same reason that one is
    distinct from ModelIdentityMismatch: the remedies do not overlap. An
    unreachable host is a network or config fault; a host that connects and
    then goes quiet is reachable and busy — on a swap router, paging the
    requested model onto the GPU. Reporting the second as "could not reach"
    sent a live acceptance run chasing DNS and egress while the provider sat
    healthy and one hop away.
    """

    def __init__(self, *, log_label: str, base_url: str, read_timeout: float) -> None:
        super().__init__(
            f"model identity preflight [{log_label}] connected to {base_url} "
            f"but got no answer within {read_timeout:g}s — the provider is "
            "reachable and did not respond; a swap-router host paging the "
            "model onto the GPU is the known producer. Raise "
            "PI_MODEL_IDENTITY_READ_TIMEOUT_SECONDS or pre-warm the model."
        )
        self.log_label = log_label
        self.base_url = base_url
        self.read_timeout = read_timeout


def _identities_match(requested: str, served: str | None) -> bool:
    """Compare a requested model id against the id the response body named.

    Exact match only. Tracker #85 shipped a tolerated "namespace/model"
    variance here (either side's last "/"-segment matching the other),
    derived from the chat-completions convention because the live host was
    unreachable at the time — an honestly-disclosed guess, not a verified
    behaviour. Tracker #88 probed the actual host this factory targets
    (migration 032_local_llama_pi_provider.sql's local-llama provider,
    served from the operator's model host) and found served ids come back exact,
    with no requalification, for both a real and a fabricated requested id. The
    tolerance branch had no producer against the one backend this preflight
    actually guards, and it strictly weakens detection — requested
    "a/model-x" served "b/model-x" would have been ACCEPTED. A served id
    that merely looks similar is a genuine mismatch; if a future host
    legitimately needs the tolerance, this raises a loud mismatch naming
    both ids rather than silently passing.
    """
    if not served:
        return False
    return requested == served


def _probe_served_model_id(base_url: str, api_key: str, model: str) -> str | None:
    """POST one minimal completion and return the model id the response body names.

    Reads only the response body's own `model` field — never assumes the
    request's `model` was honoured, since that assumption is exactly what
    tracker #77 disproved. base_url/api_key/model all arrive as opaque
    values already resolved from the run's env; no provider identity is
    named here.
    """
    response = httpx.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": _MODEL_IDENTITY_MAX_TOKENS,
        },
        timeout=httpx.Timeout(
            connect=_MODEL_IDENTITY_CONNECT_TIMEOUT_SECONDS,
            read=_MODEL_IDENTITY_READ_TIMEOUT_SECONDS,
            write=_MODEL_IDENTITY_CONNECT_TIMEOUT_SECONDS,
            pool=_MODEL_IDENTITY_CONNECT_TIMEOUT_SECONDS,
        ),
    )
    response.raise_for_status()
    return response.json().get("model")


def assert_model_identity(env: dict, *, log_label: str) -> None:
    """Fail loudly, before any run turn, if the provider serves a different
    model than the one requested.

    Scoped to custom/self-hosted providers (a base_url override present) —
    tracker #77 traced the silent-swap failure mode to a host that holds one
    model resident, which is precisely what a custom base_url signals here.
    Skips silently when no model id is configured: there is nothing to
    assert identity against, and _write_pi_config's own missing-api-key
    guard already covers that separate misconfiguration.
    """
    base_url = _detect_base_url(env)
    model = env.get("PI_MODEL")
    api_key = env.get("OPENAI_API_KEY")
    if not base_url or not model or not api_key:
        return
    try:
        served = _probe_served_model_id(base_url, api_key, model)
    except httpx.ReadTimeout as exc:
        raise ModelIdentityAnswerTimeout(
            log_label=log_label,
            base_url=base_url,
            read_timeout=_MODEL_IDENTITY_READ_TIMEOUT_SECONDS,
        ) from exc
    except httpx.HTTPError as exc:
        raise ModelIdentityUnreachable(
            log_label=log_label, base_url=base_url, reason=str(exc),
        ) from exc
    if not _identities_match(model, served):
        raise ModelIdentityMismatch(
            log_label=log_label, requested=model, served=served or "<none>",
        )
