#!/usr/bin/env python3
"""Run the Meta Tags Extractor Apify Actor and report metadata changes and SEO issues.

Standard library only. Used by the GitHub Action and usable as a CLI.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

DEFAULT_ENDPOINT = (
    "https://api.apify.com/v2/acts/"
    "benthepythondev~meta-tags-extractor/run-sync-get-dataset-items"
)
ACTOR_URL = "https://apify.com/benthepythondev/meta-tags-extractor"
DEFAULT_URLS = (
    "https://apify.com",
    "https://example.com",
    "https://www.python.org",
)
DEFAULT_MAX_URLS = 25
MAX_URLS_LIMIT = 200
STATIC_DATA_KEY = "metaTagsWatchSeen"
TITLE_MIN = 30
TITLE_MAX = 60
DESCRIPTION_MIN = 70
DESCRIPTION_MAX = 160
ISSUE_ORDER = (
    "fetch_failed",
    "missing_title",
    "title_too_short",
    "title_too_long",
    "missing_description",
    "description_too_short",
    "description_too_long",
    "missing_canonical",
    "canonical_mismatch",
    "noindex",
    "missing_og_title",
    "missing_og_image",
    "missing_twitter_card",
)
TRACKED_FIELDS = (
    "title",
    "description",
    "canonical_url",
    "robots",
    "og_title",
    "og_description",
    "og_image",
    "og_type",
    "og_url",
    "og_site_name",
    "twitter_card",
    "twitter_title",
    "twitter_description",
    "twitter_image",
    "alternates_text",
    "final_url",
    "status_code",
    "meta_tag_count",
)
SOCIAL_PREFIXES = ("og_", "twitter_")
CHANGE_DISPLAY = {
    "new": "new page",
    "title_changed": "title changed",
    "description_changed": "description changed",
    "canonical_changed": "canonical changed",
    "robots_changed": "robots directive changed",
    "social_changed": "Open Graph or Twitter Card changed",
    "alternates_changed": "hreflang or alternate links changed",
    "updated": "page metadata updated",
    "fetch_failed": "fetch failed",
    "recovered": "fetch recovered",
    "unchanged": "unchanged",
}


def clean(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).replace("\xa0", " ")).strip()


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from exc


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def norm_url(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not re.match(r"^https?://", text, re.I):
        text = "https://" + text
    return text


def page_key(value: object) -> str:
    url = norm_url(value)
    if not url:
        return ""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path or ""
    if path == "/":
        path = ""
    elif path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def compare_url(value: str) -> str:
    text = norm_url(value)
    if not text:
        return ""
    try:
        parts = urlsplit(text)
        scheme = parts.scheme.lower()
        netloc = parts.netloc.lower()
        if scheme == "http" and netloc.endswith(":80"):
            netloc = netloc[:-3]
        if scheme == "https" and netloc.endswith(":443"):
            netloc = netloc[:-4]
        path = parts.path or ""
        if path in ("", "/"):
            path = ""
        else:
            path = path.rstrip("/")
        return urlunsplit((scheme, netloc, path, parts.query, ""))
    except ValueError:
        return text.lower()


def parse_urls(value: object) -> list[str]:
    if isinstance(value, (list, tuple)):
        raw_items = list(value)
    else:
        raw_items = re.split(r"[\n,]+", str(value or ""))
    seen: set[str] = set()
    out: list[str] = []
    for raw in raw_items:
        url = norm_url(raw)
        if not url:
            continue
        key = page_key(url)
        if key in seen:
            continue
        seen.add(key)
        out.append(url)
    if not out:
        out = list(DEFAULT_URLS)
    return out


def build_input(urls: object = None, max_urls: object = DEFAULT_MAX_URLS) -> dict:
    try:
        cap = int(max_urls)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"maxUrls must be an integer between 1 and {MAX_URLS_LIMIT}") from exc
    if cap < 1:
        cap = DEFAULT_MAX_URLS
    cap = max(1, min(MAX_URLS_LIMIT, cap))
    parsed = parse_urls(urls if urls is not None else DEFAULT_URLS)
    return {"urls": parsed[:cap]}


def extract_rows(payload: object) -> list[dict]:
    rows: list[dict] = []
    entries = payload if isinstance(payload, list) else [payload]
    for entry in entries:
        if isinstance(entry, list):
            rows.extend(item for item in entry if isinstance(item, dict))
        elif isinstance(entry, dict):
            if entry.get("status") == "no_results" and "url" not in entry:
                continue
            if isinstance(entry.get("items"), list):
                rows.extend(item for item in entry["items"] if isinstance(item, dict))
            elif isinstance(entry.get("data"), list) and "url" not in entry:
                rows.extend(item for item in entry["data"] if isinstance(item, dict))
            else:
                rows.append(entry)
    return rows


def parse_row(row: dict, scraped_at: str) -> dict | None:
    raw_url = clean(row.get("url")) or clean(row.get("input"))
    url = norm_url(raw_url)
    if not url:
        return None
    input_url = norm_url(row.get("input")) or url
    final_url = clean(row.get("final_url"))
    domain = clean(row.get("domain")) or urlsplit(url).netloc
    error = clean(row.get("error"))
    status_raw = row.get("status_code")
    status_code = None
    if status_raw is not None and not isinstance(status_raw, bool):
        try:
            status_code = int(status_raw)
        except (TypeError, ValueError):
            status_code = None
    fetch_ok = not error and status_code is not None and 200 <= status_code < 400
    title = clean(row.get("title"))
    description = clean(row.get("description"))
    robots = clean(row.get("robots"))
    canonical_url = clean(row.get("canonical_url"))
    og = row.get("open_graph") if isinstance(row.get("open_graph"), dict) else {}
    twitter = row.get("twitter_card") if isinstance(row.get("twitter_card"), dict) else {}
    alternates = row.get("alternates") if isinstance(row.get("alternates"), list) else []
    alt_parts: list[str] = []
    hreflang_count = 0
    for alt in alternates:
        if not isinstance(alt, dict):
            continue
        href = clean(alt.get("href"))
        hreflang = clean(alt.get("hreflang"))
        if hreflang:
            hreflang_count += 1
        if hreflang and href:
            alt_parts.append(f"{hreflang}: {href}")
        elif href:
            alt_parts.append(href)
    alternates_text = "; ".join(alt_parts)
    meta_tags = row.get("meta_tags") if isinstance(row.get("meta_tags"), list) else []
    meta_tag_count_raw = row.get("meta_tag_count")
    try:
        meta_tag_count = int(meta_tag_count_raw) if meta_tag_count_raw is not None else len(meta_tags)
    except (TypeError, ValueError):
        meta_tag_count = len(meta_tags)
    issues: list[str] = []
    if not fetch_ok:
        issues = ["fetch_failed"]
    else:
        if not title:
            issues.append("missing_title")
        else:
            if len(title) < TITLE_MIN:
                issues.append("title_too_short")
            if len(title) > TITLE_MAX:
                issues.append("title_too_long")
        if not description:
            issues.append("missing_description")
        else:
            if len(description) < DESCRIPTION_MIN:
                issues.append("description_too_short")
            if len(description) > DESCRIPTION_MAX:
                issues.append("description_too_long")
        if not canonical_url:
            issues.append("missing_canonical")
        elif final_url and compare_url(canonical_url) != compare_url(final_url):
            issues.append("canonical_mismatch")
        robot_tokens = {token.strip().lower() for token in re.split(r"[\s,]+", robots) if token.strip()}
        if "noindex" in robot_tokens or "none" in robot_tokens:
            issues.append("noindex")
        if not clean(og.get("title")):
            issues.append("missing_og_title")
        if not clean(og.get("image")):
            issues.append("missing_og_image")
        if not clean(twitter.get("card")):
            issues.append("missing_twitter_card")
    issues = [code for code in ISSUE_ORDER if code in issues]
    return {
        "url": url,
        "input_url": input_url,
        "final_url": final_url,
        "domain": domain,
        "status_code": status_code,
        "title": title,
        "title_length": len(title) if title else 0,
        "description": description,
        "description_length": len(description) if description else 0,
        "robots": robots,
        "noindex": "noindex" in issues,
        "canonical_url": canonical_url,
        "canonical_matches_url": bool(
            canonical_url and final_url and compare_url(canonical_url) == compare_url(final_url)
        ),
        "og_title": clean(og.get("title")),
        "og_description": clean(og.get("description")),
        "og_image": clean(og.get("image")),
        "og_type": clean(og.get("type")),
        "og_url": clean(og.get("url")),
        "og_site_name": clean(og.get("site_name")),
        "twitter_card": clean(twitter.get("card")),
        "twitter_title": clean(twitter.get("title")),
        "twitter_description": clean(twitter.get("description")),
        "twitter_image": clean(twitter.get("image")),
        "alternates_count": len(alternates),
        "hreflang_count": hreflang_count,
        "alternates_text": alternates_text,
        "meta_tag_count": meta_tag_count,
        "issues": issues,
        "issue_count": len(issues),
        "issues_text": ", ".join(issues),
        "error": error,
        "fetch_ok": fetch_ok,
        "source": "meta-tags-extractor",
        "scraped_at": scraped_at,
        "change_type": "new",
        "changed_fields": "",
        "previous_values": "{}",
        "first_seen": scraped_at,
        "last_seen": scraped_at,
    }


def parse_rows(payload: object, scraped_at: str) -> list[dict]:
    rows: list[dict] = []
    by_key: dict[str, int] = {}
    for raw in extract_rows(payload):
        parsed = parse_row(raw, scraped_at)
        if not parsed:
            continue
        key = page_key(parsed["url"])
        if key in by_key:
            index = by_key[key]
            if not rows[index]["fetch_ok"] and parsed["fetch_ok"]:
                rows[index] = parsed
            continue
        by_key[key] = len(rows)
        rows.append(parsed)
    return rows


def snapshot_values(row: dict) -> dict:
    return {field: row.get(field) for field in TRACKED_FIELDS}


def empty_snapshot(scraped_at: str) -> dict:
    entry = {field: None for field in TRACKED_FIELDS}
    entry.update({"failed": False, "error": "", "first_seen": scraped_at, "last_seen": scraped_at})
    return entry


def changes_text(values: dict) -> str:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def detect_changes(
    rows: list[dict],
    seen: dict,
    scraped_at: str,
    include_unchanged: bool = False,
) -> tuple[list[dict], dict]:
    emitted: list[dict] = []
    next_seen = copy.deepcopy(seen)
    for row in rows:
        key = page_key(row["url"])
        previous = next_seen.get(key)
        if not row["fetch_ok"]:
            if previous is None:
                entry = empty_snapshot(scraped_at)
                entry.update({"failed": True, "error": row["error"] or "fetch failed", "last_seen": scraped_at})
                next_seen[key] = entry
                out = dict(row)
                out.update(
                    {
                        "change_type": "fetch_failed",
                        "changed_fields": "",
                        "previous_values": "{}",
                        "first_seen": scraped_at,
                        "last_seen": scraped_at,
                    }
                )
                emitted.append(out)
                continue
            previous_failed = bool(previous.get("failed"))
            previous_error = clean(previous.get("error"))
            current_error = row["error"] or "fetch failed"
            if previous_failed and previous_error == current_error:
                previous["last_seen"] = scraped_at
                continue
            entry = copy.deepcopy(previous)
            entry.update({"failed": True, "error": current_error, "last_seen": scraped_at})
            next_seen[key] = entry
            out = dict(row)
            out.update(
                {
                    "change_type": "fetch_failed",
                    "changed_fields": "error",
                    "previous_values": changes_text({"error": previous_error}),
                    "first_seen": previous.get("first_seen", scraped_at),
                    "last_seen": scraped_at,
                }
            )
            emitted.append(out)
            continue

        current = snapshot_values(row)
        if previous is None:
            entry = dict(current)
            entry.update(
                {
                    "failed": False,
                    "error": "",
                    "first_seen": scraped_at,
                    "last_seen": scraped_at,
                }
            )
            next_seen[key] = entry
            out = dict(row)
            out.update(
                {
                    "change_type": "new",
                    "changed_fields": "",
                    "previous_values": "{}",
                    "first_seen": scraped_at,
                    "last_seen": scraped_at,
                }
            )
            emitted.append(out)
            continue

        changed_fields = [
            field for field in TRACKED_FIELDS if current.get(field) != previous.get(field)
        ]
        previous_failed = bool(previous.get("failed"))
        first_seen = previous.get("first_seen", scraped_at)
        if previous_failed:
            change_type = "recovered"
        elif not changed_fields:
            change_type = "unchanged"
        elif "title" in changed_fields:
            change_type = "title_changed"
        elif "description" in changed_fields:
            change_type = "description_changed"
        elif "canonical_url" in changed_fields:
            change_type = "canonical_changed"
        elif "robots" in changed_fields:
            change_type = "robots_changed"
        elif any(field.startswith(SOCIAL_PREFIXES) for field in changed_fields):
            change_type = "social_changed"
        elif "alternates_text" in changed_fields:
            change_type = "alternates_changed"
        else:
            change_type = "updated"

        entry = dict(current)
        entry.update(
            {
                "failed": False,
                "error": "",
                "first_seen": first_seen,
                "last_seen": scraped_at,
            }
        )
        next_seen[key] = entry
        if change_type == "unchanged" and not include_unchanged:
            continue
        previous_values = {field: previous.get(field) for field in changed_fields}
        out = dict(row)
        out.update(
            {
                "change_type": change_type,
                "changed_fields": ", ".join(changed_fields),
                "previous_values": changes_text(previous_values),
                "first_seen": first_seen,
                "last_seen": scraped_at,
            }
        )
        emitted.append(out)
    return emitted, next_seen


def summarize(emitted: list[dict], pages_audited: int) -> dict:
    counts = {
        "count": len(emitted),
        "new_count": 0,
        "changed_count": 0,
        "failed_count": 0,
        "recovered_count": 0,
        "unchanged_count": 0,
        "pages_audited": pages_audited,
        "pages_with_issues": 0,
        "total_issue_count": 0,
    }
    changed_types = {
        "title_changed",
        "description_changed",
        "canonical_changed",
        "robots_changed",
        "social_changed",
        "alternates_changed",
        "updated",
    }
    for row in emitted:
        change_type = row["change_type"]
        if change_type == "new":
            counts["new_count"] += 1
        elif change_type in changed_types:
            counts["changed_count"] += 1
        elif change_type == "fetch_failed":
            counts["failed_count"] += 1
        elif change_type == "recovered":
            counts["recovered_count"] += 1
        elif change_type == "unchanged":
            counts["unchanged_count"] += 1
        if row.get("issue_count"):
            counts["pages_with_issues"] += 1
            counts["total_issue_count"] += int(row["issue_count"])
    counts["change_count"] = (
        counts["new_count"]
        + counts["changed_count"]
        + counts["failed_count"]
        + counts["recovered_count"]
    )
    return counts


def build_subject(counts: dict, emitted: list[dict]) -> str:
    pages = counts["pages_audited"]
    page_word = "page" if pages == 1 else "pages"
    if counts["change_count"] == 0:
        if counts["unchanged_count"]:
            return f"SEO metadata audit: {pages} {page_word}, 0 changes"
        return "SEO metadata: 0 changes"
    changes = counts["change_count"]
    change_word = "change" if changes == 1 else "changes"
    return f"SEO metadata watch: {changes} {change_word} across {pages} {page_word}"


def display_value(row: dict, field: str) -> str:
    if field == "error":
        value = row.get("error", "")
    else:
        value = row.get(field, "")
    if value is None or value == "":
        return "(none)"
    return str(value)


def build_digest(emitted: list[dict], counts: dict, subject: str, scraped_at: str) -> str:
    lines = [subject, ""]
    if not emitted:
        lines.append(f"Pages audited: {counts['pages_audited']}. No new pages, metadata changes or fetch failures.")
    for index, row in enumerate(emitted, 1):
        lines.append(f"{index}. {row['url']}")
        lines.append(f"   change: {CHANGE_DISPLAY.get(row['change_type'], row['change_type'])}")
        changed_fields = row.get("changed_fields") or ""
        if changed_fields:
            lines.append(f"   changed fields: {changed_fields}")
            try:
                previous = json.loads(row.get("previous_values") or "{}")
            except json.JSONDecodeError:
                previous = {}
            for field in [part.strip() for part in changed_fields.split(",") if part.strip()]:
                lines.append(
                    f"   {field}: {display_value(previous, field)} -> {display_value(row, field)}"
                )
        lines.append(
            f"   title: {row['title'] or '(none)'} ({row['title_length']} chars)"
        )
        lines.append(
            f"   description: {row['description'] or '(none)'} ({row['description_length']} chars)"
        )
        lines.append(f"   canonical: {row['canonical_url'] or '(none)'}")
        lines.append(f"   robots: {row['robots'] or '(none)'}")
        lines.append(
            f"   og title: {row['og_title'] or '(none)'} | og image: {row['og_image'] or '(none)'}"
        )
        lines.append(
            f"   twitter card: {row['twitter_card'] or '(none)'} | hreflang: {row['hreflang_count']}"
        )
        lines.append(f"   issues: {row['issues_text'] or 'none'}")
        if row.get("error"):
            lines.append(f"   error: {row['error']}")
    lines.extend(
        [
            "",
            "Metadata extracted from public HTML by the Meta Tags Extractor Actor "
            f"({ACTOR_URL}).",
            f"Processed {scraped_at}. Local checks: title {TITLE_MIN}-{TITLE_MAX} chars, "
            f"description {DESCRIPTION_MIN}-{DESCRIPTION_MAX} chars, canonical, robots, "
            "Open Graph, Twitter Card and hreflang. No JavaScript rendering.",
            f"Powered by {ACTOR_URL}",
        ]
    )
    return "\n".join(lines)


def request_rows(endpoint: str, payload: dict, token: str, probe: bool = False) -> list[dict]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "meta-tags-extractor-n8n-workflow/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if probe:
        headers["X-IE-Probe"] = "1"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            body = resp.read().decode("utf-8")
            status = resp.status
            if status not in (200, 201):
                raise RuntimeError(f"Apify API answered HTTP {status}")
            if not body.strip():
                return []
            parsed = json.loads(body)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Apify API answered HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Apify API request failed: {exc.reason}") from exc
    if isinstance(parsed, dict) and parsed.get("error"):
        raise RuntimeError(f"Apify API error: {parsed['error']}")
    if not isinstance(parsed, (list, dict)):
        raise RuntimeError("Apify API returned an unexpected response")
    return parsed


def load_state(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    seen = data.get(STATIC_DATA_KEY) if isinstance(data, dict) else {}
    return seen if isinstance(seen, dict) else {}


def save_state(path: str, seen: dict, scraped_at: str) -> None:
    if not path:
        return
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({STATIC_DATA_KEY: seen, "updated_at": scraped_at}, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def write_text(path: str, text: str) -> str:
    if not path:
        return ""
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def write_github_output(path: str, values: dict[str, str]) -> None:
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            safe = str(value).replace("\r", "").replace("\n", "\\n")
            handle.write(f"{key}={safe}\n")


def read_urls_file(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8") as handle:
        return [line.strip() for line in handle if line.strip() and not line.strip().startswith("#")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Meta Tags Extractor Actor and report metadata changes.")
    parser.add_argument("--urls", default=os.environ.get("META_TAGS_URLS", ""))
    parser.add_argument("--urls-file", default="")
    parser.add_argument("--max-urls", default=os.environ.get("META_TAGS_MAX_URLS", str(DEFAULT_MAX_URLS)))
    parser.add_argument("--include-unchanged", action="store_true", default=env_bool("META_TAGS_INCLUDE_UNCHANGED"))
    parser.add_argument("--state-file", default=os.environ.get("META_TAGS_STATE_FILE", "meta-tags-state.json"))
    parser.add_argument("--output", default=os.environ.get("META_TAGS_OUTPUT_PATH", "meta-tags-rows.json"))
    parser.add_argument("--digest-output", default=os.environ.get("META_TAGS_DIGEST_PATH", "meta-tags-digest.txt"))
    parser.add_argument("--github-output", default="")
    parser.add_argument("--token", default=os.environ.get("APIFY_TOKEN", ""))
    parser.add_argument("--endpoint", default=os.environ.get("META_TAGS_ENDPOINT", DEFAULT_ENDPOINT))
    parser.add_argument("--now", default=None, help="Override the scraped_at timestamp for tests (ISO 8601)")
    parser.add_argument("--probe", action="store_true", help="Add the X-IE-Probe header for live QA checks")
    parser.add_argument("--dry-run", action="store_true", help="Print the Actor input and parsed URLs without a request")
    args = parser.parse_args(argv)

    raw_urls: object = args.urls
    if args.urls_file:
        try:
            raw_urls = read_urls_file(args.urls_file)
        except OSError as exc:
            print(f"Cannot read urls file: {exc}", file=sys.stderr)
            return 2
    if not raw_urls or (isinstance(raw_urls, str) and not raw_urls.strip()):
        raw_urls = os.environ.get("META_TAGS_URLS", "")
    try:
        payload = build_input(raw_urls, args.max_urls)
    except ValueError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(
            json.dumps(
                {
                    "endpoint": args.endpoint,
                    "input": payload,
                    "state_file": args.state_file,
                    "include_unchanged": args.include_unchanged,
                },
                indent=2,
            )
        )
        return 0

    if not args.token:
        print("Set APIFY_TOKEN or pass --token", file=sys.stderr)
        return 2

    scraped_at = args.now or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    try:
        response = request_rows(args.endpoint, payload, args.token, probe=args.probe)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    rows = parse_rows(response, scraped_at)
    if args.state_file:
        seen = load_state(args.state_file)
        emitted, next_seen = detect_changes(rows, seen, scraped_at, include_unchanged=args.include_unchanged)
        save_state(args.state_file, next_seen, scraped_at)
    else:
        emitted, _ = detect_changes(rows, {}, scraped_at, include_unchanged=args.include_unchanged)
    counts = summarize(emitted, len(rows))
    subject = build_subject(counts, emitted)
    digest = build_digest(emitted, counts, subject, scraped_at)
    output_path = write_text(args.output, json.dumps(emitted, indent=2, ensure_ascii=False) + "\n")
    digest_path = write_text(args.digest_output, digest + "\n")

    print(digest)
    if output_path:
        print(f"\nSaved {len(emitted)} row(s) to {output_path}")
    if args.github_output:
        write_github_output(
            args.github_output,
            {
                "count": str(counts["count"]),
                "change_count": str(counts["change_count"]),
                "new_count": str(counts["new_count"]),
                "changed_count": str(counts["changed_count"]),
                "failed_count": str(counts["failed_count"]),
                "recovered_count": str(counts["recovered_count"]),
                "unchanged_count": str(counts["unchanged_count"]),
                "pages_audited": str(counts["pages_audited"]),
                "pages_with_issues": str(counts["pages_with_issues"]),
                "total_issue_count": str(counts["total_issue_count"]),
                "subject": subject,
                "digest": digest,
                "output_path": output_path,
                "digest_path": digest_path,
            },
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
