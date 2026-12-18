"""Default-deny gate in front of every route, driven by the caller-identity seam.

Machine (internal key) and operator (Studio browser on a trusted network and origin) pass; anyone
else gets 401. Routes under a machine-only prefix refuse the operator with 403, so Studio can
never reach them even from loopback. Only liveness and docs answer without an identity.
"""

from __future__ import annotations

import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .caller_identity import CallerKind, LocalCallerIdentity

logger = logging.getLogger(__name__)

# Liveness + docs answer without a key, exactly like /health.AllowAnonymous().
_ALWAYS_PUBLIC = ("/health", "/docs", "/redoc", "/openapi.json")

# Routes only a service may call. `/extract` has no Studio caller (the orchestrator posts finished runs to it), so the
# operator is refused there. Every other route is shared with Studio screens (pins, providers, secret requirements)
# and carries references, never secret values. A test fails if a listed prefix guards no real route.
MACHINE_ONLY_PREFIXES: tuple[str, ...] = ("/extract",)


def _identity_for(expected_key: str | None, operator_networks, allowed_origins) -> LocalCallerIdentity:
    """Only the settings the caller named override the identity's own defaults."""
    overrides = {"operator_networks": operator_networks, "allowed_origins": allowed_origins}
    return LocalCallerIdentity(expected_key, **{name: value for name, value in overrides.items() if value is not None})


class ApiKeyAuthMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        *,
        expected_key: str | None,
        operator_networks: tuple[str, ...] | None = None,
        allowed_origins: tuple[str, ...] | None = None,
        machine_only_prefixes: tuple[str, ...] = MACHINE_ONLY_PREFIXES,
    ) -> None:
        super().__init__(app)
        self._expected_key = expected_key
        self._machine_only_prefixes = machine_only_prefixes
        self._identity = _identity_for(expected_key, operator_networks, allowed_origins)

    async def dispatch(self, request: Request, call_next):
        if self._is_public(request.url.path):
            return await call_next(request)
        if not self._expected_key:
            logger.error(
                "CONTEXT_SERVICE_API_KEY is not configured — refusing all authed requests."
            )
            return JSONResponse(status_code=503, content={"detail": "auth not configured"})
        return await self._admit(request, call_next)

    async def _admit(self, request: Request, call_next):
        caller = self._identity.resolve(request)
        if caller is CallerKind.ANONYMOUS:
            return JSONResponse(status_code=401, content={"detail": "missing or invalid credentials"})
        if caller is CallerKind.OPERATOR and self._is_machine_only(request.url.path):
            return JSONResponse(status_code=403, content={"detail": "machine-only route"})
        return await call_next(request)

    def _is_public(self, path: str) -> bool:
        return path in _ALWAYS_PUBLIC

    def _is_machine_only(self, path: str) -> bool:
        return any(path == p or path.startswith(p + "/") for p in self._machine_only_prefixes)
