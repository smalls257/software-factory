"""Real docker build + push against the compose registry. Slow; @compose-gated."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from factory.blueprints.catalog_node_runner import run_catalog_node


class _NoSecrets:
    async def resolve_plaintext(self, *, run_id: str, refs: list[str]) -> dict[str, str]:
        return {}

    async def resolve_plaintext_optional(
        self, *, run_id: str, refs: list[str]
    ) -> dict[str, str]:
        return {}


@pytest.mark.compose
def test_build_pushes_image_visible_to_registry(compose_stack, tmp_path):
    ctx_dir = tmp_path / "src"
    ctx_dir.mkdir()
    (ctx_dir / "Dockerfile").write_text("FROM scratch\nLABEL plan=3a\n")

    final = asyncio.run(run_catalog_node(
        catalog_name="build_docker_image",
        params={
            "context_path": str(ctx_dir),
            "registry": "localhost:5000",
            "image": "plan3a-test",
            "tag": "v1",
        },
        lifecycle_context_json=json.dumps({"commit_sha": "ignored"}),
        run_id="r-build",
        secret_resolver=_NoSecrets(),
    ))
    assert final["artifact_ref"] == "localhost:5000/plan3a-test:v1"

    resp = httpx.get(f"{compose_stack.registry_url}/v2/plan3a-test/tags/list",
                     timeout=10)
    assert resp.status_code == 200
    assert "v1" in resp.json().get("tags", [])
