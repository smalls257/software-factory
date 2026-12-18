#!/usr/bin/env python3
"""A stand-in for the `gh` CLI that runs each "Codespace" as a local Docker container.

The Codespaces sandbox driver (factory/agent_workspace/codespaces.py) talks to GitHub only through
`gh codespace create|ssh|delete|list` and `gh auth status`. This answers those verbs the way GitHub
does, closely enough to drive a real run end to end without creating (or paying for) a Codespace:

- create: refuses a branch the repo does not have (as GitHub does), then starts the default
  Codespaces image with the repo cloned at /workspaces/<repo>, owned by the `codespace` user, and
  the token in /workspaces/.codespaces/shared/.env, where a real Codespace keeps it.
- ssh: runs the remote command as `codespace`, stdin passed through; `-R port:host:port` becomes a
  forwarder inside the container, so the Codespace's localhost:port reaches host:port.
- delete / list: remove and list the containers this tool made.
- FAKE_CODESPACE_POST_CREATE, when set, runs in the new Codespace as its user, as a repo
  devcontainer's postCreateCommand would (for example, to install the `claude` CLI).

Install it ahead of the real `gh` on the worker's PATH. Needs the docker CLI and GITHUB_TOKEN.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys

IMAGE = os.environ.get("FAKE_CODESPACE_IMAGE", "mcr.microsoft.com/devcontainers/universal:2")
LABEL = "factory.fake-codespace"
USER = "codespace"
SHARED_ENV = "/workspaces/.codespaces/shared/.env"


def main(argv: list[str]) -> int:
    if argv[:2] == ["auth", "status"]:
        return 0 if os.environ.get("GITHUB_TOKEN") else _fail("not logged in: GITHUB_TOKEN is unset")
    verbs = {"create": create, "ssh": ssh, "delete": delete, "list": list_codespaces}
    if len(argv) < 2 or argv[0] != "codespace" or argv[1] not in verbs:
        return _fail(f"fake gh does not emulate: gh {' '.join(argv)}")
    return verbs[argv[1]](argv[2:])


def create(args: list[str]) -> int:
    opts = _options(args)
    slug, name = opts["-R"], opts["--display-name"]
    branch = opts.get("-b") or _default_branch(slug)  # as gh does when -b is left out
    if not _branch_exists(slug, branch):
        return _fail(f"error creating codespace: branch {branch!r} not found in {slug}")
    _docker("run", "-d", "--name", name, "--label", LABEL, "--add-host", "host.docker.internal:host-gateway",
            "--entrypoint", "sleep", IMAGE, "infinity")
    repo_dir = f"/workspaces/{slug.split('/')[1]}"
    _as_root(name, f"mkdir -p /workspaces/.codespaces/shared && "
                   f"printf 'GITHUB_TOKEN=%s\\n' \"$T\" > {SHARED_ENV} && chown -R {USER} /workspaces",
             env={"T": _token()})
    _as_user(name, f"git clone -q -b {branch} https://x-access-token:$T@github.com/{slug}.git {repo_dir} && "
                   f"git -C {repo_dir} remote set-url origin https://github.com/{slug}.git && "
                   "git config --global credential.helper "
                   "'!f() { echo username=x-access-token; echo password=$GITHUB_TOKEN; }; f'",
             env={"T": _token()})
    if post_create := os.environ.get("FAKE_CODESPACE_POST_CREATE"):
        _as_user(name, f"bash -lc {shlex.quote(post_create)}", env={})  # a devcontainer's postCreateCommand
    print(name)
    return 0


def ssh(args: list[str]) -> int:
    name, rest = args[args.index("-c") + 1], args[args.index("--") + 1:]
    forwards = [rest[i + 1] for i, word in enumerate(rest) if word == "-R"]
    remote = rest[-1]
    for spec in forwards:
        _start_forwarder(name, spec)
    os.execvp("docker", ["docker", "exec", "-i", "-u", USER, "-w", "/", name, "sh", "-c", remote])


def delete(args: list[str]) -> int:
    _docker("rm", "-f", _options(args)["-c"])
    return 0


def list_codespaces(_args: list[str]) -> int:
    names = _docker("ps", "-a", "--filter", f"label={LABEL}", "--format", "{{.Names}}").split()
    print(json.dumps([{"name": n, "displayName": n} for n in names]))
    return 0


_FORWARDER = """
import socket, sys, threading
port, host, target = int(sys.argv[1]), sys.argv[2], int(sys.argv[3])
def pipe(a, b):
    try:
        while (data := a.recv(65536)):
            b.sendall(data)
    finally:
        b.close()
server = socket.socket(); server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", port)); server.listen(64)
while True:
    client, _ = server.accept(); upstream = socket.create_connection((host, target))
    threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
    threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()
"""


def _start_forwarder(name: str, spec: str) -> None:
    """ssh -R port:host:port: the Codespace's loopback port reaches host:port on the client's side."""
    port, host, target = spec.split(":")
    listening = subprocess.run(["docker", "exec", name, "sh", "-c", f"ss -ltn | grep -q ':{port} '"]).returncode == 0
    if not listening:
        _docker("exec", "-d", name, "python3", "-c", _FORWARDER, port, host, target)


def _default_branch(slug: str) -> str:
    url = f"https://x-access-token:{_token()}@github.com/{slug}.git"
    head = subprocess.run(["git", "ls-remote", "--symref", url, "HEAD"], capture_output=True, text=True).stdout
    return head.split("refs/heads/", 1)[1].split()[0]


def _branch_exists(slug: str, branch: str) -> bool:
    url = f"https://x-access-token:{_token()}@github.com/{slug}.git"
    found = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", url, branch], capture_output=True)
    return found.returncode == 0


def _options(args: list[str]) -> dict[str, str]:
    return {args[i]: args[i + 1] for i in range(len(args) - 1) if args[i].startswith("-")}


def _token() -> str:
    return os.environ.get("GH_TOKEN") or os.environ["GITHUB_TOKEN"]


def _as_root(name: str, script: str, env: dict[str, str]) -> None:
    _docker("exec", *_env_flags(env), "-u", "root", name, "sh", "-c", script)


def _as_user(name: str, script: str, env: dict[str, str]) -> None:
    _docker("exec", *_env_flags(env), "-u", USER, name, "sh", "-c", script)


def _env_flags(env: dict[str, str]) -> list[str]:
    os.environ.update(env)
    return [flag for key in env for flag in ("-e", key)]


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        raise SystemExit(done.returncode)
    return done.stdout


def _fail(message: str) -> int:
    sys.stderr.write(message + "\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
