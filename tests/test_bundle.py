#!/usr/bin/env python3
"""Offline tests for the Meta Tags Extractor SEO Watch n8n workflow, GitHub Action runner and bundle."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOW_PATH = ROOT / "workflows" / "meta-tags-watch.json"
ACTION_PATH = ROOT / "action.yml"
RUNNER_PATH = ROOT / "scripts" / "run_meta_tags_watch.py"
ACTOR_URL = "https://apify.com/benthepythondev/meta-tags-extractor"
RAW_ROWS = json.loads((ROOT / "examples" / "raw-run.json").read_text(encoding="utf-8"))
REAL_ROWS = json.loads((ROOT / "examples" / "real-run.json").read_text(encoding="utf-8"))
NOW = "2026-12-19T09:26:09Z"
PROHIBITED = (
    "github.io",
    "stripe.com",
    "gumroad.com",
    "rapidapi.com",
    "api.market",
    "mcpize",
    "paypal.com",
    "lemonsqueezy",
    "apify_api_",
    "listingrail",
)


def load_runner():
    spec = importlib.util.spec_from_file_location("run_meta_tags_watch", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def run_once(payload, state, scraped_at=NOW, include_unchanged=False):
    runner = load_runner()
    rows = runner.parse_rows(payload, scraped_at)
    emitted, next_state = runner.detect_changes(rows, state, scraped_at, include_unchanged=include_unchanged)
    counts = runner.summarize(emitted, len(rows))
    subject = runner.build_subject(counts, emitted)
    digest = runner.build_digest(emitted, counts, subject, scraped_at)
    return rows, emitted, next_state, counts, subject, digest


class WorkflowBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        cls.nodes = {node["name"]: node for node in cls.workflow["nodes"]}
        cls.runner = load_runner()

    def test_workflow_shape(self):
        self.assertEqual(self.workflow["name"], "Watch SEO meta tags with Slack and Google Sheets")
        self.assertFalse(self.workflow["active"])
        self.assertEqual(self.workflow["settings"]["executionOrder"], "v1")
        self.assertEqual(self.workflow["versionId"], "meta-tags-watch-v1")
        expected = {
            "Daily schedule",
            "Set watch settings",
            "Run Meta Tags Extractor",
            "Compare metadata snapshot",
            "Send Slack digest",
            "Split page rows",
            "Append to Google Sheets",
        }
        self.assertTrue(expected.issubset(self.nodes))
        self.assertEqual(
            self.workflow["connections"]["Daily schedule"]["main"][0][0]["node"],
            "Set watch settings",
        )
        self.assertEqual(
            self.workflow["connections"]["Set watch settings"]["main"][0][0]["node"],
            "Run Meta Tags Extractor",
        )
        self.assertEqual(
            self.workflow["connections"]["Run Meta Tags Extractor"]["main"][0][0]["node"],
            "Compare metadata snapshot",
        )
        targets = [
            row["node"]
            for row in self.workflow["connections"]["Compare metadata snapshot"]["main"][0]
        ]
        self.assertEqual(targets, ["Send Slack digest", "Split page rows"])
        self.assertEqual(
            self.workflow["connections"]["Split page rows"]["main"][0][0]["node"],
            "Append to Google Sheets",
        )

    def test_notes_and_no_embedded_credentials(self):
        notes = [node for node in self.workflow["nodes"] if node["type"] == "n8n-nodes-base.stickyNote"]
        self.assertGreaterEqual(len(notes), 5)
        all_text = json.dumps(self.workflow)
        self.assertIn(ACTOR_URL, all_text)
        self.assertNotIn('"credentials"', all_text)
        self.assertNotIn("apify_api_", all_text)
        self.assertIn("Authorization: Bearer YOUR_APIFY_TOKEN", all_text)
        self.assertIn("metaTagsWatchSeen", all_text)
        self.assertIn("maxUrls", all_text)
        self.assertIn("JavaScript", all_text)
        self.assertIn("Powered by", all_text)
        for node in self.workflow["nodes"]:
            self.assertIn("position", node)
            self.assertIn("typeVersion", node)

    def test_set_node_matches_defaults(self):
        assignments = {
            row["name"]: row
            for row in self.nodes["Set watch settings"]["parameters"]["assignments"]["assignments"]
        }
        expected = {
            "urls": "string",
            "maxUrls": "number",
            "includeUnchanged": "string",
            "slackWebhookUrl": "string",
        }
        self.assertEqual(set(assignments), set(expected))
        for name, kind in expected.items():
            self.assertEqual(assignments[name]["type"], kind)
        self.assertIn("https://apify.com", assignments["urls"]["value"])
        self.assertIn("https://example.com", assignments["urls"]["value"])
        self.assertIn("https://www.python.org", assignments["urls"]["value"])
        self.assertEqual(assignments["maxUrls"]["value"], 25)
        self.assertEqual(assignments["includeUnchanged"]["value"], "false")
        self.assertIn("hooks.slack.com/services/REPLACE", assignments["slackWebhookUrl"]["value"])

    def test_http_node_maps_inputs_to_actor(self):
        node = self.nodes["Run Meta Tags Extractor"]
        params = node["parameters"]
        self.assertEqual(params["method"], "POST")
        self.assertEqual(
            params["url"],
            "https://api.apify.com/v2/acts/benthepythondev~meta-tags-extractor/run-sync-get-dataset-items",
        )
        self.assertEqual(params["authentication"], "genericCredentialType")
        self.assertEqual(params["genericAuthType"], "httpHeaderAuth")
        self.assertEqual(params["contentType"], "raw")
        self.assertEqual(params["rawContentType"], "application/json")
        self.assertIn("$json.urls", params["body"])
        self.assertIn("$json.maxUrls", params["body"])
        self.assertIn("JSON.stringify", params["body"])
        self.assertIn("api.apify.com", params["url"])

    def test_slack_and_sheets_nodes(self):
        slack = self.nodes["Send Slack digest"]["parameters"]
        self.assertEqual(slack["method"], "POST")
        self.assertEqual(slack["url"], "={{ $json.slackWebhookUrl }}")
        self.assertIn("$json.digest", slack["jsonBody"])
        sheets = self.nodes["Append to Google Sheets"]["parameters"]
        self.assertEqual(sheets["operation"], "append")
        self.assertEqual(sheets["documentId"]["value"], "REPLACE_GOOGLE_SHEET_ID")
        self.assertEqual(sheets["sheetName"]["value"], "SEO Metadata Watch")
        split = self.nodes["Split page rows"]["parameters"]
        self.assertEqual(split["fieldToSplitOut"], "changes")

    def test_action_metadata(self):
        text = ACTION_PATH.read_text(encoding="utf-8")
        self.assertIn("using: composite", text)
        self.assertIn("apify_token", text)
        self.assertIn("github.action_path", text)
        self.assertIn("run_meta_tags_watch.py", text)
        for name in (
            "urls:",
            "max_urls:",
            "include_unchanged:",
            "state_path:",
            "output_path:",
            "digest_path:",
        ):
            self.assertIn(name, text)
        for output in (
            "count:",
            "change_count:",
            "new_count:",
            "changed_count:",
            "failed_count:",
            "recovered_count:",
            "pages_audited:",
            "pages_with_issues:",
            "digest:",
        ):
            self.assertIn(output, text)
        self.assertIn("default: meta-tags-rows.json", text)
        self.assertNotIn("meta-tags-watch.json", (ROOT / ".gitignore").read_text(encoding="utf-8"))

    def test_build_input_maps_urls_and_caps(self):
        payload = self.runner.build_input(
            "apify.com, https://example.com\nhttps://apify.com/ # duplicate\nHTTPS://WWW.PYTHON.ORG",
            max_urls=2,
        )
        self.assertEqual(payload["urls"], ["https://apify.com", "https://example.com"])
        payload = self.runner.build_input("", max_urls=0)
        self.assertEqual(payload["urls"], list(self.runner.DEFAULT_URLS))
        payload = self.runner.build_input("https://one.example, https://two.example", max_urls=999)
        self.assertEqual(len(payload["urls"]), 2)
        with self.assertRaises(ValueError):
            self.runner.build_input("https://apify.com", max_urls="abc")

    def test_real_run_parse_and_issues(self):
        rows, emitted, state, counts, subject, digest = run_once(RAW_ROWS, {})
        self.assertEqual(len(rows), 3)
        self.assertEqual(counts["new_count"], 3)
        self.assertEqual(counts["change_count"], 3)
        self.assertEqual(counts["pages_with_issues"], 2)
        self.assertEqual(subject, "SEO metadata watch: 3 changes across 3 pages")
        apify, example, python = emitted
        self.assertEqual(apify["url"], "https://apify.com")
        self.assertEqual(apify["title"], "Apify: Marketplace of ready-to-run tools for AI")
        self.assertEqual(apify["title_length"], 47)
        self.assertEqual(apify["description_length"], 143)
        self.assertEqual(apify["canonical_url"], "https://apify.com")
        self.assertTrue(apify["canonical_matches_url"])
        self.assertEqual(apify["robots"], "index,follow")
        self.assertEqual(apify["twitter_card"], "summary_large_image")
        self.assertEqual(apify["issues"], [])
        self.assertEqual(apify["change_type"], "new")
        self.assertEqual(example["issues"], [
            "title_too_short",
            "missing_description",
            "missing_canonical",
            "missing_og_title",
            "missing_og_image",
            "missing_twitter_card",
        ])
        self.assertEqual(example["description"], "")
        self.assertEqual(python["issues"], [
            "title_too_short",
            "description_too_short",
            "missing_canonical",
            "missing_twitter_card",
        ])
        self.assertIn("Powered by " + ACTOR_URL, digest)
        self.assertIn("Processed 2026-12-19T09:26:09Z", digest)
        self.assertIn("1. https://apify.com", digest)
        self.assertIn("change: new page", digest)
        self.assertIn("issues: title_too_short, missing_description", digest)
        self.assertEqual(emitted, REAL_ROWS)
        self.assertEqual(len(state[self.runner.STATIC_DATA_KEY] if self.runner.STATIC_DATA_KEY in state else state), 3)

    def test_second_run_is_quiet(self):
        _, _, state, _, _, _ = run_once(RAW_ROWS, {})
        rows, emitted, state, counts, subject, digest = run_once(RAW_ROWS, state)
        self.assertEqual(emitted, [])
        self.assertEqual(counts["change_count"], 0)
        self.assertEqual(subject, "SEO metadata: 0 changes")
        self.assertIn("Pages audited: 3", digest)
        rows, emitted, state, counts, subject, digest = run_once(
            RAW_ROWS, state, include_unchanged=True
        )
        self.assertEqual(len(emitted), 3)
        self.assertTrue(all(row["change_type"] == "unchanged" for row in emitted))
        self.assertEqual(counts["change_count"], 0)
        self.assertEqual(counts["unchanged_count"], 3)
        self.assertEqual(subject, "SEO metadata audit: 3 pages, 0 changes")

    def test_metadata_change_types_and_previous_values(self):
        base = copy.deepcopy(RAW_ROWS)
        _, _, state, _, _, _ = run_once(base, {})

        changed = copy.deepcopy(base)
        changed[0]["title"] = "A new Apify title for testing"
        _, emitted, _, counts, _, digest = run_once([changed[0]], state)
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0]["change_type"], "title_changed")
        self.assertEqual(emitted[0]["changed_fields"], "title")
        self.assertEqual(json.loads(emitted[0]["previous_values"])["title"], base[0]["title"])
        self.assertIn("title: Apify: Marketplace of ready-to-run tools for AI -> A new Apify title for testing", digest)
        self.assertEqual(counts["changed_count"], 1)

        _, _, state2, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["description"] = "A different description"
        _, emitted, _, _, _, _ = run_once([changed[0]], state2)
        self.assertEqual(emitted[0]["change_type"], "description_changed")
        self.assertIn("description", emitted[0]["changed_fields"])

        _, _, state3, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["canonical_url"] = "https://apify.com/other"
        _, emitted, _, _, _, digest = run_once([changed[0]], state3)
        self.assertEqual(emitted[0]["change_type"], "canonical_changed")
        self.assertIn("canonical_mismatch", emitted[0]["issues"])
        self.assertIn("canonical_url: https://apify.com -> https://apify.com/other", digest)

        _, _, state4, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["robots"] = "noindex,nofollow"
        _, emitted, _, _, _, _ = run_once([changed[0]], state4)
        self.assertEqual(emitted[0]["change_type"], "robots_changed")
        self.assertIn("noindex", emitted[0]["issues"])

        _, _, state5, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["open_graph"]["image"] = "https://apify.com/new-og.png"
        _, emitted, _, _, _, digest = run_once([changed[0]], state5)
        self.assertEqual(emitted[0]["change_type"], "social_changed")
        self.assertEqual(emitted[0]["changed_fields"], "og_image")
        self.assertIn("og_image:", digest)

        _, _, state6, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["twitter_card"]["card"] = "summary"
        _, emitted, _, _, _, _ = run_once([changed[0]], state6)
        self.assertEqual(emitted[0]["change_type"], "social_changed")
        self.assertEqual(emitted[0]["changed_fields"], "twitter_card")

        _, _, state7, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["alternates"] = [{"href": "https://example.com/de", "hreflang": "de"}]
        _, emitted, _, _, _, _ = run_once([changed[0]], state7)
        self.assertEqual(emitted[0]["change_type"], "alternates_changed")
        self.assertEqual(emitted[0]["hreflang_count"], 1)
        self.assertEqual(emitted[0]["alternates_text"], "de: https://example.com/de")

        _, _, state8, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["meta_tag_count"] = 28
        _, emitted, _, _, _, _ = run_once([changed[0]], state8)
        self.assertEqual(emitted[0]["change_type"], "updated")
        self.assertEqual(emitted[0]["changed_fields"], "meta_tag_count")

        _, _, state9, _, _, _ = run_once(base, {})
        changed = copy.deepcopy(base)
        changed[0]["title"] = "Changed title first"
        changed[0]["description"] = "Changed description second"
        _, emitted, _, _, _, _ = run_once([changed[0]], state9)
        self.assertEqual(emitted[0]["change_type"], "title_changed")
        self.assertEqual(emitted[0]["changed_fields"], "title, description")
        previous = json.loads(emitted[0]["previous_values"])
        self.assertEqual(set(previous), {"title", "description"})

    def test_fetch_failed_repeated_failure_error_change_and_recovery(self):
        base = copy.deepcopy(RAW_ROWS)
        _, _, state, _, _, _ = run_once(base, {})
        failed = copy.deepcopy(base[0])
        failed.update({
            "final_url": None,
            "status_code": None,
            "title": None,
            "description": None,
            "robots": None,
            "canonical_url": None,
            "open_graph": {},
            "twitter_card": {},
            "alternates": [],
            "meta_tag_count": 0,
            "error": "ConnectError: timeout",
        })
        _, emitted, state, counts, _, digest = run_once([failed], state)
        self.assertEqual(emitted[0]["change_type"], "fetch_failed")
        self.assertEqual(emitted[0]["issues"], ["fetch_failed"])
        self.assertEqual(emitted[0]["changed_fields"], "error")
        self.assertEqual(emitted[0]["title"], "")
        self.assertIn("error: (none) -> ConnectError: timeout", digest)
        self.assertIn("change: fetch failed", digest)
        self.assertEqual(counts["failed_count"], 1)
        # Snapshot keeps the last good metadata while the page is failing.
        snapshot = list(state.values())[0]
        self.assertTrue(snapshot["failed"])
        self.assertEqual(snapshot["title"], base[0]["title"])

        _, emitted, state, _, subject, _ = run_once([failed], state)
        self.assertEqual(emitted, [])
        self.assertEqual(subject, "SEO metadata: 0 changes")

        failed2 = copy.deepcopy(failed)
        failed2["error"] = "TimeoutError: read timed out"
        _, emitted, state, _, _, digest = run_once([failed2], state)
        self.assertEqual(emitted[0]["change_type"], "fetch_failed")
        self.assertEqual(json.loads(emitted[0]["previous_values"])["error"], "ConnectError: timeout")
        self.assertIn("error: ConnectError: timeout -> TimeoutError: read timed out", digest)

        _, emitted, state, counts, _, digest = run_once(base, state)
        self.assertEqual(emitted[0]["change_type"], "recovered")
        self.assertEqual(emitted[0]["changed_fields"], "")
        self.assertEqual(emitted[0]["issues"], [])
        self.assertIn("change: fetch recovered", digest)
        self.assertEqual(counts["recovered_count"], 1)
        self.assertFalse(list(state.values())[0]["failed"])

    def test_new_failed_page_and_no_results(self):
        failed = {
            "input": "https://broken.example",
            "url": "https://broken.example",
            "final_url": None,
            "domain": "broken.example",
            "status_code": None,
            "title": None,
            "description": None,
            "robots": None,
            "canonical_url": None,
            "open_graph": {},
            "twitter_card": {},
            "alternates": [],
            "meta_tags": [],
            "meta_tag_count": 0,
            "error": "ConnectError: refused",
        }
        _, emitted, state, counts, _, _ = run_once([failed], {})
        self.assertEqual(emitted[0]["change_type"], "fetch_failed")
        self.assertEqual(emitted[0]["changed_fields"], "")
        self.assertEqual(counts["failed_count"], 1)
        _, emitted, state, _, _, _ = run_once([{"status": "no_results"}], state)
        self.assertEqual(emitted, [])
        self.assertEqual(len(state), 1)
        _, emitted, state, _, _, _ = run_once([], state)
        self.assertEqual(emitted, [])
        self.assertEqual(len(state), 1)

    def test_duplicate_urls_prefer_successful_row(self):
        failed = copy.deepcopy(RAW_ROWS[1])
        failed.update({"status_code": None, "final_url": None, "error": "timeout"})
        ok = copy.deepcopy(RAW_ROWS[1])
        rows = self.runner.parse_rows([failed, ok], NOW)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["fetch_ok"])

    def test_runner_cli_against_mock_apify_endpoint(self):
        seen_headers = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8")
                seen_headers["auth"] = self.headers.get("Authorization")
                seen_headers["probe"] = self.headers.get("X-IE-Probe")
                seen_headers["body"] = json.loads(body)
                if self.path == "/fail":
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'{"error":"boom"}')
                    return
                payload = json.dumps(RAW_ROWS).encode("utf-8")
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = pathlib.Path(tmp)
                state_path = tmp_path / "state.json"
                output_path = tmp_path / "rows.json"
                digest_path = tmp_path / "digest.txt"
                github_output = tmp_path / "github_output.txt"
                cmd = [
                    sys.executable,
                    str(RUNNER_PATH),
                    "--urls",
                    "https://apify.com, https://example.com, https://www.python.org",
                    "--max-urls",
                    "25",
                    "--token",
                    "test-token",
                    "--endpoint",
                    f"http://127.0.0.1:{port}/run",
                    "--state-file",
                    str(state_path),
                    "--output",
                    str(output_path),
                    "--digest-output",
                    str(digest_path),
                    "--github-output",
                    str(github_output),
                    "--now",
                    NOW,
                    "--probe",
                ]
                result = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(seen_headers["auth"], "Bearer test-token")
                self.assertEqual(seen_headers["probe"], "1")
                self.assertEqual(
                    seen_headers["body"],
                    {"urls": ["https://apify.com", "https://example.com", "https://www.python.org"]},
                )
                rows = json.loads(output_path.read_text(encoding="utf-8"))
                self.assertEqual(len(rows), 3)
                self.assertEqual(rows[0]["change_type"], "new")
                digest = digest_path.read_text(encoding="utf-8")
                self.assertIn("SEO metadata watch: 3 changes across 3 pages", digest)
                self.assertIn("Powered by " + ACTOR_URL, digest)
                github_text = github_output.read_text(encoding="utf-8")
                self.assertIn("new_count=3", github_text)
                self.assertIn("pages_audited=3", github_text)
                state = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(len(state["metaTagsWatchSeen"]), 3)
                self.assertIn("updated_at", state)

                second = subprocess.run(
                    [part for part in cmd if part != "--probe"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertEqual(json.loads(output_path.read_text(encoding="utf-8")), [])
                self.assertIn("SEO metadata: 0 changes", second.stdout)

                failed = subprocess.run(
                    [
                        sys.executable,
                        str(RUNNER_PATH),
                        "--urls",
                        "https://apify.com",
                        "--token",
                        "test-token",
                        "--endpoint",
                        f"http://127.0.0.1:{port}/fail",
                        "--state-file",
                        str(state_path),
                        "--output",
                        str(output_path),
                        "--digest-output",
                        str(digest_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(failed.returncode, 1)
                self.assertIn("HTTP 500", failed.stderr)
                state_after = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(state_after, state)

                dry = subprocess.run(
                    [sys.executable, str(RUNNER_PATH), "--dry-run", "--max-urls", "2"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(dry.returncode, 0, dry.stderr)
                payload = json.loads(dry.stdout)["input"]
                self.assertEqual(payload["urls"], ["https://apify.com", "https://example.com"])
        finally:
            server.shutdown()
            server.server_close()

    def test_committed_snapshot_matches_actor_contract(self):
        snapshot = json.loads((ROOT / "data" / "actor.json").read_text(encoding="utf-8"))
        self.assertEqual(snapshot["actor"], "benthepythondev/meta-tags-extractor")
        self.assertEqual(snapshot["actor_id"], "6n06NoTVc5q96umDJ")
        self.assertEqual(snapshot["store_url"], ACTOR_URL)
        self.assertEqual(snapshot["mcp_url"], "https://mcp.apify.com/?tools=benthepythondev/meta-tags-extractor")
        self.assertEqual(snapshot["input_schema"]["properties"], ["urls"])
        self.assertEqual(snapshot["input_schema"]["urls_default"], ["https://apify.com"])
        events = {event["event"]: event for event in snapshot["pricing_events"]}
        self.assertEqual(events["apify-actor-start"]["price_usd"], 0.00005)
        self.assertEqual(events["apify-default-dataset-item"]["price_usd"], 0.0015)
        self.assertEqual(events["apify-default-dataset-item"]["tier_prices_usd"]["GOLD"], 0.0012)
        self.assertIn("from $1.20 / 1,000 results", snapshot["store_price_label"])

    def test_docs_research_and_launch_files(self):
        listing = (ROOT / "docs" / "listing-research.md").read_text(encoding="utf-8")
        launch = (ROOT / "docs" / "launch-plan.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
        for heading in ("# Listing research:", "## Search terms", "## Rivals", "## Applied", "## Feature baseline", "## AI search (GEO/AEO)"):
            self.assertIn(heading, listing)
        self.assertIn("# Launch week:", launch)
        self.assertIn("## Measure", launch)
        self.assertIn(ACTOR_URL, readme)
        self.assertIn("Import from File", readme)
        self.assertIn("## FAQ", readme)
        self.assertIn("GitHub Action", readme)
        self.assertIn(ACTOR_URL, llms)
        self.assertIn("## Key facts", llms)
        self.assertIn("Workflow file", llms)

    def test_no_prohibited_links_or_credentials(self):
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or "tests" in path.parts:
                continue
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for bad in PROHIBITED:
                self.assertNotIn(bad, text.lower(), f"prohibited text {bad!r} in {path.relative_to(ROOT)}")
            if path.suffix != ".json":
                self.assertNotIn("\u2014", text, f"em dash in {path.relative_to(ROOT)}")
                self.assertNotIn("\u2013", text, f"en dash in {path.relative_to(ROOT)}")
        self.assertNotIn("apify_api_", WORKFLOW_PATH.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
