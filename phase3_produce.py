#!/usr/bin/env python3
"""Phase 3 production entrypoint (vendored shared pipeline).

Each studio repo runs this file. It never publishes, never enables billing and
never sends a credential anywhere except the provider it belongs to.

  python phase3_produce.py --topic "AI agents" --out artifacts/production
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shared.production import runner  # noqa: E402
from shared.production.editorial import validate_dossier  # noqa: E402
from shared.production.providers.chain import ProviderChain  # noqa: E402
from shared.production.providers.gemini import GeminiProvider  # noqa: E402
from shared.production.providers.groq import GroqProvider  # noqa: E402
from shared.production.providers.internet_archive import InternetArchiveProvider  # noqa: E402
from shared.production.providers.pixabay import PixabayProvider  # noqa: E402
from shared.production.providers.wikimedia import WikimediaProvider  # noqa: E402
from shared.production.render import ensure_tools  # noqa: E402
from shared.production.synthetic import SyntheticLLM  # noqa: E402
from shared.production.usage import UsageLedger  # noqa: E402

STUDIO_BY_DIR = {
    "faceless-studio": "trendscope",
    "faceless-turkce-studio": "true-crime",
    "deep-history-studio": "deep-history",
}


def studio_name() -> str:
    forced = os.environ.get("OPSHUB_STUDIO", "").strip()
    if forced in runner.STUDIOS:
        return forced
    return STUDIO_BY_DIR.get(os.path.basename(HERE), "trendscope")


def build_llm(env: Dict[str, str], mode: str, topic: str) -> Any:
    if mode == "synthetic":
        return SyntheticLLM(topic)
    providers = []
    if str(env.get("GROQ_API_KEY", "")).strip():
        providers.append(GroqProvider(env))
    if str(env.get("GEMINI_API_KEY", "")).strip():
        providers.append(GeminiProvider(env))
    if not providers:
        print("[phase3] no AI credential present - using synthetic content", file=sys.stderr)
        return SyntheticLLM(topic)
    return ProviderChain(providers)


def write_package_manifest(outdir: str, summary: Dict[str, Any], topic: str, studio: str,
                           research_dossier: Dict[str, Any] | None) -> str:
    """Write the downloadable package summary: files plus title/description/tags."""
    jobs = summary.get("jobs") or []
    job = jobs[0] if jobs else {}
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    files: Dict[str, Any] = {}
    for item in result.get("artifacts") or []:
        if isinstance(item, dict) and item.get("type") == "video":
            files = {
                "video": item.get("path"),
                "subtitles": item.get("subtitles"),
                "thumbnail": item.get("thumbnail"),
                "duration": item.get("duration"),
                "width": item.get("width"),
                "height": item.get("height"),
            }
            break
    dossier = research_dossier or {}
    title = topic or str(dossier.get("topic") or dossier.get("case_title") or "Untitled production")
    description = str(dossier.get("editorial_angle") or dossier.get("summary") or "").strip()
    if not description:
        description = f"{studio} production: {title}"
    stop = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "with", "as", "at", "by", "from", "that", "this", "its", "adds", "into"}
    tags = []
    for word in title.replace("-", " ").split():
        cleaned = word.strip(".,:;!?\"'()").lower()
        if len(cleaned) > 2 and cleaned not in stop and cleaned not in tags:
            tags.append(cleaned)
    tags = tags[:8]
    package = {
        "schema_version": "1.0",
        "studio": studio,
        "job_id": job.get("job_id") or "",
        "status": job.get("status") or "",
        "verdict": result.get("verdict") or job.get("verdict") or "",
        "synthetic": bool(result.get("synthetic", False)),
        "publishing_enabled": False,
        "title": title,
        "description": description,
        "tags": tags,
        "hashtags": ["#" + "".join(part.capitalize() for part in tag.split()) for tag in tags],
        "files": files,
    }
    path = os.path.join(outdir, "package.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(package, handle, indent=2)
    return path


def main(argv: List[str]) -> int:
    studio = studio_name()
    parser = argparse.ArgumentParser(description=f"Phase 3 production: {studio}")
    parser.add_argument("--topic", default="")
    parser.add_argument("--research-dossier", default="", help="JSON dossier under research/dossiers/ (required for live production)")
    parser.add_argument("--out", default=os.path.join("artifacts", "production"))
    parser.add_argument("--mode", default="auto", choices=["auto", "synthetic", "live"])
    parser.add_argument("--short-seconds", type=float,
                        default=float(os.environ.get("SHORT_SECONDS", "42")))
    parser.add_argument("--short-fps", type=int,
                        default=int(os.environ.get("SHORT_FPS", "30")))
    parser.add_argument("--landscape-seconds", type=float,
                        default=float(os.environ.get("LANDSCAPE_SECONDS", "480")))
    parser.add_argument("--landscape-fps", type=int,
                        default=int(os.environ.get("LANDSCAPE_FPS", "24")))
    parser.add_argument("--no-tts", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    topic = args.topic.strip()
    research_dossier = None
    if args.mode == "synthetic":
        if args.research_dossier:
            raise SystemExit("Synthetic runs must not load a live research dossier")
        topic = topic or "OpsHub synthetic validation"
    else:
        if not topic:
            raise SystemExit("Live production requires a specific --topic")
        if not args.research_dossier:
            raise SystemExit("Live production requires --research-dossier under research/dossiers/")
        relative_path = Path(args.research_dossier)
        if relative_path.is_absolute():
            raise SystemExit("Research dossier path must be relative to the repository")
        dossier_root = (Path(HERE) / "research" / "dossiers").resolve()
        dossier_path = (Path(HERE) / relative_path).resolve()
        if dossier_root not in dossier_path.parents or not dossier_path.is_file():
            raise SystemExit("Research dossier must be an existing file under research/dossiers/")
        if dossier_path.stat().st_size > 250_000:
            raise SystemExit("Research dossier exceeds the 250 KB size limit")
        try:
            research_dossier = json.loads(dossier_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"Could not read research dossier: {exc}") from exc
        if not isinstance(research_dossier, dict):
            raise SystemExit("Research dossier must be a JSON object")
        if research_dossier.get("synthetic") is True:
            raise SystemExit("Synthetic dossiers cannot be used for live production")
        dossier_errors = validate_dossier(studio, research_dossier)
        if dossier_errors:
            raise SystemExit("Research dossier failed editorial validation: " + "; ".join(dossier_errors))
        dossier_topic = str(research_dossier.get("topic") or research_dossier.get("case_title") or "").strip()
        if dossier_topic and topic.casefold() not in dossier_topic.casefold() and dossier_topic.casefold() not in topic.casefold():
            raise SystemExit("The workflow topic does not match the research dossier topic/case title")

    ensure_tools()
    env = dict(os.environ)
    outdir = os.path.abspath(args.out)
    os.makedirs(outdir, exist_ok=True)
    ledger = UsageLedger(os.path.join(outdir, "usage.json"))

    # Synthetic test runs never touch the network. Real runs try Pixabay (when
    # keyed), then Wikimedia Commons, then the Internet Archive, then a visibly
    # labelled synthetic card.
    asset_sources: List[Any] = []
    if args.mode != "synthetic":
        pixabay = PixabayProvider(env, cache_path=os.path.join(outdir, "pixabay-cache.json"),
                                  ledger=ledger)
        if pixabay.configured():
            asset_sources.append(pixabay)
        asset_sources.extend([WikimediaProvider(env), InternetArchiveProvider(env)])

    ctx: Dict[str, Any] = {
        "llm": build_llm(env, args.mode, topic),
        "ledger": ledger,
        "asset_sources": asset_sources,
        "outdir": outdir,
        "allow_tts": not args.no_tts,
        "ken_burns": True,
        "short_seconds": args.short_seconds,
        "short_fps": args.short_fps,
        "landscape_seconds": args.landscape_seconds,
        "landscape_fps": args.landscape_fps,
        "production_mode": "test" if args.mode == "synthetic" else "live",
        "voice": env.get("TTS_VOICE", "en-US-GuyNeural"),
        "voice_tr": env.get("TTS_VOICE_TR", "tr-TR-AhmetNeural"),
        "research_dossier": research_dossier,
    }

    summary = runner.run_all(ctx, topic=topic, studios_to_run=[studio], dedupe=True,
                              job_id=os.environ.get("OPSHUB_JOB_ID") or None)
    write_package_manifest(outdir, summary, topic, studio, research_dossier)
    print(json.dumps(summary, indent=1, default=str) if args.json
          else f"{studio}: {summary['statuses']}")
    return 1 if summary["failed_or_cancelled"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
