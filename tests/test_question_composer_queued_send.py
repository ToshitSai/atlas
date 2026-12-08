"""Playwright component tests for QuestionComposer queued-send cancellation,
delayed uploads, retry, Enter/Send button, and draft preservation.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def composer_bundle_html(tmp_path_factory):
    build_dir = tmp_path_factory.mktemp("qc_harness")
    entry = build_dir / "harness.jsx"
    out_js = build_dir / "harness.bundle.js"
    html_file = build_dir / "index.html"

    entry.write_text(
        """
import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import QuestionComposer from %s;

window.__submits = [];
window.__failSend = false;

function Harness() {
  const [errorFeedback, setErrorFeedback] = useState(null);
  const handleSubmit = (msg, onSuccess, opts) => {
    window.__submits.push({ msg, opts });
    if (window.__failSend) {
      setErrorFeedback('Send failed');
      return;
    }
    setErrorFeedback(null);
    if (onSuccess) onSuccess();
  };
  return (
    <div>
      <QuestionComposer
        onSubmit={handleSubmit}
        backendConnected={true}
        connectionState="CONNECTED"
        errorFeedback={errorFeedback}
      />
      <div data-testid="submit-count">{window.__submits.length}</div>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<Harness />);
"""
        % json.dumps(str(ROOT / "src" / "components" / "QuestionComposer.jsx")),
        encoding="utf-8",
    )

    import os
    esbuild_cmd = str(ROOT / "node_modules" / ".bin" / ("esbuild.cmd" if Path("C:/").exists() else "esbuild"))
    env = dict(os.environ, NODE_PATH=str(ROOT / "node_modules"))
    subprocess.run(
        [
            esbuild_cmd,
            str(entry),
            "--bundle",
            f"--outfile={out_js}",
            "--format=iife",
            "--jsx=automatic",
            "--loader:.js=jsx",
            "--define:import.meta.env={}",
        ],
        env=env,
        check=True,
    )

    bundle_code = out_js.read_text(encoding="utf-8")
    html_file.write_text(
        f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" /><title>QuestionComposer Test</title></head>
<body>
  <div id="root"></div>
  <script>{bundle_code}</script>
</body>
</html>""",
        encoding="utf-8",
    )
    return html_file.as_uri()


def _install_mock_upload_route(page):
    pending_routes = []
    next_mode = {"fail_once": False, "counter": 0}

    def handle_files(route):
        if next_mode["fail_once"]:
            next_mode["fail_once"] = False
            route.fulfill(
                status=500,
                content_type="application/json",
                body=json.dumps({"detail": "Transient upload failure", "stage": "uploading"}),
            )
            return
        pending_routes.append(route)

    page.route("**/api/files", handle_files)

    def resolve_next(filename="doc.txt"):
        assert pending_routes, "No pending upload route to resolve"
        r = pending_routes.pop(0)
        next_mode["counter"] += 1
        doc_id = f"doc-test-{next_mode['counter']}"
        r.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "id": doc_id,
                "filename": filename,
                "status": "ready",
                "stage": "ready",
                "chunks": 1,
                "is_image": False,
            }),
        )
        return doc_id

    return pending_routes, next_mode, resolve_next


def test_question_composer_queued_send_cancel_retry_and_enter_send(composer_bundle_html):
    import asyncio
    import sys
    prev_policy = asyncio.get_event_loop_policy() if sys.platform == "win32" else None
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    try:
        with sync_playwright() as p:
            _run_composer_playwright_checks(p, composer_bundle_html)
    finally:
        if prev_policy is not None:
            asyncio.set_event_loop_policy(prev_policy)


def _launch_browser(p):
    for opts in ({"headless": True, "channel": "msedge"}, {"headless": True, "channel": "chrome"}, {"headless": True}):
        try:
            return p.chromium.launch(**opts)
        except Exception:
            continue
    return p.chromium.launch(headless=True)


def _run_composer_playwright_checks(p, composer_bundle_html):
        browser = _launch_browser(p)
        page = browser.new_page()
        pending_routes, next_mode, resolve_next = _install_mock_upload_route(page)

        page.goto(composer_bundle_html)
        textarea = page.get_by_label("Research question input")
        file_input = page.locator('input[type="file"]')

        # 1. Unchanged queued request via Enter sends exactly once with exact document_id
        file_input.set_input_files({"name": "alpha.txt", "mimeType": "text/plain", "buffer": b"alpha"})
        textarea.fill("Analyze alpha")
        textarea.press("Enter")
        page.get_by_text("Waiting for attachment to finish processing").wait_for()
        assert page.evaluate("window.__submits.length") == 0

        doc_id_1 = resolve_next("alpha.txt")
        page.wait_for_function("window.__submits.length === 1")
        submits = page.evaluate("window.__submits")
        assert submits[0]["msg"] == "Analyze alpha"
        assert submits[0]["opts"]["attachments"][0]["document_id"] == doc_id_1
        assert textarea.input_value() == ""

        # 2. Unchanged queued request via Send button sends exactly once
        file_input.set_input_files({"name": "beta.txt", "mimeType": "text/plain", "buffer": b"beta"})
        textarea.fill("Analyze beta")
        page.get_by_label("Send question").click()
        page.get_by_text("Waiting for attachment to finish processing").wait_for()
        doc_id_2 = resolve_next("beta.txt")
        page.wait_for_function("window.__submits.length === 2")
        assert page.evaluate("window.__submits[1].opts.attachments[0].document_id") == doc_id_2

        # 3. Editing draft while upload is pending cancels queued send and preserves draft
        file_input.set_input_files({"name": "gamma.txt", "mimeType": "text/plain", "buffer": b"gamma"})
        textarea.fill("Initial draft")
        textarea.press("Enter")
        page.get_by_text("Waiting for attachment to finish processing").wait_for()
        textarea.fill("Edited draft")
        page.get_by_text("Queued send canceled because you edited the draft").wait_for()

        doc_id_3 = resolve_next("gamma.txt")
        page.get_by_text("✓ Ready").wait_for()
        page.wait_for_timeout(150)
        assert page.evaluate("window.__submits.length") == 2  # NOT auto-submitted
        assert textarea.input_value() == "Edited draft"

        page.get_by_label("Send question").click()
        page.wait_for_function("window.__submits.length === 3")
        assert page.evaluate("window.__submits[2].msg") == "Edited draft"
        assert page.evaluate("window.__submits[2].opts.attachments[0].document_id") == doc_id_3

        # 4. Removing an attachment while queued cancels send and preserves draft + remaining file
        file_input.set_input_files([
            {"name": "keep.txt", "mimeType": "text/plain", "buffer": b"keep"},
            {"name": "drop.txt", "mimeType": "text/plain", "buffer": b"drop"},
        ])
        textarea.fill("Keep one file")
        page.get_by_label("Send question").click()
        page.get_by_text("Waiting for attachment to finish processing").wait_for()

        # Remove second attachment (drop.txt) while uploads are still pending
        page.locator('button[title="Remove attachment"]').nth(1).click()
        page.get_by_text("Queued send canceled because an attachment was removed").wait_for()
        doc_id_keep = resolve_next("keep.txt")
        if pending_routes:
            resolve_next("drop.txt")
        page.get_by_text("✓ Ready").wait_for()
        page.wait_for_timeout(150)
        assert page.evaluate("window.__submits.length") == 3
        assert textarea.input_value() == "Keep one file"

        page.get_by_label("Send question").click()
        page.wait_for_function("window.__submits.length === 4")
        assert len(page.evaluate("window.__submits[3].opts.attachments")) == 1
        assert page.evaluate("window.__submits[3].opts.attachments[0].document_id") == doc_id_keep

        # 5. Failed upload -> retry -> failed send preserves draft and attachment
        next_mode["fail_once"] = True
        file_input.set_input_files({"name": "retry.txt", "mimeType": "text/plain", "buffer": b"retry"})
        textarea.fill("Retry draft")
        page.get_by_text("Failed (uploading)").wait_for()
        page.get_by_label("Send question").click()
        page.get_by_text("Please retry or remove the failed attachment before sending.").wait_for()
        assert textarea.input_value() == "Retry draft"

        page.get_by_role("button", name="Retry").click()
        resolve_next("retry.txt")
        page.get_by_text("✓ Ready").wait_for()

        page.evaluate("window.__failSend = true")
        page.get_by_label("Send question").click()
        page.wait_for_function("window.__submits.length === 5")
        page.get_by_text("Send failed").wait_for()
        assert textarea.input_value() == "Retry draft"
        page.get_by_text("retry.txt").wait_for()

        browser.close()
