#!/usr/bin/env python3
"""Tests for how build.py decides a log is active. Run: ./test_build.py"""
import json
import os
import tempfile
from datetime import datetime, timezone

import build

results = []


def check(cond, msg):
    results.append(cond)
    print(("PASS  " if cond else "FAIL  ") + msg)


def at(s):
    return build.parse_ts(s)


# --- log_expiry ----------------------------------------------------------
window = {"temporal_interval": {"start_inclusive": "2026-07-01T00:00:00Z",
                                "end_exclusive": "2027-01-01T00:00:00Z"}}
check(build.log_expiry(window) == "2027-01-01T00:00:00Z", "reads Chrome's end_exclusive")
cs = {"temporal_interval": {"end_exclusive": "2027-07-01T00:00:00+00:00"}}
check(build.log_expiry(cs) == "2027-07-01T00:00:00Z", "normalizes Cert Spotter's +00:00 spelling")
check(build.log_expiry({}) is None, "a log with no window has no expiry")

# --- is_active -----------------------------------------------------------
END = "2026-12-16T00:00:00Z"
check(build.is_active("usable", END, at("2026-12-15T23:59:59Z")), "usable, inside its window: active")
check(not build.is_active("usable", END, at(END)), "usable, at end_exclusive: inactive")
check(not build.is_active("usable", END, at("2026-12-18T00:00:00Z")), "usable, past its window: inactive")
check(build.is_active("qualified", None, at("2030-01-01T00:00:00Z")), "no window: state alone decides")
check(not build.is_active("readonly", "2030-01-01T00:00:00Z", at("2026-12-18T00:00:00Z")),
      "readonly inside its window: still inactive")

# --- main() with the log lists unreachable ------------------------------
# The window can close while the lists are down; the stored expiry must still apply.
with tempfile.TemporaryDirectory() as tmp:
    registry = {"logs": [
        {"id": "LIVE", "name": "Live", "state": "usable", "active": True,
         "expires": "2027-01-01T00:00:00Z"},
        {"id": "GONE", "name": "Gone", "state": "usable", "active": True,
         "expires": "2026-12-16T00:00:00Z"},
    ]}
    files = {
        "logs.json": registry,
        "meta.json": {"ok": True, "scraped_at": "2026-12-18T00:00:00Z",
                      "server_now": "2026-12-18T00:00:00.123456789Z"},
        "data.json": {"logStatus": [
            {"logId": "LIVE", "ingestedUntil": "2026-12-17T23:50:00Z"},
            {"logId": "GONE", "ingestedUntil": "2026-12-15T00:00:00Z"},   # 3 days behind
        ]},
    }
    for name, body in files.items():
        with open(os.path.join(tmp, name), "w") as f:
            json.dump(body, f)

    build.HERE = tmp
    build.fetch_registry_info = lambda: None
    build.main()

    with open(os.path.join(tmp, "logs.json")) as f:
        out = {l["id"]: l for l in json.load(f)["logs"]}
    check(out["LIVE"]["active"] is True, "a log inside its window stays active")
    check(out["GONE"]["active"] is False, "a log past its window goes inactive without fresh lists")
    with open(os.path.join(tmp, "events.json")) as f:
        st = json.load(f)
    check(st["events"] == [], "an expired log's growing delay opens no event")
    with open(os.path.join(tmp, "metrics.txt")) as f:
        metrics = f.read()
    check('log_id="GONE",log_name="Gone",state="usable",active="false"' in metrics,
          "metrics label the expired log inactive")

print(f"\n{sum(results)}/{len(results)} passed")
raise SystemExit(0 if all(results) else 1)
