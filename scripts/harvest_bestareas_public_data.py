#!/usr/bin/env python3
"""Harvest checksum-locked public data for BestAreas Virginia ZIP/ZCTA work.

This script intentionally keeps provenance strict:
- USDA RUCA 2020 is the authoritative source.
- A pinned GitHub copy is only a transport fallback.
- The full downloaded byte stream must match the independently pinned USDA
  SHA-256 and exact byte count before any Virginia rows are published.

Outputs are small, auditable, Virginia-only text files under data/bestareas/.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import pathlib
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

RUCA_URL = "https://ers.usda.gov/media/5444/2020-rural-urban-commuting-area-codes-zip-codes.csv?v=59448"
RUCA_FALLBACK_URL = (
    "https://raw.githubusercontent.com/cwimpy/rurality/"
    "0ffa8685c98a5cc570de3502bb8372fed3aeb45b/"
    "data-raw/ruca2020_zcta.csv"
)
RUCA_EXPECTED_SHA256 = "b7fce586b30bc89aee4219cd06cf319c35186773250297b0a83efdedfd79b095"
RUCA_EXPECTED_BYTES = 1_775_609
RUCA_EXPECTED_ROWS = 41_146
RUCA_EXPECTED_HEADERS = [
    "ZIPCode",
    "State",
    "ZIPCodeType",
    "POName",
    "PrimaryRUCA",
    "SecondaryRUCA",
]

OUT_DIR = pathlib.Path("data/bestareas")
OUT_CSV = OUT_DIR / "va_ruca_2020.csv"
OUT_MANIFEST = OUT_DIR / "va_ruca_2020.manifest.json"


def download(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "BestAreas-public-data-harvester/1.0 (+https://bestareas.org)"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def validate_full_ruca(raw: bytes) -> list[dict[str, str]]:
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) != RUCA_EXPECTED_BYTES:
        raise RuntimeError(f"RUCA byte-count mismatch: {len(raw)} != {RUCA_EXPECTED_BYTES}")
    if digest != RUCA_EXPECTED_SHA256:
        raise RuntimeError(f"RUCA SHA-256 mismatch: {digest} != {RUCA_EXPECTED_SHA256}")

    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames != RUCA_EXPECTED_HEADERS:
        raise RuntimeError(f"RUCA schema mismatch: {reader.fieldnames!r}")
    rows = list(reader)
    if len(rows) != RUCA_EXPECTED_ROWS:
        raise RuntimeError(f"RUCA row-count mismatch: {len(rows)} != {RUCA_EXPECTED_ROWS}")
    return rows


def acquire_ruca() -> tuple[bytes, str]:
    errors: list[str] = []
    for transport, url in (("USDA_DIRECT", RUCA_URL), ("GITHUB_PINNED_FALLBACK", RUCA_FALLBACK_URL)):
        try:
            raw = download(url)
            validate_full_ruca(raw)
            return raw, transport
        except Exception as exc:  # record both network and validation failures
            errors.append(f"{transport}: {type(exc).__name__}: {exc}")
    raise RuntimeError("No RUCA transport passed validation. " + " | ".join(errors))


def normalize_zip(value: str) -> str:
    value = value.strip()
    if value.isdigit():
        return value.zfill(5)
    raise RuntimeError(f"Invalid RUCA ZIPCode value: {value!r}")


def main() -> int:
    raw, transport = acquire_ruca()
    full_rows = validate_full_ruca(raw)
    va_rows = [row for row in full_rows if row["State"].strip().upper() == "VA"]

    seen: set[str] = set()
    normalized: list[dict[str, str]] = []
    for row in va_rows:
        zip5 = normalize_zip(row["ZIPCode"])
        if zip5 in seen:
            raise RuntimeError(f"Duplicate Virginia RUCA ZIP: {zip5}")
        seen.add(zip5)
        normalized.append(
            {
                "zip": zip5,
                "state": "VA",
                "zip_code_type": row["ZIPCodeType"].strip(),
                "po_name": row["POName"].strip(),
                "primary_ruca": row["PrimaryRUCA"].strip(),
                "secondary_ruca": row["SecondaryRUCA"].strip(),
                "source_id": "USDA_RUCA_2020",
                "transport_id": transport,
            }
        )

    if not normalized:
        raise RuntimeError("RUCA validation passed but no Virginia rows were found")
    if min(int(row["zip"]) for row in normalized) > 20041 or max(int(row["zip"]) for row in normalized) < 24658:
        raise RuntimeError("Virginia RUCA range sanity check failed")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fields = [
        "zip",
        "state",
        "zip_code_type",
        "po_name",
        "primary_ruca",
        "secondary_ruca",
        "source_id",
        "transport_id",
    ]
    with OUT_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(normalized)

    manifest = {
        "dataset": "USDA 2020 Rural-Urban Commuting Area Codes, ZIP/ZCTA adaptation",
        "authority": "USDA Economic Research Service",
        "source_id": "USDA_RUCA_2020",
        "authoritative_url": RUCA_URL,
        "transport_used": transport,
        "fallback_url_if_used": RUCA_FALLBACK_URL if transport != "USDA_DIRECT" else None,
        "upstream_sha256": hashlib.sha256(raw).hexdigest(),
        "upstream_bytes": len(raw),
        "upstream_rows": len(full_rows),
        "upstream_headers": RUCA_EXPECTED_HEADERS,
        "virginia_rows": len(normalized),
        "virginia_min_zip": min(row["zip"] for row in normalized),
        "virginia_max_zip": max(row["zip"] for row in normalized),
        "harvested_utc": datetime.now(timezone.utc).isoformat(),
        "method": "Validate complete upstream bytes, then filter rows where State == VA; no modeled values.",
    }
    OUT_MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
