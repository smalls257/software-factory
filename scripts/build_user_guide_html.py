#!/usr/bin/env python3
"""Build standalone self-contained docs/user-guide/user-guide.html.

Principles served:
- Buffer (Airplane Test): embeds CSS, JS, SVG, and lossless image data-URIs so
  the output HTML renders 100% offline with zero network dependencies.
- Sensor & Anchor: fails closed on missing screenshots, unresolved placeholders,
  or retired architecture vocabulary.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GUIDE_DIR = REPO_ROOT / "docs" / "user-guide"
SRC_DIR = GUIDE_DIR / "src"
SHOTS_DIR = GUIDE_DIR / "screenshots"
OUTPUT_HTML = GUIDE_DIR / "user-guide.html"
RETIRED_PATTERNS = (r"\bNext\.js\b", r"\bTemporal\b")


def main() -> int:
    playbooks = load_playbooks(SRC_DIR / "playbooks.json")
    cache_dir = Path(tempfile.gettempdir()) / "user-guide-webp-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    rendered = assemble_guide_html(playbooks, cache_dir)
    verify_rendered_bundle(rendered, expected_images=count_figures(playbooks))
    OUTPUT_HTML.write_text(rendered, encoding="utf-8")
    size_mb = OUTPUT_HTML.stat().st_size / (1024 * 1024)
    print(f"Built {OUTPUT_HTML.relative_to(REPO_ROOT)} ({size_mb:.2f} MB)")
    return 0


def assemble_guide_html(playbooks: list[dict], tmp_dir: Path) -> str:
    template = (SRC_DIR / "template.html").read_text(encoding="utf-8")
    css = (SRC_DIR / "styles.css").read_text(encoding="utf-8")
    js = (SRC_DIR / "app.js").read_text(encoding="utf-8")
    toc_html = "\n".join(render_toc_item(pb, i + 1) for i, pb in enumerate(playbooks))
    cards_html = "\n".join(render_playbook_card(pb, tmp_dir) for pb in playbooks)
    return (
        template.replace("{{INLINE_CSS}}", css)
        .replace("{{PLAYBOOKS_TOC}}", toc_html)
        .replace("{{PLAYBOOKS_HTML}}", cards_html)
        .replace("{{INLINE_JS}}", js)
    )


def load_playbooks(json_path: Path) -> list[dict]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"Expected non-empty playbook list in {json_path}")
    return data


def count_figures(playbooks: list[dict]) -> int:
    return sum(len(pb.get("figures", [])) for pb in playbooks)


def render_toc_item(playbook: dict, index: int) -> str:
    pb_id = html.escape(playbook["id"])
    num = f"3.{index:02d}"
    label = html.escape(playbook["tocLabel"])
    return (
        f'          <li><a class="toc-link" href="#{pb_id}">'
        f'<span class="toc-num">{num}</span><span>{label}</span></a></li>'
    )


def render_playbook_card(playbook: dict, tmp_dir: Path) -> str:
    steps_html = "\n".join(f"            <li>{html.escape(s)}</li>" for s in playbook["steps"])
    figs_html = "\n".join(render_figure(fig, tmp_dir) for fig in playbook["figures"])
    return (
        f'        <article id="{html.escape(playbook["id"])}" class="playbook-card" '
        f'data-keywords="{html.escape(playbook.get("keywords", ""))}">\n'
        f'          <div class="playbook-top">\n'
        f'            <span class="playbook-num">{html.escape(playbook["number"])}</span>\n'
        f'            <span class="playbook-workspace">{html.escape(playbook["workspace"])}</span>\n'
        f"          </div>\n"
        f'          <h3>{html.escape(playbook["title"])}</h3>\n'
        f'          <p class="playbook-summary">{html.escape(playbook["summary"])}</p>\n'
        f'          <div class="steps-box">\n'
        f'            <div class="steps-title">Operator Click-Path</div>\n'
        f'            <ol class="steps-list">\n{steps_html}\n            </ol>\n'
        f"          </div>\n"
        f'          <div class="why-callout"><strong>Why it matters:</strong> '
        f'{html.escape(playbook["whyItMatters"])}</div>\n'
        f'          <div class="figure-stack">\n{figs_html}\n          </div>\n'
        f"        </article>"
    )


def render_figure(fig: dict, tmp_dir: Path) -> str:
    data_uri = encode_screenshot_data_uri(SHOTS_DIR / fig["file"], tmp_dir)
    badges = "".join(f'<span class="callout-chip">{html.escape(c)}</span>' for c in fig["callouts"])
    title = html.escape(fig["title"])
    return (
        '            <figure class="shot-figure">\n'
        '              <div class="window-chrome">\n'
        '                <div class="window-dots" aria-hidden="true">'
        '<span class="window-dot"></span><span class="window-dot"></span><span class="window-dot"></span></div>\n'
        f'                <span class="window-url">{html.escape(fig["url"])}</span>\n'
        '                <button class="zoom-hint-btn" type="button">🔍 Inspect full size</button>\n'
        "              </div>\n"
        f'              <button class="shot-img-btn" type="button" aria-label="Zoom {title}">\n'
        f'                <img class="shot-img" src="{data_uri}" alt="{title}" loading="eager" />\n'
        "              </button>\n"
        '              <figcaption class="shot-caption">\n'
        '                <div class="shot-caption-head">'
        f'<span class="fig-badge">{html.escape(fig["figNum"])}</span>'
        f'<span class="shot-title">{title}</span></div>\n'
        f'                <p class="shot-desc">{html.escape(fig["caption"])}</p>\n'
        f'                <div class="callout-badges">{badges}</div>\n'
        "              </figcaption>\n"
        "            </figure>"
    )


def encode_screenshot_data_uri(src_png: Path, tmp_dir: Path) -> str:
    if not src_png.is_file() or src_png.stat().st_size == 0:
        raise FileNotFoundError(f"Missing or empty screenshot: {src_png}")
    digest = hashlib.sha256(src_png.read_bytes()).hexdigest()[:16]
    cwebp = shutil.which("cwebp")
    if cwebp:
        out_webp = tmp_dir / f"{src_png.stem}_{digest}.webp"
        if not out_webp.is_file():
            subprocess.run([cwebp, "-quiet", "-lossless", "-z", "6", str(src_png), "-o", str(out_webp)], check=True)
        payload = base64.b64encode(out_webp.read_bytes()).decode("ascii")
        return f"data:image/webp;base64,{payload}"
    out_png = tmp_dir / f"{src_png.stem}_{digest}_1920.png"
    if not out_png.is_file():
        subprocess.run(["/usr/bin/sips", "-Z", "1920", str(src_png), "--out", str(out_png)], check=True)
    payload = base64.b64encode(out_png.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{payload}"


def verify_rendered_bundle(html_text: str, expected_images: int) -> None:
    if "{{" in html_text or "}}" in html_text:
        raise RuntimeError("Unresolved template placeholder detected in rendered HTML")
    for pattern in RETIRED_PATTERNS:
        if re.search(pattern, html_text, flags=re.IGNORECASE):
            raise RuntimeError(f"Retired architecture term matched pattern: {pattern}")
    embedded_shots = len(re.findall(r'<img class="shot-img" src="data:image/', html_text))
    if embedded_shots != expected_images:
        raise RuntimeError(f"Expected {expected_images} embedded screenshots, found {embedded_shots}")


if __name__ == "__main__":
    sys.exit(main())
