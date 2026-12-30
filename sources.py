"""Concurrent, fault-tolerant plugin source registry for HackathonSniper."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import feedparser
import httpx
from bs4 import BeautifulSoup

import config

logger = logging.getLogger(__name__)

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "ref_feature",
    "ref_kind",
    "ref_content",
    "source",
    "oc",
}

_AI_REPO_PATTERN = re.compile(
    r"\b("
    r"ai|llm|agent|agentic|machine\s*learning|deep\s*learning|"
    r"neural|transformer|diffusion|rag|nlp|computer\s*vision|"
    r"multimodal|embedding|vector|pytorch|langchain|langgraph|"
    r"openai|gemini|anthropic|claude|mcp|inference|fine[- ]?tun|"
    r"dataset|data\s*science|eval|benchmark"
    r")\b",
    re.IGNORECASE,
)

_PROGRAM_STATUS_PATTERN = re.compile(
    r"([^.\n]{0,120}\b("
    r"deadline|apply|application|open|closed|cohort|spring|summer|fall|winter|"
    r"2026|2027|stipend|registration|submit|proposal|mentorship|timeline|round"
    r")\b[^.\n]{0,140})",
    re.IGNORECASE,
)

_NAV_NOISE = {
    "learn more",
    "view all",
    "see all",
    "read more",
    "explore",
    "hackathons",
    "competitions",
    "challenges",
    "events",
    "contests",
    "sign in",
    "login",
    "register",
    "apply now",
    "get started",
    "home",
}


@dataclass
class RawItem:
    """Normalized raw opportunity fetched from any source plugin."""

    title: str
    platform: str
    url: str
    description: str = ""
    deadline: str = ""
    prize: str = ""
    mode: str = ""
    eligibility: str = ""
    item_type: str = "hackathon"  # "hackathon" | "opensource" | "repo"
    category: str = "hackathon"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def item_id(self) -> str:
        override = self.extra.get("dedup_key")
        if override:
            return str(override)
        return canonical_id(self.url, self.title)

    def to_prompt_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "title": self.title.strip(),
            "platform": self.platform,
            "url": self.url.strip(),
            "hint_type": self.item_type,
            "category": self.category,
        }
        if self.description:
            payload["description"] = _clean_text(self.description)[:500]
        if self.deadline:
            payload["deadline"] = self.deadline
        if self.prize:
            payload["prize"] = self.prize
        if self.mode:
            payload["mode"] = self.mode
        if self.eligibility:
            payload["eligibility"] = self.eligibility
        if self.extra:
            meta = {k: v for k, v in self.extra.items() if k != "dedup_key"}
            if meta:
                payload["meta"] = meta
        return payload

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SourceResult:
    """Execution telemetry for a single source plugin."""

    key: str
    name: str
    tier: str
    tier_group: int
    category: str
    status: str  # OK | EMPTY | TIMEOUT | ERROR | SKIPPED
    count: int = 0
    duration_s: float = 0.0
    error: str = ""
    note: str = ""


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def normalize_url(url: str) -> str:
    """Strip tracking query params and trailing slashes for stable deduplication."""
    if not url:
        return ""
    try:
        parsed = urlparse(url.strip())
        query = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
        ]
        path = parsed.path.rstrip("/")
        return urlunparse(
            (
                parsed.scheme.lower() or "https",
                parsed.netloc.lower(),
                path,
                "",
                urlencode(query),
                "",
            )
        )
    except Exception:
        return url.strip().rstrip("/").lower()


def canonical_id(url: str, title: str = "") -> str:
    norm = normalize_url(url)
    if norm:
        return norm
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def _extract_int(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def _strip_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    return _clean_text(BeautifulSoup(raw_html, "html.parser").get_text(" "))


def _looks_like_noise_title(title: str) -> bool:
    t = title.strip().lower()
    if len(t) < 5 or t in _NAV_NOISE:
        return True
    return False


def _extract_links_from_soup(
    soup: BeautifulSoup,
    base_url: str,
    platform: str,
    category: str,
    link_contains: str = "",
    item_type: str = "hackathon",
    limit: int | None = None,
) -> list[RawItem]:
    """Extract candidate opportunity links from any HTML document."""
    max_items = limit or config.MAX_ITEMS_PER_SOURCE
    items: list[RawItem] = []
    seen: set[str] = set()
    base_norm = normalize_url(base_url)

    for a in soup.select("a[href]"):
        raw_href = str(a.get("href", "")).strip()
        if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:")):
            continue
        if link_contains and link_contains.lower() not in raw_href.lower():
            continue
        href = urljoin(base_url, raw_href)
        norm = normalize_url(href)
        if not norm or norm == base_norm or norm in seen:
            continue

        # Prefer heading text inside card if present
        heading = a.select_one("h1, h2, h3, h4, .title, .name")
        title = _clean_text(heading.get_text(" ")) if heading else _clean_text(a.get_text(" "))
        if _looks_like_noise_title(title):
            continue

        # Grab brief surrounding card text for Gemini context
        parent = a.parent if a.parent else a
        snippet = _clean_text(parent.get_text(" "))[:350]
        seen.add(norm)
        items.append(
            RawItem(
                title=title[:140],
                platform=platform,
                url=href,
                description=snippet if snippet != title else f"Listed on {platform}",
                item_type=item_type,
                category=category,
            )
        )
        if len(items) >= max_items:
            break

    return items


# ---------------------------------------------------------------------------
# Generic RSS Plugin (Google News, HN, Reddit, Dev.to, Kaggle)
# ---------------------------------------------------------------------------
_REDDIT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:144.0) "
        "Gecko/20100101 Firefox/144.0"
    ),
    "Accept": "application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_REDDIT_GNEWS_FALLBACK = (
    "https://news.google.com/rss/search?"
    "q=site:reddit.com/r/hackathons+OR+site:reddit.com/r/opensource+OR+"
    "site:reddit.com/r/developersIndia+OR+site:reddit.com/r/MachineLearning+hackathon"
    "&hl=en-IN&gl=IN&ceid=IN:en"
)

_PRIZE_RE = re.compile(
    r"(\$\s*[\d,]+(?:\.\d+)?(?:\s*[kKmMbB])?|₹\s*[\d,]+(?:\s*(?:L|Lakh|Cr|K))?|€\s*[\d,]+(?:\.\d+)?(?:\s*[kKmM])?)"
)

_DATE_RE = re.compile(
    r"\b("
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?"
    r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:,?\s+\d{4})?"
    r"|\d{4}-\d{2}-\d{2}"
    r")\b",
    re.IGNORECASE,
)


def _parse_feed_entries(
    content: bytes,
    name: str,
    category: str,
) -> list[RawItem]:
    parsed = feedparser.parse(content)
    items: list[RawItem] = []
    for entry in parsed.entries[: config.MAX_ITEMS_PER_SOURCE]:
        title = _clean_text(str(entry.get("title", "")))
        link = str(entry.get("link", "")).strip()
        if not title or not link:
            continue
        summary = _strip_html(str(entry.get("summary", "") or entry.get("description", "")))
        published = _clean_text(str(entry.get("published", "")))
        lower_blob = f"{title} {summary}".lower()
        hint_type = (
            "opensource"
            if category == "opensource"
            or any(k in lower_blob for k in ("gsoc", "outreachy", "fellowship", "lfx", "open source"))
            else "hackathon"
        )
        items.append(
            RawItem(
                title=title[:180],
                platform=name,
                url=link,
                description=summary[:450],
                deadline=published,
                item_type=hint_type,
                category=category,
            )
        )
    return items


async def fetch_rss_source(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Fetch and parse any RSS/Atom feed using the shared httpx client.

    For Reddit sources, tries old.reddit.com with realistic browser headers first
    and automatically falls back to Google News RSS on HTTP 403 or 0 items.
    """
    url = str(source["url"])
    name = str(source["name"])
    category = str(source.get("category", "hackathon"))
    is_reddit = "reddit.com" in url or str(source.get("key", "")).startswith("reddit_")

    if is_reddit:
        items: list[RawItem] = []
        used_source = "old.reddit.com"
        try:
            resp = await client.get(url, headers=_REDDIT_HEADERS)
            if resp.status_code == 200:
                items = _parse_feed_entries(resp.content, name, category)
                if items:
                    source["_last_note"] = "via old.reddit.com"
                    logger.info("[%s] fetched %d items via old.reddit.com", name, len(items))
                    return items
                logger.warning("[%s] old.reddit.com returned 0 items; falling back to Google News RSS.", name)
            else:
                logger.warning(
                    "[%s] old.reddit.com returned HTTP %d; falling back to Google News RSS.",
                    name,
                    resp.status_code,
                )
        except Exception as exc:
            logger.warning("[%s] old.reddit.com error (%s); falling back to Google News RSS.", name, exc)

        fallback_url = str(source.get("fallback_rss") or _REDDIT_GNEWS_FALLBACK)
        fb_resp = await client.get(fallback_url)
        fb_resp.raise_for_status()
        items = _parse_feed_entries(fb_resp.content, name, category)
        used_source = "Google News RSS"
        source["_last_note"] = f"fallback: {used_source}"
        logger.info("[%s] fetched %d items via %s fallback.", name, len(items), used_source)
        return items

    resp = await client.get(url)
    if resp.status_code != 200:
        fallback = source.get("fallback_url")
        if fallback:
            fb_resp = await client.get(str(fallback))
            fb_resp.raise_for_status()
            soup = BeautifulSoup(fb_resp.text, "html.parser")
            return _extract_links_from_soup(
                soup,
                str(fallback),
                name,
                category,
                link_contains="/competitions/",
            )
        resp.raise_for_status()

    return _parse_feed_entries(resp.content, name, category)


# ---------------------------------------------------------------------------
# Specialized Tier 1 Plugins
# ---------------------------------------------------------------------------
async def fetch_devpost(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Fetch open/upcoming hackathons from Devpost JSON API + HTML fallback."""
    items: list[RawItem] = []
    seen: set[str] = set()
    category = str(source.get("category", "hackathon"))

    api_url = str(source.get("api_url", ""))
    if api_url:
        try:
            resp = await client.get(api_url, headers={"Accept": "application/json"})
            if resp.status_code == 200:
                for h in resp.json().get("hackathons", [])[: config.MAX_ITEMS_PER_SOURCE]:
                    title = _clean_text(str(h.get("title", "")))
                    url = str(h.get("url", "")).strip()
                    if not title or not url:
                        continue
                    norm = normalize_url(url)
                    if norm in seen:
                        continue
                    seen.add(norm)
                    prize_raw = _strip_html(str(h.get("prize_amount", "")))
                    deadline = _clean_text(str(h.get("submission_period_dates", "")))
                    location = _clean_text(
                        str((h.get("displayed_location") or {}).get("location", ""))
                    )
                    themes = [
                        _clean_text(str(t.get("name", "")))
                        for t in h.get("themes", [])
                        if isinstance(t, dict)
                    ]
                    mode = "Online" if "online" in location.lower() else (location or "")
                    items.append(
                        RawItem(
                            title=title,
                            platform="Devpost",
                            url=url,
                            description=f"Themes: {', '.join(themes)}" if themes else "",
                            deadline=deadline,
                            prize=prize_raw,
                            mode=mode,
                            item_type="hackathon",
                            category=category,
                            extra={"location": location, "org": h.get("organization_name", "")},
                        )
                    )
        except Exception as exc:
            logger.debug("Devpost API failed (%s); trying HTML.", exc)

    if items:
        return items

    for url in [source["url"], source.get("extra_url")]:
        if not url:
            continue
        try:
            resp = await client.get(str(url))
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for tile in soup.select(".hackathon-tile, article"):
                link = tile.select_one("a.tile-anchor, a[href*='devpost.com']")
                title_el = tile.select_one("h3, h2, .main-content h3")
                if not link or not title_el:
                    continue
                href = urljoin(str(url), str(link.get("href", "")))
                norm = normalize_url(href)
                title = _clean_text(title_el.get_text())
                if not title or not norm or norm in seen:
                    continue
                seen.add(norm)
                prize_el = tile.select_one(".prize-amount, .prize")
                date_el = tile.select_one(".submission-period, .date")
                info_el = tile.select_one(".info, .location")
                items.append(
                    RawItem(
                        title=title,
                        platform="Devpost",
                        url=href,
                        description=_clean_text(tile.get_text(" "))[:300],
                        deadline=_clean_text(date_el.get_text()) if date_el else "",
                        prize=_clean_text(prize_el.get_text()) if prize_el else "",
                        mode=_clean_text(info_el.get_text()) if info_el else "",
                        item_type="hackathon",
                        category=category,
                    )
                )
                if len(items) >= config.MAX_ITEMS_PER_SOURCE:
                    break
        except Exception as exc:
            logger.debug("Devpost HTML scrape failed for %s: %s", url, exc)
    return items


async def fetch_mlh(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Parse upcoming MLH season events and Global Hack Weeks."""
    urls = [source["url"]]
    if source.get("extra_url"):
        urls.append(source["extra_url"])
    category = str(source.get("category", "hackathon"))
    items: list[RawItem] = []
    seen: set[str] = set()

    for url in urls:
        try:
            resp = await client.get(str(url))
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for card in soup.select(".event, .event-wrapper, article"):
                link = card.select_one("a[href]")
                name_el = card.select_one(".event-name, h3, h2")
                if not link or not name_el:
                    continue
                title = _clean_text(name_el.get_text())
                href = urljoin(str(url), str(link.get("href", "")))
                norm = normalize_url(href)
                if not title or not norm or norm in seen:
                    continue
                seen.add(norm)
                date_el = card.select_one(".event-date, time")
                loc_el = card.select_one(".event-location")
                hybrid_el = card.select_one(".event-hybrid-notes")
                location = _clean_text(loc_el.get_text()) if loc_el else ""
                mode = _clean_text(hybrid_el.get_text()) if hybrid_el else location
                items.append(
                    RawItem(
                        title=title,
                        platform="MLH",
                        url=href,
                        description=f"MLH Season Event ({location})".strip(),
                        deadline=_clean_text(date_el.get_text()) if date_el else "",
                        mode=mode,
                        item_type="hackathon",
                        category=category,
                    )
                )
                if len(items) >= config.MAX_ITEMS_PER_SOURCE:
                    break
        except Exception as exc:
            logger.debug("MLH fetch failed for %s: %s", url, exc)
    return items


async def fetch_github_trending(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Fetch daily trending AI/ML Python repos filtered by star velocity."""
    items: list[RawItem] = []
    seen: set[str] = set()
    category = str(source.get("category", "opensource"))

    # 1. HTML trending page
    try:
        resp = await client.get(str(source["url"]))
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for article in soup.select("article.Box-row"):
            a = article.select_one("h2 a")
            if not a:
                continue
            repo_path = str(a.get("href", "")).strip()
            full_url = urljoin("https://github.com", repo_path)
            name = _clean_text(a.get_text(" ")).replace(" / ", "/")
            desc_el = article.select_one("p")
            desc = _clean_text(desc_el.get_text()) if desc_el else ""
            stars_today_el = article.select_one("span.d-inline-block.float-sm-right")
            stars_today = _extract_int(stars_today_el.get_text()) if stars_today_el else 0

            if not _AI_REPO_PATTERN.search(f"{name} {desc}"):
                continue
            if stars_today and stars_today < config.MIN_GITHUB_STARS_DAILY:
                continue
            norm = normalize_url(full_url)
            if norm in seen:
                continue
            seen.add(norm)
            items.append(
                RawItem(
                    title=name,
                    platform="GitHub",
                    url=full_url,
                    description=desc,
                    prize=f"+{stars_today} stars today" if stars_today else "",
                    mode="Online",
                    eligibility="Open Source",
                    item_type="repo",
                    category=category,
                    extra={"stars_today": stars_today},
                )
            )
    except Exception as exc:
        logger.debug("GitHub Trending HTML scrape failed: %s", exc)

    # 2. GitHub Search API breakout AI repos
    api_url = str(source.get("api_url", ""))
    if api_url:
        try:
            since_date = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
            headers = {"Accept": "application/vnd.github+json"}
            if config.GITHUB_TOKEN:
                headers["Authorization"] = f"Bearer {config.GITHUB_TOKEN}"
            params = {
                "q": f"(ai OR llm OR agent OR rag) created:>{since_date} stars:>={config.MIN_GITHUB_STARS_TOTAL}",
                "sort": "stars",
                "order": "desc",
                "per_page": 10,
            }
            resp = await client.get(api_url, params=params, headers=headers)
            if resp.status_code == 200:
                for repo in resp.json().get("items", []):
                    full_name = str(repo.get("full_name", "")).strip()
                    html_url = str(repo.get("html_url", "")).strip()
                    norm = normalize_url(html_url)
                    if not full_name or not norm or norm in seen:
                        continue
                    seen.add(norm)
                    stars = int(repo.get("stargazers_count", 0))
                    desc = _clean_text(str(repo.get("description") or ""))
                    items.append(
                        RawItem(
                            title=full_name,
                            platform="GitHub",
                            url=html_url,
                            description=desc,
                            prize=f"{stars:,} stars (7d breakout)",
                            mode="Online",
                            eligibility="Open Source",
                            item_type="repo",
                            category=category,
                            extra={"stars": stars, "language": repo.get("language", "")},
                        )
                    )
        except Exception as exc:
            logger.debug("GitHub Search API failed: %s", exc)

    return items


async def fetch_http_generic(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Generic Tier 1 HTML scraper for Zindi, DrivenData, AICrowd, Codabench, Hackster, Hackaday, ETHGlobal, TAIKAI."""
    url = str(source["url"])
    resp = await client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    return _extract_links_from_soup(
        soup,
        url,
        str(source["name"]),
        str(source.get("category", "hackathon")),
        link_contains=str(source.get("link_contains", "")),
        item_type=str(source.get("item_type", "hackathon")),
    )


# ---------------------------------------------------------------------------
# Tier 3: Open-Source Program & Fellowship Status/Deadline Watcher
# ---------------------------------------------------------------------------
async def fetch_program_status(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Fetch official program/fellowship page and key by a content hash of status/deadline lines.

    Because the dedup_key includes the hash of extracted timeline/status sentences,
    this emits a new item ONLY when the official page changes its deadline or open/closed status.
    """
    url = str(source["url"])
    name = str(source["name"])
    category = str(source.get("category", "opensource"))
    item_type = str(source.get("item_type", "opensource"))

    resp = await client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = _clean_text(soup.get_text(" "))

    matches = [m.group(1).strip() for m in _PROGRAM_STATUS_PATTERN.finditer(text)]
    dedup_lines: list[str] = []
    for line in matches:
        if line not in dedup_lines:
            dedup_lines.append(line)
        if len(dedup_lines) >= 6:
            break

    status_snippet = " | ".join(dedup_lines)[:500] or text[:350]
    digest = hashlib.sha256(status_snippet.lower().encode("utf-8")).hexdigest()[:10]
    today_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return [
        RawItem(
            title=f"{name} — Status Update",
            platform=name,
            url=url,
            description=status_snippet,
            deadline="See official timeline",
            mode="Online",
            eligibility="Open Source / Fellowship (check official page)",
            item_type=item_type,
            category=category,
            extra={
                "dedup_key": f"{normalize_url(url)}#status-{digest}",
                "checked_date": today_tag,
            },
        )
    ]


# ---------------------------------------------------------------------------
# Tier 2: Shared Playwright Browser Plugins
# ---------------------------------------------------------------------------
async def fetch_unstop_api(source: dict[str, Any], client: httpx.AsyncClient) -> list[RawItem]:
    """Fast Unstop public API attempt before falling back to shared Playwright."""
    api_url = str(source.get("api_url", ""))
    if not api_url:
        return []
    resp = await client.get(
        api_url,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://unstop.com/hackathons",
        },
    )
    if resp.status_code != 200:
        return []
    rows = ((resp.json().get("data") or {}).get("data")) or []
    items: list[RawItem] = []
    for row in rows[: config.MAX_ITEMS_PER_SOURCE]:
        title = _clean_text(str(row.get("title", "")))
        public_url = str(row.get("public_url", "")).strip()
        if not title or not public_url:
            continue
        full_url = (
            public_url
            if public_url.startswith("http")
            else urljoin("https://unstop.com/", public_url.lstrip("/"))
        )
        end_date = _clean_text(
            str(
                row.get("end_date", "")
                or (row.get("regnRequirements") or {}).get("end_regn_dt", "")
            )
        )
        prizes = row.get("prizes") or []
        prize_text = ""
        if isinstance(prizes, list) and prizes:
            cash_vals = [
                str(pr.get("cash", ""))
                for pr in prizes
                if isinstance(pr, dict) and pr.get("cash")
            ]
            if cash_vals:
                prize_text = ", ".join(cash_vals[:2])
        region = _clean_text(str(row.get("region", "")))
        filters = [
            _clean_text(str(f.get("name", "")))
            for f in (row.get("filters") or [])
            if isinstance(f, dict) and f.get("name")
        ]
        org = _clean_text(str((row.get("organisation") or {}).get("name", "")))
        items.append(
            RawItem(
                title=title,
                platform="Unstop",
                url=full_url,
                description=f"Org: {org}. Tags: {', '.join(filters[:8])}".strip(),
                deadline=end_date,
                prize=prize_text,
                mode=region,
                item_type="hackathon",
                category=str(source.get("category", "india")),
            )
        )
    return items


async def fetch_lablab_playwright(
    source: dict[str, Any],
    context: Any,
    semaphore: asyncio.Semaphore,
) -> list[RawItem]:
    """Specialized Playwright extractor for https://lablab.build/ai-hackathons."""
    url = str(source["url"])
    platform = str(source["name"])
    category = str(source.get("category", "ai_comp"))

    async with semaphore:
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="networkidle", timeout=22000)
            try:
                await page.wait_for_selector("a[href*='/ai-hackathons/'], article, main a", timeout=6000)
            except Exception:
                pass
            # Scroll once to trigger lazy-loaded hackathon cards
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.7)")
            await page.wait_for_timeout(2000)
            html = await page.content()
        finally:
            await page.close()

    soup = BeautifulSoup(html, "html.parser")
    items: list[RawItem] = []
    seen: set[str] = set()
    base_norm = normalize_url(url)

    for a in soup.select("a[href]"):
        raw_href = str(a.get("href", "")).strip()
        if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:")):
            continue
        href = urljoin("https://lablab.build", raw_href)
        parsed = urlparse(href)
        if "lablab.build" not in parsed.netloc.lower():
            continue
        if "/ai-hackathons/" not in parsed.path.lower() and "/event/" not in parsed.path.lower():
            continue

        norm = normalize_url(href)
        if not norm or norm == base_norm or norm in seen:
            continue

        card = a.find_parent(["article", "section", "li"]) or a.parent or a
        card_text = _clean_text(card.get_text(" "))
        heading = (
            a.select_one("h1, h2, h3, h4, .title, .name")
            or card.select_one("h1, h2, h3, h4, .title, .name")
        )
        title = _clean_text(heading.get_text(" ")) if heading else _clean_text(a.get_text(" "))
        if _looks_like_noise_title(title):
            continue

        prize_match = _PRIZE_RE.search(card_text)
        prize = prize_match.group(1) if prize_match else ""
        date_matches = _DATE_RE.findall(card_text)
        deadline = " – ".join(dict.fromkeys(date_matches[:2])) if date_matches else ""

        seen.add(norm)
        items.append(
            RawItem(
                title=title[:140],
                platform=platform,
                url=href,
                description=card_text[:380] if card_text else f"AI Hackathon on {platform}",
                deadline=deadline,
                prize=prize,
                mode="Online",
                item_type="hackathon",
                category=category,
            )
        )
        if len(items) >= config.MAX_ITEMS_PER_SOURCE:
            break

    source["_last_note"] = "via lablab.build (Playwright)"
    logger.info("[%s] Playwright extracted %d raw hackathon cards from %s.", platform, len(items), url)
    return items


async def fetch_playwright_page(
    source: dict[str, Any],
    context: Any,
    semaphore: asyncio.Semaphore,
) -> list[RawItem]:
    """Render a JS-heavy site using a shared Playwright BrowserContext."""
    if source.get("key") == "lablab":
        return await fetch_lablab_playwright(source, context, semaphore)

    url = str(source["url"])
    async with semaphore:
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=18000)
            await page.wait_for_timeout(3000)
            html = await page.content()
        finally:
            await page.close()

    soup = BeautifulSoup(html, "html.parser")
    return _extract_links_from_soup(
        soup,
        url,
        str(source["name"]),
        str(source.get("category", "hackathon")),
        link_contains=str(source.get("link_contains", "")),
        item_type=str(source.get("item_type", "hackathon")),
    )


# ---------------------------------------------------------------------------
# Plugin Registry Dispatcher
# ---------------------------------------------------------------------------
HTTP_PLUGIN_REGISTRY: dict[str, Callable[[dict[str, Any], httpx.AsyncClient], Awaitable[list[RawItem]]]] = {
    "devpost": fetch_devpost,
    "mlh": fetch_mlh,
    "github_trending": fetch_github_trending,
}


def _select_sources(
    tier_filter: int | None = None,
    source_filter: str | None = None,
    include_repos: bool = False,
) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    needle = (source_filter or "").strip().lower()
    for src in config.SOURCES:
        if not src.get("enabled", True):
            continue
        if src.get("item_type") == "repo" and not include_repos and not needle:
            continue
        if tier_filter is not None and int(src.get("tier_group", 1)) != tier_filter:
            continue
        if needle:
            key = str(src.get("key", "")).lower()
            name = str(src.get("name", "")).lower()
            if needle != key and needle not in name and needle not in key:
                continue
        selected.append(src)
    return selected


async def _run_timed(
    source: dict[str, Any],
    coro: Awaitable[list[RawItem]],
) -> tuple[list[RawItem], SourceResult]:
    start = time.monotonic()
    key = str(source["key"])
    name = str(source["name"])
    tier = str(source["tier"])
    tier_group = int(source.get("tier_group", 1))
    category = str(source.get("category", "hackathon"))

    try:
        items = await asyncio.wait_for(coro, timeout=config.PER_SOURCE_TIMEOUT)
        duration = time.monotonic() - start
        status = "OK" if items else "EMPTY"
        note = str(source.pop("_last_note", ""))
        return items, SourceResult(
            key=key,
            name=name,
            tier=tier,
            tier_group=tier_group,
            category=category,
            status=status,
            count=len(items),
            duration_s=duration,
            note=note,
        )
    except asyncio.TimeoutError:
        duration = time.monotonic() - start
        logger.warning("[%s] timed out after %.1fs", name, duration)
        return [], SourceResult(
            key=key,
            name=name,
            tier=tier,
            tier_group=tier_group,
            category=category,
            status="TIMEOUT",
            duration_s=duration,
            error=f"timeout > {config.PER_SOURCE_TIMEOUT:.0f}s",
        )
    except Exception as exc:
        duration = time.monotonic() - start
        logger.warning("[%s] failed: %s", name, exc)
        return [], SourceResult(
            key=key,
            name=name,
            tier=tier,
            tier_group=tier_group,
            category=category,
            status="ERROR",
            duration_s=duration,
            error=str(exc)[:120],
        )


def format_fetch_summary(stats: list[SourceResult]) -> str:
    """Format a crisp Source | Tier | Status | Raw Items | Duration | Notes table."""
    if not stats:
        return "No sources were executed."
    cols = [("Source", 28), ("Tier", 4), ("Status", 8), ("Raw Items", 9), ("Duration", 8), ("Notes", 24)]
    header = " | ".join(label.ljust(w) for label, w in cols)
    sep = "-+-".join("-" * w for _, w in cols)
    lines = [header, sep]
    for s in sorted(stats, key=lambda r: (r.tier_group, r.name.lower())):
        src_name = s.name if len(s.name) <= 28 else s.name[:27] + "…"
        note_text = s.note or s.error
        note_col = note_text if len(note_text) <= 24 else note_text[:23] + "…"
        lines.append(
            f"{src_name.ljust(28)} | "
            f"T{s.tier_group}  | "
            f"{s.status.ljust(8)} | "
            f"{str(s.count).rjust(9)} | "
            f"{s.duration_s:6.1f}s | "
            f"{note_col}"
        )
    ok = sum(1 for s in stats if s.status == "OK")
    total_raw = sum(s.count for s in stats)
    lines.append(sep)
    lines.append(f"Sources OK: {ok}/{len(stats)} | Total raw items before dedup: {total_raw}")
    return "\n".join(lines)


async def fetch_all_sources(
    include_repos: bool = False,
    tier_filter: int | None = None,
    source_filter: str | None = None,
    skip_playwright: bool = False,
) -> tuple[list[RawItem], list[SourceResult]]:
    """Run all selected source plugins concurrently with per-source timeouts and shared clients."""
    selected = _select_sources(
        tier_filter=tier_filter,
        source_filter=source_filter,
        include_repos=include_repos,
    )
    if not selected:
        logger.warning("No enabled sources matched (tier=%s, source=%s).", tier_filter, source_filter)
        return [], []

    tier1_and_3 = [s for s in selected if s["tier"] in ("rss", "http")]
    tier2 = [s for s in selected if s["tier"] == "playwright"]
    if skip_playwright:
        tier2 = []

    all_items: list[RawItem] = []
    all_stats: list[SourceResult] = []

    # Shared httpx.AsyncClient for Tier 1 (RSS/HTTP) & Tier 3 (OS Program pages)
    timeout = httpx.Timeout(config.REQUEST_TIMEOUT)
    async with httpx.AsyncClient(
        headers=config.DEFAULT_HEADERS,
        timeout=timeout,
        follow_redirects=True,
    ) as client:
        # 1. Run Tier 1 + Tier 3 concurrently (fast, zero browser overhead)
        http_tasks = []
        for src in tier1_and_3:
            key = str(src["key"])
            if int(src.get("tier_group", 1)) == 3:
                coro = fetch_program_status(src, client)
            elif src["tier"] == "rss":
                coro = fetch_rss_source(src, client)
            elif key in HTTP_PLUGIN_REGISTRY:
                coro = HTTP_PLUGIN_REGISTRY[key](src, client)
            else:
                coro = fetch_http_generic(src, client)
            http_tasks.append(_run_timed(src, coro))

        if http_tasks:
            http_results = await asyncio.gather(*http_tasks, return_exceptions=True)
            for res in http_results:
                if isinstance(res, Exception):
                    logger.warning("Unexpected Tier 1/3 task error: %s", res)
                    continue
                items, stat = res
                all_items.extend(items)
                all_stats.append(stat)

        # 2. Tier 2: try fast API first for Unstop, then single shared Playwright browser
        pw_needed: list[dict[str, Any]] = []
        for src in tier2:
            if src["key"] == "unstop":
                items, stat = await _run_timed(src, fetch_unstop_api(src, client))
                if items:
                    all_items.extend(items)
                    all_stats.append(stat)
                    continue
            pw_needed.append(src)

    if pw_needed:
        try:
            from playwright.async_api import async_playwright

            sem = asyncio.Semaphore(max(1, config.PLAYWRIGHT_CONCURRENCY))
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(user_agent=config.USER_AGENT)
                try:
                    pw_tasks = [
                        _run_timed(src, fetch_playwright_page(src, context, sem))
                        for src in pw_needed
                    ]
                    pw_results = await asyncio.gather(*pw_tasks, return_exceptions=True)
                    for res in pw_results:
                        if isinstance(res, Exception):
                            logger.warning("Unexpected Tier 2 task error: %s", res)
                            continue
                        items, stat = res
                        all_items.extend(items)
                        all_stats.append(stat)
                finally:
                    await context.close()
                    await browser.close()
        except ImportError:
            logger.warning("Playwright not installed; skipping %d Tier 2 source(s).", len(pw_needed))
            for src in pw_needed:
                all_stats.append(
                    SourceResult(
                        key=str(src["key"]),
                        name=str(src["name"]),
                        tier=str(src["tier"]),
                        tier_group=int(src.get("tier_group", 2)),
                        category=str(src.get("category", "hackathon")),
                        status="SKIPPED",
                        error="playwright not installed",
                    )
                )
        except Exception as exc:
            logger.warning("Shared Playwright browser failed to launch: %s", exc)
            for src in pw_needed:
                all_stats.append(
                    SourceResult(
                        key=str(src["key"]),
                        name=str(src["name"]),
                        tier=str(src["tier"]),
                        tier_group=int(src.get("tier_group", 2)),
                        category=str(src.get("category", "hackathon")),
                        status="ERROR",
                        error=str(exc)[:100],
                    )
                )

    # Deduplicate exact URLs within the same run
    unique_items: list[RawItem] = []
    seen_ids: set[str] = set()
    for item in all_items:
        if item.item_id in seen_ids:
            continue
        seen_ids.add(item.item_id)
        unique_items.append(item)

    logger.info("Fetch Summary:\n%s", format_fetch_summary(all_stats))
    return unique_items, all_stats
