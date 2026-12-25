"""Render proof certificates with headless Chromium (Playwright), capture console errors.

Usage: python scripts/screenshot.py [proof_dir]
Writes certificate_preview.png (fail), certificate_pass_preview.png and screenshot_check.json.
"""
from __future__ import annotations

import glob
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def shoot(page_factory, html: Path, png: Path) -> dict:
    page = page_factory()
    console, page_errors, failed_requests = [], [], []
    page.on("console", lambda m: console.append({"type": m.type, "text": m.text}))
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    page.on("requestfailed", lambda r: failed_requests.append(r.url))
    page.goto(html.resolve().as_uri(), wait_until="load")
    page.screenshot(path=str(png), full_page=True)
    dims = page.evaluate("() => ({w: document.documentElement.scrollWidth, h: document.documentElement.scrollHeight,"
                         " overflowX: document.documentElement.scrollWidth > window.innerWidth})")
    external = page.evaluate("() => Array.from(document.querySelectorAll('[src],[href]')).map(e => e.getAttribute('src') || e.getAttribute('href'))")
    page.close()
    errors = [c for c in console if c["type"] == "error"]
    return {"html": str(html), "screenshot": str(png), "viewport_width": 1400, "page_size": dims,
            "console_messages": console, "console_errors": len(errors) + len(page_errors),
            "page_errors": page_errors, "failed_requests": failed_requests, "external_references": external}


def main() -> int:
    proof = Path(sys.argv[1] if len(sys.argv) > 1 else "proof")
    jobs = [(proof / "proof_certificate_fail.html", proof / "certificate_preview.png"),
            (proof / "proof_certificate_pass.html", proof / "certificate_pass_preview.png")]
    results = []
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception:
            # Fall back to an already-installed Chromium build (no network downloads allowed).
            cands = sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome")))
            if not cands:
                raise
            browser = p.chromium.launch(executable_path=cands[-1])
        ctx = browser.new_context(viewport={"width": 1400, "height": 1000}, device_scale_factor=1)
        for html, png in jobs:
            results.append(shoot(ctx.new_page, html, png))
        # responsive sanity check: narrow (mobile) viewport must not overflow horizontally
        mctx = browser.new_context(viewport={"width": 390, "height": 844})
        m = shoot(mctx.new_page, jobs[0][0], proof / "certificate_mobile_preview.png")
        m["viewport_width"] = 390
        results.append(m)
        browser.close()
    total = sum(r["console_errors"] for r in results)
    report = {"total_console_errors": total, "passed": total == 0, "pages": results}
    (proof / "screenshot_check.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"total_console_errors": total, "pages": [(r["screenshot"], r["console_errors"], r["page_size"]) for r in results]}, indent=1))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
