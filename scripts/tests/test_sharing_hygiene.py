"""Nothing personal ships in the tracked tree, and the docs state the trust model (security sweep F-26, F-27).

Violations prevented: Forensic Coding in reverse (the owner's home paths, memory files and
hostnames are noise to every other reader, and one hostname was a *shipped default* that would
send repository content to whoever owns that name), and a Paper Tiger docs set (a quickstart
that works while silently exposing port 3000 and the Docker socket).

Method: ask git which files are tracked, so an ignored local file can never mask a violation.

Limit, stated plainly: this scan reads text and PNG metadata chunks. It cannot see a name rasterized into
the pixels of a PNG (the user-guide screenshots) and it cannot see commit authors. Screenshots are covered by the capture-time alias layer
(scripts/_user_guide_demo_alias.mjs) plus a manual look at every recapture (docs/sharing.md); history is covered by sharing
only the parentless export from scripts/export_shareable_commit.sh, never this branch or its PR.
"""
import os
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Migrations are scanned like everything else: they re-run on every start (no ledger), their seeds are
# INSERT ... ON CONFLICT DO NOTHING, so a neutral seed changes only fresh databases.
APPLIED_HISTORY: tuple[str, ...] = ()
# The operator's own accounts, machines and name are read from a file OUTSIDE the repo, one regex per
# line, so a public tree never spells (or encodes) the names it forbids. Without the file only the
# generic home-path rule applies; the operator who shares keeps the file (docs/sharing.md).
IDENTIFIERS_FILE = Path(os.environ.get(
    "FACTORY_PERSONAL_IDENTIFIERS_FILE", Path.home() / ".config/software-factory/personal-identifiers.txt"))


def _personal_pattern(path: Path) -> re.Pattern | None:
    lines = [line.strip() for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []
    return re.compile("|".join(lines), re.I) if lines else None


PERSONAL = _personal_pattern(IDENTIFIERS_FILE)
# Case-sensitive on purpose: "/users/{id}" is a REST route, a capitalized Users directory is a macOS home. Bracketed so this file does not match itself.
HOME_PATH = re.compile(r"/[U]sers/(?!\$)")
FAKE_KEY_BODY = re.compile(r"^[A-Za-z0-9+/=]{40,}$", re.M)


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True)
    return [p for p in out.stdout.splitlines() if (REPO / p).is_file()]


def _text(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8", errors="ignore")


def test_no_agent_memory_or_captured_output_is_tracked():
    offenders = [p for p in _tracked()
                 if "/memory/" in p or p.startswith(".claude/projects/") or p.endswith("test_output.txt")]
    assert offenders == []


def _personal_offenders(paths: list[str]) -> list[str]:
    checked = [p for p in paths if not p.startswith(APPLIED_HISTORY)]
    return [p for p in checked if (PERSONAL and PERSONAL.search(_text(p))) or HOME_PATH.search(_text(p))]


def test_no_personal_name_path_or_host_is_tracked_anywhere_including_migrations():
    assert _personal_offenders(_tracked()) == []


def test_the_scan_fails_on_a_planted_hit(tmp_path, monkeypatch):
    planted = {"org.txt": "Acme-Private-Org/repo", "home.txt": "/Us" + "ers/someone/x", "host.txt": "BUILD-RIG-7"}
    for name, body in planted.items():
        (tmp_path / name).write_text(body)
    identifiers = tmp_path / "ids.txt"
    identifiers.write_text("acme-private-org\nbuild-rig-7\n")
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
    monkeypatch.setattr(sys.modules[__name__], "PERSONAL", _personal_pattern(identifiers))
    assert _personal_offenders(list(planted)) == sorted(planted, key=list(planted).index)
    (tmp_path / "ok.txt").write_text("example-org/health-api and /users/{id}")
    assert _personal_offenders(["ok.txt"]) == []


def test_the_model_host_url_has_no_shipped_default():
    compose = _text("docker-compose.yml")
    assert re.search(r"LLAMA_CPP_URL: \"?\$\{LLAMA_CPP_URL:\?", compose), "must be a required variable"
    assert re.search(r"^LLAMA_CPP_URL=\S+", _text(".env.example"), re.M)


def test_the_example_app_key_is_not_a_key():
    body = _text("docs/examples/software-factory.pem.example")
    assert not FAKE_KEY_BODY.search(body), "a base64 body is what secret scanners flag"


_TEXT_CHUNKS = {b"tEXt", b"zTXt", b"iTXt", b"eXIf"}


def _png_metadata(data: bytes) -> list[str]:
    """Decoded text of every metadata chunk; a screenshot tool can stamp a hostname or user into these."""
    found, offset = [], 8
    while offset + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[offset:offset + 8])
        body = data[offset + 8:offset + 8 + length]
        if kind in _TEXT_CHUNKS:
            found.append(_decoded(body))
        offset += 12 + length
    return found


def _decoded(body: bytes) -> str:
    """The chunk as text, plus any deflate stream that starts just after a NUL (zTXt after its method byte, iTXt after its keywords)."""
    pieces = [body]
    for nul in (i for i, byte in enumerate(body) if byte == 0):
        for start in (nul + 1, nul + 2):
            try:
                pieces.append(zlib.decompress(body[start:]))
            except zlib.error:
                continue
    return " ".join(piece.decode("utf-8", errors="ignore").replace("\x00", " ") for piece in pieces)


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _png_offenders(paths: list[str]) -> list[str]:
    return [p for p in paths if p.endswith(".png")
            and any((PERSONAL and PERSONAL.search(t)) or HOME_PATH.search(t) for t in _png_metadata((REPO / p).read_bytes()))]


def test_no_tracked_png_carries_a_personal_name_in_its_metadata():
    assert _png_offenders(_tracked()) == []


def test_the_png_metadata_scan_fails_on_planted_chunks(tmp_path, monkeypatch):
    signature = b"\x89PNG\r\n\x1a\n"
    plain = signature + _chunk(b"tEXt", b"Software\x00capture-tool")
    named = signature + _chunk(b"tEXt", b"Author\x00" + b"your" + b"-user is " + b"/Us" + b"ers/someone")
    packed = signature + _chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(b"host BUILD-RIG-7"))
    for name, data in {"plain.png": plain, "named.png": named, "packed.png": packed}.items():
        (tmp_path / name).write_bytes(data)
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
    identifiers = tmp_path / "ids.txt"
    identifiers.write_text("build-rig-7\n")
    monkeypatch.setattr(sys.modules[__name__], "PERSONAL", _personal_pattern(identifiers))
    assert _png_offenders(["plain.png", "named.png", "packed.png"]) == ["named.png", "packed.png"]


def test_the_sharing_doc_forbids_pushing_the_branch_and_names_the_export():
    doc = _text("docs/sharing.md")
    assert "Never push this branch" in doc and "scripts/export_shareable_commit.sh" in doc
    assert "docs/sharing.md" in _text("SECURITY.md")
