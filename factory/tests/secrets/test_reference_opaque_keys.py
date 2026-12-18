"""A bare high-entropy key is refused under any env key; long model ids and session ids are not.

Mirrors context-service/tests/test_secret_refs_opaque_keys.py (same lists, the worker's import path).
Fake keys are computed, not typed, so no scanner mistakes a fixture for a real credential.
"""
import base64
import hashlib
import json

import pytest

from factory.secrets.reference import secret_literal_problem

_BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _base62(seed: str, length: int) -> str:
    digest = int.from_bytes(hashlib.sha512(seed.encode()).digest(), "big")
    return "".join(_BASE62[(digest >> (6 * i)) % 62] for i in range(length))


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _jwt(seed: str) -> str:
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64url(json.dumps({"sub": seed, "iat": 1700000000}).encode())
    return f"{header}.{payload}.{_b64url(hashlib.sha256(seed.encode()).digest())}"


REAL_SHAPED_MODEL_IDS = [
    "Acme2.5-Coder-32B-Instruct-GGUF-q4_k_m",
    "some-org/model-name-v2-2024-11-20",
    "acme3-coder-30b-a3b-instruct-fp8-dynamic",
    "meta-llama/Llama-3.3-70B-Instruct-Turbo-Free",
    "acme-chat-3-5-large-20241022",
    "acme.chat-3-5-large-20241022-v2:0",
    "acme-4o-2024-11-20",
    "Acme3-Coder-480B-A35B-Instruct-FP8-Dynamic-Long-Context",
    "Beta-R1-Distill-Acme-32B-Japanese-Instruct-q8_0-GGUF-v2",
    "unsloth_Acme3Coder30BA3BInstruct_UD_Q4_K_XL_GGUF_v2_2025",
    "0123456789abcdef0123456789abcdef",
    "123e4567-e89b-12d3-a456-426614174000",
]

FAKE_KEYS = {
    "base62-40": _base62("a", 40),
    "base62-64": _base62("b", 64),
    "sk-shaped": "sk-" + _base62("c", 48),
    "sk-project-shaped": "sk-proj-" + _base62("d", 60),
    "jwt-shaped": _jwt("e"),
    "hex-64": hashlib.sha256(b"f").hexdigest(),
    "hex-128": hashlib.sha512(b"g").hexdigest(),
}


@pytest.mark.parametrize("model_id", REAL_SHAPED_MODEL_IDS)
@pytest.mark.parametrize("key", ["PI_MODEL", "NOTE"])
def test_a_real_shaped_model_or_session_id_is_not_a_secret(key, model_id):
    assert secret_literal_problem(key, model_id) is None


@pytest.mark.parametrize("shape", sorted(FAKE_KEYS))
@pytest.mark.parametrize("key", ["PI_MODEL", "NOTE"])
def test_a_fake_key_shape_is_refused_under_a_non_secret_name(key, shape):
    problem = secret_literal_problem(key, FAKE_KEYS[shape])
    assert problem is not None and key in problem and FAKE_KEYS[shape] not in problem
