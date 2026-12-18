"""Shared test helpers for sandbox integration tests."""

import subprocess


def write_into_sandbox(container_id: str, content: str, dest: str) -> None:
    """Mount text content inside a --read-only sandbox container.

    docker cp is daemon-rejected on read-only containers; docker exec writes
    via stdin to a tmpfs path the sandbox user owns.
    """
    subprocess.run(
        ["docker", "exec", "-i", container_id, "sh", "-c", f"cat > {dest}"],
        input=content, capture_output=True, text=True, check=True,
    )
