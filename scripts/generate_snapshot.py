#!/usr/bin/env python3
"""Fetch public Apify Store metadata, pricing and input schema, then write or check data/actor.json."""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import urllib.request
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "actor.json"
API_URL = "https://api.apify.com/v2/acts/benthepythondev~meta-tags-extractor"
BUILD_URL = API_URL + "/builds/default"
ACTOR_URL = "https://apify.com/benthepythondev/meta-tags-extractor"


def _get_json(url: str) -> dict:
    headers = {"User-Agent": "meta-tags-extractor-n8n-workflow/1.0", "X-IE-Probe": "1"}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def _get_text(url: str) -> str:
    headers = {"User-Agent": "meta-tags-extractor-n8n-workflow/1.0", "X-IE-Probe": "1"}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _event_tiers(event: dict) -> dict[str, float]:
    tiers = event.get("eventTieredPricingUsd") or {}
    out: dict[str, float] = {}
    for name, tier in tiers.items():
        if isinstance(tier, dict) and tier.get("tieredEventPriceUsd") is not None:
            out[name] = tier["tieredEventPriceUsd"]
    if not out and event.get("eventPriceUsd") is not None:
        out["FREE"] = event["eventPriceUsd"]
    return out


def _event_price(event: dict) -> float | None:
    tiers = _event_tiers(event)
    return tiers.get("FREE")


def _events(info: dict | None) -> list[dict]:
    if not info or info.get("pricingModel") != "PAY_PER_EVENT":
        return []
    out = []
    for name, event in ((info.get("pricingPerEvent") or {}).get("actorChargeEvents") or {}).items():
        out.append(
            {
                "event": name,
                "price_usd": _event_price(event),
                "tier_prices_usd": _event_tiers(event),
                "title": event.get("eventTitle"),
                "is_one_time": bool(event.get("isOneTimeEvent")),
                "is_primary": bool(event.get("isPrimaryEvent")),
            }
        )
    return sorted(out, key=lambda row: row["event"])


def fetch_actor() -> dict:
    data = _get_json(API_URL)["data"]
    build = _get_json(BUILD_URL)["data"]
    schema = build.get("inputSchema")
    if isinstance(schema, str):
        schema = json.loads(schema)
    props = (schema or {}).get("properties") or {}
    urls_prop = props.get("urls") or {}

    markdown = _get_text(ACTOR_URL + ".md")
    price_match = re.search(r"from \$[\d.,]+ / [\d,]+ [a-z ]+", markdown)
    price_label = price_match.group(0) if price_match else None

    now = datetime.now(timezone.utc)
    active = None
    upcoming = None
    for info in data.get("pricingInfos") or []:
        started = info.get("startedAt")
        if not started or info.get("pricingModel") != "PAY_PER_EVENT":
            continue
        when = _parse_dt(started)
        if when <= now:
            if active is None or when > active[0]:
                active = (when, info)
        elif upcoming is None or when < upcoming[0]:
            upcoming = (when, info)

    return {
        "actor": "benthepythondev/meta-tags-extractor",
        "actor_id": data.get("id"),
        "name": data.get("name"),
        "title": data.get("title"),
        "description": data.get("description"),
        "categories": data.get("categories") or [],
        "store_url": ACTOR_URL,
        "markdown_url": ACTOR_URL + ".md",
        "mcp_url": "https://mcp.apify.com/?tools=benthepythondev/meta-tags-extractor",
        "store_price_label": price_label,
        "pricing_events": _events(active[1] if active else None),
        "upcoming_pricing": {
            "starts_at": upcoming[0].isoformat().replace("+00:00", "Z"),
            "events": _events(upcoming[1]),
        }
        if upcoming
        else None,
        "input_schema": {
            "properties": sorted(props.keys()),
            "urls_default": urls_prop.get("default"),
            "urls_prefill": urls_prop.get("prefill"),
            "urls_description": urls_prop.get("description"),
            "required": (schema or {}).get("required") or [],
        },
        "stats": {
            "total_runs": (data.get("stats") or {}).get("totalRuns"),
            "total_users": (data.get("stats") or {}).get("totalUsers"),
            "monthly_users": (data.get("stats") or {}).get("totalUsers30Days"),
            "success_rate_30d": (data.get("stats") or {}).get("publicActorRunStats30Days"),
        },
        "generated_from": API_URL,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    snapshot = fetch_actor()
    text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    if args.check:
        if not OUT.is_file():
            print("missing data/actor.json")
            return 1
        current = json.loads(OUT.read_text(encoding="utf-8"))
        for key in (
            "actor",
            "actor_id",
            "name",
            "title",
            "description",
            "categories",
            "store_url",
            "markdown_url",
            "mcp_url",
            "store_price_label",
            "pricing_events",
            "upcoming_pricing",
            "input_schema",
        ):
            if current.get(key) != snapshot.get(key):
                print(f"drift in {key}: committed={current.get(key)!r} live={snapshot.get(key)!r}")
                return 1
        print(f"ok: {snapshot['title']} matches the committed snapshot ({snapshot['actor_id']})")
        return 0
    if args.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text, encoding="utf-8")
        print(f"wrote {OUT}")
        return 0
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
