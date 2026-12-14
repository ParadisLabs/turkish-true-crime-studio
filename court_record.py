#!/usr/bin/env python3
"""Court-record ingestion for the Turkish True Crime studio.

A dossier may become a live episode only when it holds a genuine primary
record. This tool attaches one and keeps its provenance:

  - the local file and its SHA-256 hash, or an official https URL
  - court, chamber, esas (case) number, karar (decision) number, decision date
  - who checked it and how

It does not download from Yargitay, does not guess a decision and does not
clear the draft flag by itself. A record that fails the shared editorial gate
stays a draft.

    python court_record.py --dossier research/dossiers/x.json \
        --file ~/records/karar.pdf --court Yargitay --chamber "1. Hukuk Dairesi" \
        --esas 2024/123 --karar 2025/456 --date 2025-03-04 \
        --url https://karararama.yargitay.gov.tr/... --verified-by operator
    python court_record.py --dossier research/dossiers/x.json --verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date
from typing import Any, Dict, List, Optional

import case_research
import config

PRIMARY_SIZE_LIMIT = 20 * 1024 * 1024
OFFICIAL_HOSTS = (
    "yargitay.gov.tr", "karararama.yargitay.gov.tr", "danistay.gov.tr",
    "resmigazete.gov.tr", "mevzuat.gov.tr", "adalet.gov.tr", "hsyk.gov.tr",
    "anayasa.gov.tr", "sayistay.gov.tr",
)


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 256)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def is_official(url: str) -> bool:
    host = str(url or "").split("/")
    if len(host) < 3 or not url.lower().startswith("https://"):
        return False
    domain = host[2].lower().split(":")[0]
    return any(domain == h or domain.endswith("." + h) for h in OFFICIAL_HOSTS)


CASE_STATUSES = {"allegation", "investigation", "charged", "charge", "trial", "convicted",
                 "conviction", "acquitted", "appeal", "overturned", "unresolved", "unknown"}


def validate_record(record: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    if str(record.get("case_status") or "") not in CASE_STATUSES:
        problems.append("case_status must be one of: " + ", ".join(sorted(CASE_STATUSES)))
    if not str(record.get("court") or "").strip():
        problems.append("court is required")
    if not str(record.get("chamber") or "").strip():
        problems.append("chamber (daire) is required")
    if not re.fullmatch(r"\d{4}/\d{1,7}", str(record.get("esas") or "")):
        problems.append("esas must look like 2024/123")
    if not re.fullmatch(r"\d{4}/\d{1,7}", str(record.get("karar") or "")):
        problems.append("karar must look like 2025/456")
    try:
        decided = date.fromisoformat(str(record.get("decision_date") or ""))
        if decided > date.today():
            problems.append("decision date is in the future")
    except ValueError:
        problems.append("decision_date must be YYYY-MM-DD")
    if not str(record.get("verified_by") or "").strip():
        problems.append("verified_by is required: who checked the record")
    if not record.get("sha256") and not is_official(str(record.get("url") or "")):
        problems.append("give the local file (for its hash) or an official https URL")
    if record.get("url") and not str(record["url"]).lower().startswith("https://"):
        problems.append("url must start with https://")
    return problems


def build_record(args) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "court": args.court, "chamber": args.chamber, "esas": args.esas,
        "karar": args.karar, "decision_date": args.date, "url": args.url or "",
        "verified_by": args.verified_by or "", "verified_at": date.today().isoformat(),
        "case_status": args.status,
        "method": args.method or "operator checked the record against the court document",
        "type": "court_record",
    }
    if args.file:
        path = os.path.expanduser(args.file)
        if not os.path.isfile(path):
            raise SystemExit(f"record file not found: {path}")
        size = os.path.getsize(path)
        if size == 0 or size > PRIMARY_SIZE_LIMIT:
            raise SystemExit(f"record file must be between 1 byte and {PRIMARY_SIZE_LIMIT} bytes")
        record["file"] = os.path.basename(path)
        record["bytes"] = size
        record["sha256"] = sha256_file(path)
    return record


def ingest(dossier: Dict[str, Any], record: Dict[str, Any]) -> Dict[str, Any]:
    problems = validate_record(record)
    if problems:
        return {"ok": False, "problems": problems}
    updated = json.loads(json.dumps(dossier))
    sources = updated.setdefault("sources", [])
    if not any(s.get("sha256") == record.get("sha256") and s.get("karar") == record["karar"]
               and record.get("sha256") for s in sources):
        sources.append({
            "id": "src-court-%s" % record["karar"].replace("/", "-"),
            "title": "%s %s, %s E., %s K." % (record["court"], record["chamber"], record["esas"], record["karar"]),
            "url": record.get("url") or "",
            "publisher": record["court"],
            "type": "court_record",
            "court": record["court"], "chamber": record["chamber"],
            "esas": record["esas"], "karar": record["karar"],
            "decision_date": record["decision_date"],
            "sha256": record.get("sha256", ""),
            "verified_by": record["verified_by"], "verified_at": record["verified_at"],
        })
    updated["jurisdiction"] = "Türkiye / %s" % record["court"]
    updated["case_status"] = record.get("case_status") or "unknown"
    updated["primary_record"] = record
    # The draft flag is cleared only when the gate accepts the dossier.
    gate = case_research.check_dossier(updated)
    if not gate:
        updated["draft"] = False
    return {"ok": True, "dossier": updated, "gate": gate,
            "draft_cleared": not gate}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Attach a verified court record to a Turkish dossier.")
    parser.add_argument("--dossier", required=True)
    parser.add_argument("--file", default="")
    parser.add_argument("--court", default="")
    parser.add_argument("--chamber", default="")
    parser.add_argument("--esas", default="")
    parser.add_argument("--karar", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--url", default="")
    parser.add_argument("--verified-by", dest="verified_by", default="")
    parser.add_argument("--method", default="")
    parser.add_argument("--status", default="unknown",
                        help="case status stated by the record (allegation, trial, convicted, acquitted, appeal, overturned, unresolved, unknown)")
    parser.add_argument("--verify", action="store_true", help="only re-check the stored record")
    parser.add_argument("--write", action="store_true", help="save the updated dossier")
    args = parser.parse_args(argv)

    with open(args.dossier, encoding="utf-8") as handle:
        dossier = json.load(handle)

    if args.verify:
        record = dossier.get("primary_record") or {}
        problems = validate_record(record) if record else ["no primary record on this dossier"]
        if record.get("file") and record.get("sha256"):
            local = os.path.join(os.path.dirname(args.dossier), record["file"])
            if os.path.isfile(local) and sha256_file(local) != record["sha256"]:
                problems.append("stored hash does not match the local file")
        print(json.dumps({"ok": not problems, "problems": problems,
                          "gate": case_research.check_dossier(dossier)}, indent=2, ensure_ascii=False))
        return 0 if not problems else 1

    record = build_record(args)
    result = ingest(dossier, record)
    if result.get("ok") and args.write:
        with open(args.dossier, "w", encoding="utf-8") as handle:
            json.dump(result.pop("dossier"), handle, indent=2, ensure_ascii=False)
        result["written"] = args.dossier
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
