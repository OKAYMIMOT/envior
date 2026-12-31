"""Sync all locally ingested capabilities from knowledge/ingestion/* to live https://enviorlab.app."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path


def main() -> None:
    cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
    base = cfg["url"].rstrip("/")
    hdrs = {
        "Authorization": f"Bearer {cfg['token']}",
        "Content-Type": "application/json",
    }

    caps = json.loads(
        urllib.request.urlopen("http://127.0.0.1:8787/catalog/capabilities", timeout=10).read()
    )
    existing_raw = json.loads(
        urllib.request.urlopen(
            urllib.request.Request(f"{base}/api/v1/capabilities?limit=1000", headers=hdrs),
            timeout=15,
        ).read()
    )
    existing = {str(c.get("name", "")).lower() for c in existing_raw}

    added = 0
    errs = 0
    first_err = ""
    for c in caps:
        name = str(c.get("name", "")).strip()
        if not name or name.lower() in existing:
            continue
        payload = {
            "name": name,
            "level": "component",
            "summary": str(c.get("summary") or f"Reusable capability: {name}"),
            "maturity": "L2",
            "source": c.get("source") or {},
            "quarantined": bool(c.get("quarantined", False)),
        }
        req = urllib.request.Request(
            f"{base}/api/v1/capabilities",
            data=json.dumps(payload).encode("utf-8"),
            headers=hdrs,
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=10)
            existing.add(name.lower())
            added += 1
        except urllib.error.HTTPError as exc:
            errs += 1
            if not first_err:
                first_err = f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:200]}"
        except Exception as exc:
            errs += 1
            if not first_err:
                first_err = str(exc)

    print(
        json.dumps(
            {
                "before": len(existing_raw),
                "added": added,
                "after": len(existing),
                "errs": errs,
                "first_err": first_err,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
