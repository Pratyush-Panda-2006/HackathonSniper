"""Telegram-first rich HTML alert delivery with optional ntfy.sh backup."""

from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

import config
from filter_ai import FilteredEvent

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))


def _ascii_header(text: str, max_len: int = 120) -> str:
    """Ensure HTTP header values (e.g., ntfy Title) are safe ASCII."""
    safe = text.encode("ascii", errors="ignore").decode("ascii").strip()
    return (safe or "HackathonSniper Alert")[:max_len]


def _is_valid_http_url(url: str) -> bool:
    u = (url or "").strip().lower()
    return u.startswith("https://") or u.startswith("http://")


def _truncate_plain(text: str, max_len: int) -> str:
    clean = (text or "").strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def chunk_text(text: str, max_len: int = config.TELEGRAM_MAX_MESSAGE_LEN) -> list[str]:
    """Split text safely into chunks <= max_len without breaking lines when possible."""
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) <= max_len:
            current += line
        else:
            if current:
                chunks.append(current.rstrip())
            if len(line) <= max_len:
                current = line
            else:
                for i in range(0, len(line), max_len):
                    chunks.append(line[i : i + max_len])
                current = ""
    if current.strip():
        chunks.append(current.rstrip())
    return chunks


# ---------------------------------------------------------------------------
# Telegram Formatting (Primary Channel)
# ---------------------------------------------------------------------------
def format_telegram_header(
    total_sources: int,
    new_count: int,
    capped_out: int = 0,
) -> str:
    """Build crisp daily summary header for Telegram."""
    date_ist = datetime.now(_IST).strftime("%d %b %Y")
    lines = [
        "🎯 <b>HackathonSniper Daily Radar</b>",
        f"📅 <b>Date:</b> {html.escape(date_ist)}",
        f"🌐 <b>Platforms Scanned:</b> {total_sources}",
        f"🔥 <b>New AI / Data Science Opportunities:</b> {new_count}",
    ]
    if capped_out > 0:
        lines.append(
            f"<i>(Showing top {config.MAX_ALERTS_PER_RUN} by relevance; {capped_out} lower-score item(s) skipped)</i>"
        )
    return "\n".join(lines)


def format_telegram_html(event: FilteredEvent) -> str:
    """Format a single opportunity card with all extracted fields safely escaped."""
    type_icon = {
        "Hackathon": "🏆",
        "Open-Source": "🌱",
        "Repo": "📦",
    }.get(event.type, "🎯")

    badge = html.escape(f"[{event.platform}]")
    title = html.escape(_truncate_plain(event.title, 200))
    ev_type = html.escape(event.type)
    mode = html.escape(event.mode)
    deadline = html.escape(_truncate_plain(event.deadline, 180))
    prize = html.escape(_truncate_plain(event.prize, 180))
    eligibility = html.escape(_truncate_plain(event.eligibility, 250))
    team_size = html.escape(_truncate_plain(event.team_size_text or "Not specified", 100))

    header = (
        f"<b>{badge} {title}</b>\n"
        f"{type_icon} <b>Type:</b> {ev_type}  |  ⭐ <b>Score:</b> {event.relevance_score}/10\n"
        f"🌍 <b>Mode:</b> {mode}\n"
        f"👥 <b>Team Size:</b> {team_size}\n"
        f"⏰ <b>Deadline:</b> {deadline}\n"
        f"💰 <b>Prize Pool:</b> {prize}\n"
        f"🎓 <b>Eligibility:</b> {eligibility}\n"
    )

    # Keep total HTML strictly under TELEGRAM_MAX_MESSAGE_LEN (3900 < 4096)
    prefix = "\n📝 <b>Summary:</b> "
    budget = max(120, config.TELEGRAM_MAX_MESSAGE_LEN - len(header) - len(prefix) - 20)
    summary = html.escape(_truncate_plain(event.summary, budget))
    return f"{header}{prefix}{summary}"


async def _post_telegram_message(
    client: httpx.AsyncClient,
    text: str,
    reply_markup: dict[str, Any] | None = None,
    max_retries: int = 3,
) -> bool:
    """POST a single message to Telegram Bot API with HTTP 429 retry_after handling."""
    endpoint = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": config.TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    for attempt in range(1, max_retries + 1):
        try:
            resp = await client.post(endpoint, json=payload)
            if resp.status_code == 429:
                retry_after = 2.0
                try:
                    data = resp.json()
                    retry_after = float((data.get("parameters") or {}).get("retry_after", 2.0))
                except Exception:
                    pass
                wait_s = retry_after + 0.5
                logger.warning(
                    "Telegram HTTP 429 (rate limited); sleeping %.1fs before retry %d/%d.",
                    wait_s,
                    attempt,
                    max_retries,
                )
                await asyncio.sleep(wait_s)
                continue

            if resp.status_code < 300:
                return True

            logger.warning(
                "Telegram returned HTTP %d (attempt %d/%d): %s",
                resp.status_code,
                attempt,
                max_retries,
                resp.text[:250],
            )
            return False
        except Exception as exc:
            logger.warning("Telegram request error (attempt %d/%d): %s", attempt, max_retries, exc)
            if attempt < max_retries:
                await asyncio.sleep(1.5)
    return False


async def send_telegram(event: FilteredEvent, client: httpx.AsyncClient) -> bool:
    """Send a rich formatted opportunity card with an inline registration button."""
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return False

    text = format_telegram_html(event)
    chunks = chunk_text(text, max_len=config.TELEGRAM_MAX_MESSAGE_LEN)
    reply_markup: dict[str, Any] | None = None
    if _is_valid_http_url(event.url):
        reply_markup = {
            "inline_keyboard": [
                [{"text": "🚀 Open Registration", "url": event.url.strip()}]
            ]
        }

    ok = True
    for idx, part in enumerate(chunks):
        # Attach inline button to the final chunk of the card
        markup = reply_markup if idx == len(chunks) - 1 else None
        sent = await _post_telegram_message(client, part, reply_markup=markup)
        if not sent:
            ok = False
        if idx < len(chunks) - 1:
            await asyncio.sleep(config.TELEGRAM_RATE_DELAY_SECONDS)

    if ok:
        logger.info(
            "Sent Telegram card (%d/10): [%s] %s",
            event.relevance_score,
            event.platform,
            event.title,
        )
    return ok


async def send_test_telegram() -> bool:
    """Send one sample formatted hackathon card to verify TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID."""
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        logger.error(
            "Missing Telegram credentials. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env or environment."
        )
        return False

    sample = FilteredEvent(
        title="HackathonSniper Test — Global Agentic AI Challenge",
        platform="Devpost",
        type="Hackathon",
        mode="Online",
        deadline="31 Jan 2027 (Sample)",
        eligibility="Global • Open to Indian Undergraduate Students",
        team_min=2,
        team_max=4,
        team_size_text="2–4 members",
        prize="$25,000 in prizes + API credits",
        relevance_score=9,
        url="https://devpost.com/c/artificial-intelligence",
        summary=(
            "This is a live test card from HackathonSniper confirming your Telegram Bot token, "
            "Chat ID, rich HTML formatting, and inline registration button all work cleanly."
        ),
    )

    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
        header_ok = await _post_telegram_message(
            client,
            format_telegram_header(total_sources=36, new_count=1),
        )
        await asyncio.sleep(config.TELEGRAM_RATE_DELAY_SECONDS)
        card_ok = await send_telegram(sample, client)
    return header_ok and card_ok


# ---------------------------------------------------------------------------
# ntfy.sh (Optional Secondary Backup)
# ---------------------------------------------------------------------------
def format_ntfy_message(event: FilteredEvent) -> tuple[str, str, str, str]:
    """Return (title_header, body_text, tags, priority) for ntfy.sh."""
    badge = f"[{event.platform}]"
    title = _ascii_header(f"{badge} {event.title}")
    lines = [
        f"{event.mode} • {event.eligibility}",
        f"Team Size: {event.team_size_text or 'Not specified'}",
        f"Deadline: {event.deadline}",
        f"Prize: {event.prize}",
        f"Match Score: {event.relevance_score}/10",
        "",
        event.summary,
        "",
        event.url,
    ]
    if event.type == "Repo":
        tags = "sparkles,package"
    elif event.type == "Open-Source":
        tags = "globe_with_meridians,seedling"
    else:
        tags = "rocket,robot"
    priority = "high" if event.relevance_score >= 9 else "default"
    return title, "\n".join(lines), tags, priority


async def send_ntfy(event: FilteredEvent, client: httpx.AsyncClient) -> bool:
    """Optional secondary push notification to ntfy.sh."""
    if not config.NTFY_TOPIC:
        return False
    title, body, tags, priority = format_ntfy_message(event)
    endpoint = f"{config.NTFY_SERVER}/{config.NTFY_TOPIC}"
    headers = {
        "Title": title,
        "Click": event.url,
        "Tags": tags,
        "Priority": priority,
    }
    try:
        resp = await client.post(endpoint, content=body.encode("utf-8"), headers=headers)
        if resp.status_code < 300:
            logger.info("Sent ntfy backup alert (%d/10): %s", event.relevance_score, title)
            return True
        logger.warning(
            "ntfy returned HTTP %d for '%s': %s", resp.status_code, event.title, resp.text[:200]
        )
    except Exception as exc:
        logger.warning("ntfy delivery failed for '%s': %s", event.title, exc)
    return False


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
async def notify_all(
    events: list[FilteredEvent],
    total_sources_scanned: int = 0,
) -> dict[str, int]:
    """Deliver alerts primarily via Telegram (with header & rate limiting), plus optional ntfy backup."""
    stats = {"telegram_sent": 0, "ntfy_sent": 0, "failed": 0, "capped_out": 0}
    if not events:
        return stats

    ordered = sorted(events, key=lambda e: e.relevance_score, reverse=True)
    to_send = ordered[: config.MAX_ALERTS_PER_RUN]
    stats["capped_out"] = max(0, len(ordered) - len(to_send))
    if stats["capped_out"] > 0:
        logger.info(
            "Capping alerts at MAX_ALERTS_PER_RUN=%d (%d lower-score match(es) skipped).",
            config.MAX_ALERTS_PER_RUN,
            stats["capped_out"],
        )

    has_telegram = bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)
    has_ntfy = bool(config.NTFY_TOPIC)
    if not has_telegram and not has_ntfy:
        logger.warning(
            "No notification channels configured (set TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID, or optional NTFY_TOPIC)."
        )
        return stats

    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
        if has_telegram:
            header_html = format_telegram_header(
                total_sources=total_sources_scanned or len(config.SOURCES),
                new_count=len(to_send),
                capped_out=stats["capped_out"],
            )
            await _post_telegram_message(client, header_html)
            await asyncio.sleep(config.TELEGRAM_RATE_DELAY_SECONDS)

        for idx, event in enumerate(to_send):
            delivered_any = False
            if has_telegram:
                if await send_telegram(event, client):
                    stats["telegram_sent"] += 1
                    delivered_any = True
            if has_ntfy:
                if await send_ntfy(event, client):
                    stats["ntfy_sent"] += 1
                    delivered_any = True
            if not delivered_any:
                stats["failed"] += 1
            if idx < len(to_send) - 1:
                delay = config.TELEGRAM_RATE_DELAY_SECONDS if has_telegram else 0.5
                await asyncio.sleep(delay)

    return stats
