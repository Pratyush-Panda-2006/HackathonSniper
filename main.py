"""HackathonSniper entry point: fetch -> deduplicate -> filter_ai -> notify."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
from filter_ai import FilteredEvent, filter_events
from notifier import notify_all, send_test_telegram
from sources import RawItem, fetch_all_sources, format_fetch_summary, normalize_url

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("hackathon_sniper")


def load_seen_events(path: Path) -> dict[str, dict[str, Any]]:
    """Load deduplication state from seen_events.json."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            return {str(k): {"status": "seen"} for k in data}
    except Exception as exc:
        logger.warning("Could not parse %s (%s); starting with empty state.", path, exc)
    return {}


def save_seen_events(path: Path, seen: dict[str, dict[str, Any]]) -> None:
    """Atomically write seen_events.json sorted by key for clean git diffs."""
    tmp = path.with_suffix(".tmp")
    ordered = dict(sorted(seen.items()))
    tmp.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    logger.info("Saved %d tracked items to %s.", len(ordered), path.name)


def _truncate(text: str, width: int) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= width else clean[: width - 1] + "…"


def print_results_table(events: list[FilteredEvent]) -> None:
    """Print filtered matches in a clean terminal table."""
    if not events:
        print(
            f"\nNo new qualifying opportunities found (threshold: score >= {config.MIN_RELEVANCE_SCORE}).\n"
        )
        return

    cols = [
        ("Score", 5),
        ("Platform", 14),
        ("Type", 11),
        ("Title", 28),
        ("Mode", 9),
        ("Team Size", 15),
        ("Deadline", 15),
        ("Prize", 14),
    ]
    header = " | ".join(name.ljust(w) for name, w in cols)
    sep = "-+-".join("-" * w for _, w in cols)
    print(f"\n{header}\n{sep}")
    for ev in events:
        row = [
            f"{ev.relevance_score}/10".ljust(5),
            _truncate(ev.platform, 14).ljust(14),
            _truncate(ev.type, 11).ljust(11),
            _truncate(ev.title, 28).ljust(28),
            _truncate(ev.mode, 9).ljust(9),
            _truncate(ev.team_size_text, 15).ljust(15),
            _truncate(ev.deadline, 15).ljust(15),
            _truncate(ev.prize, 14).ljust(14),
        ]
        print(" | ".join(row))

    capped_note = (
        f" (top {config.MAX_ALERTS_PER_RUN} would be sent)"
        if len(events) > config.MAX_ALERTS_PER_RUN
        else ""
    )
    print(f"\nFound {len(events)} qualifying match(es){capped_note}:")
    for idx, ev in enumerate(events[: config.MAX_ALERTS_PER_RUN], 1):
        print(f"  {idx}. [{ev.relevance_score}/10] [{ev.platform}] {ev.title} — {ev.eligibility}")
        print(f"     {ev.summary}")
        print(f"     {ev.url}")
    print()


async def run_pipeline(args: argparse.Namespace) -> int:
    if args.test_telegram:
        ok = await send_test_telegram()
        if ok:
            logger.info("Telegram test card sent successfully!")
            return 0
        logger.error("Telegram test failed. Verify TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
        return 1

    seen_path = config.SEEN_EVENTS_FILE
    seen = {} if args.reset_state else load_seen_events(seen_path)
    logger.info("Loaded %d previously seen event(s).", len(seen))

    tier_filter: int | None = int(args.tier) if args.tier and args.tier != "all" else None
    raw_items, stats = await fetch_all_sources(
        include_repos=args.include_repos,
        tier_filter=tier_filter,
        source_filter=args.source,
        skip_playwright=args.skip_playwright,
    )

    new_items = [item for item in raw_items if item.item_id not in seen]
    if args.limit and args.limit > 0:
        new_items = new_items[: args.limit]
    logger.info("New unseen items to evaluate: %d / %d", len(new_items), len(raw_items))

    if args.dry_run:
        print("\n=== Fetch Status Summary ===")
        print(format_fetch_summary(stats))

    if not new_items:
        logger.info("Nothing new today. Exiting cleanly.")
        return 0

    matches, used_gemini = filter_events(new_items, include_repos=args.include_repos)
    logger.info(
        "Filtering complete (%s): %d match(es) with score >= %d from %d new item(s).",
        "Gemini" if used_gemini else "keyword fallback",
        len(matches),
        config.MIN_RELEVANCE_SCORE,
        len(new_items),
    )

    if args.dry_run:
        print("\n=== Qualifying Opportunities ===")
        print_results_table(matches)
        logger.info("Dry-run mode: skipped notifications and did not modify %s.", seen_path.name)
        return 0

    top_matches = matches[: config.MAX_ALERTS_PER_RUN]
    notify_stats = await notify_all(top_matches, total_sources_scanned=len(stats))
    logger.info("Notification summary: %s", notify_stats)

    if not args.no_save:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        notified_urls = {normalize_url(m.url) for m in top_matches}
        for item in new_items:
            status = "notified" if normalize_url(item.url) in notified_urls else "filtered_out"
            seen[item.item_id] = {
                "title": item.title[:160],
                "platform": item.platform,
                "status": status,
                "first_seen": now_iso,
            }
        save_seen_events(seen_path, seen)

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="HackathonSniper — Automated Global AI Hackathon & Open-Source Radar"
    )
    parser.add_argument(
        "--tier",
        choices=["1", "2", "3", "all"],
        default="all",
        help="Run only a specific tier: 1 (fast RSS/HTTP), 2 (Playwright), 3 (OS programs), or all.",
    )
    parser.add_argument(
        "--source",
        type=str,
        default=None,
        help="Run only a single source by key or name substring (e.g. --source devpost).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print fetch summary and filtered matches table without sending alerts or updating state.",
    )
    parser.add_argument(
        "--include-repos",
        action="store_true",
        help="Include trending GitHub AI/ML repositories alongside hackathons and open-source programs.",
    )
    parser.add_argument(
        "--skip-playwright",
        action="store_true",
        help="Skip Tier 2 Playwright-rendered sources for ultra-fast testing.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limit the number of new raw items sent to the filter (0 = no limit).",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Do not write updates back to seen_events.json.",
    )
    parser.add_argument(
        "--reset-state",
        action="store_true",
        help="Ignore existing seen_events.json entries for this run.",
    )
    parser.add_argument(
        "--test-telegram",
        action="store_true",
        help="Send one sample formatted hackathon card to Telegram to verify token and chat ID.",
    )
    return parser.parse_args()


def main() -> int:
    return asyncio.run(run_pipeline(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
