"""Cross-source deduplication, Gemini AI relevance scoring, and structured extraction."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

import config
from sources import RawItem, normalize_url

logger = logging.getLogger(__name__)

_STOP_WORDS = {
    "the",
    "a",
    "an",
    "of",
    "for",
    "in",
    "on",
    "at",
    "to",
    "with",
    "and",
    "or",
    "by",
    "is",
    "are",
    "news",
    "announcement",
    "join",
    "register",
    "official",
}

_SOURCE_PRIORITY = {
    "Devpost": 5,
    "Unstop": 5,
    "MLH": 5,
    "Devfolio": 5,
    "DoraHacks": 4,
    "Lablab.ai": 4,
    "Kaggle": 4,
    "Zindi": 4,
    "DrivenData": 4,
    "AICrowd": 4,
    "Codabench": 4,
    "HackerEarth": 4,
    "Analytics Vidhya DataHack": 4,
    "MachineHack": 4,
    "TechGig": 4,
    "GeeksforGeeks Events": 3,
    "ETHGlobal": 4,
    "TAIKAI": 4,
    "Superteam Earn": 3,
    "Google Summer of Code": 5,
    "LFX Mentorship": 5,
    "Outreachy": 5,
    "MLH Fellowship": 5,
    "MyGov / Innovate India": 4,
    "GitHub": 3,
}


class FilteredEvent(BaseModel):
    """Structured opportunity verified and scored by Gemini (or keyword fallback)."""

    title: str
    platform: str
    type: Literal["Hackathon", "Open-Source", "Repo"]
    mode: Literal["Online", "In-Person", "Hybrid"]
    deadline: str = Field(description="Upcoming deadline or 'TBD'")
    eligibility: str = Field(description="Concise eligibility rules")
    team_min: int | None = Field(
        default=None,
        description="Minimum members allowed (e.g., 1 for solo), or null if unspecified",
    )
    team_max: int | None = Field(
        default=None,
        description="Maximum members allowed (e.g., 4), or null if unspecified",
    )
    team_size_text: str = Field(
        default="Not specified",
        description=(
            "Formatted label: 'Solo (1 member)', 'Fixed: X members', 'X–Y members', "
            "'Up to Y members', 'Min X members', or 'Not specified'"
        ),
    )
    prize: str = Field(description="Prize pool, stipend, or star velocity; 'Not listed' if unknown")
    relevance_score: int = Field(
        ge=1,
        le=10,
        description="1-10 relevance score for a B.Tech CSE (Data Science) student in India",
    )
    url: str = Field(description="Exact original URL from the input item")
    summary: str = Field(description="Punchy 1-sentence pitch of what to build or why it matters")


class FilterBatchResponse(BaseModel):
    events: list[FilteredEvent] = Field(default_factory=list)


def format_team_size_text(team_min: int | None, team_max: int | None) -> str:
    """Format min/max team size into the canonical human-readable label."""
    if team_min is not None and team_max is not None:
        if team_min > team_max:
            team_min, team_max = team_max, team_min
        if team_min == 1 and team_max == 1:
            return "Solo (1 member)"
        if team_min == team_max and team_min > 1:
            return f"Fixed: {team_min} members"
        return f"{team_min}–{team_max} members"
    if team_max is not None:
        return "Solo (1 member)" if team_max == 1 else f"Up to {team_max} members"
    if team_min is not None:
        return f"Min {team_min} members"
    return "Not specified"


def extract_team_size(text: str) -> tuple[int | None, int | None, str]:
    """Best-effort regex extractor for team size phrases (used in keyword fallback)."""
    if not text:
        return None, None, "Not specified"

    lower = text.lower()
    # Range: "team of 2-4", "2 to 4 members", "team size: 1–5"
    m = re.search(
        r"\b(?:teams?\s*(?:size|of)?[:\s]*)?(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:members?|people|persons?|participants?|students?|devs?|developers?|players?)?\b",
        lower,
    )
    if m and ("team" in lower or "member" in lower or "participant" in lower or "size" in lower):
        a, b = int(m.group(1)), int(m.group(2))
        if 1 <= a <= 20 and 1 <= b <= 20:
            if a > b:
                a, b = b, a
            return a, b, format_team_size_text(a, b)

    # Fixed: "teams of exactly 4", "team of 4 members"
    m = re.search(
        r"\bteams?\s+of\s+(?:exactly\s+)?(\d{1,2})(?:\s*(?:members?|people|persons?|participants?))?\b",
        lower,
    )
    if m:
        n = int(m.group(1))
        if 1 <= n <= 20:
            return n, n, format_team_size_text(n, n)

    # Max: "up to 4 members", "max 5 per team", "maximum of 3"
    m = re.search(
        r"\b(?:up\s*to|max(?:imum)?(?:\s+of)?)\s*(\d{1,2})\s*(?:members?|people|persons?|participants?|per\s*team)\b",
        lower,
    )
    if m:
        n = int(m.group(1))
        if 1 <= n <= 20:
            return None, n, format_team_size_text(None, n)

    # Min: "min 2 members", "at least 2 members"
    m = re.search(
        r"\b(?:min(?:imum)?(?:\s+of)?|at\s+least)\s*(\d{1,2})\s*(?:members?|people|persons?|participants?)\b",
        lower,
    )
    if m:
        n = int(m.group(1))
        if 1 <= n <= 20:
            return n, None, format_team_size_text(n, None)

    # Solo / individual
    if re.search(r"\b(individual\s+only|solo\s+only|solo\s+participation|1\s+member\s+only)\b", lower):
        return 1, 1, format_team_size_text(1, 1)

    return None, None, "Not specified"


def _normalize_title(title: str) -> str:
    """Lowercase alphanumeric title stripped of punctuation and filler words."""
    clean = re.sub(r"[^a-z0-9\s]+", " ", (title or "").lower())
    # Drop trailing source tags from Google News like " - Devpost"
    clean = re.sub(r"\s+\-\s+[a-z0-9 .]+$", "", clean)
    tokens = [t for t in clean.split() if t not in _STOP_WORDS and len(t) > 1]
    return " ".join(tokens)


def _richness_score(item: RawItem) -> tuple[int, int]:
    """Prefer dedicated hackathon platforms and records with richer metadata."""
    platform_rank = _SOURCE_PRIORITY.get(item.platform, 1)
    detail = (
        (2 if item.deadline else 0)
        + (2 if item.prize else 0)
        + (1 if item.mode else 0)
        + (1 if len(item.description) > 60 else 0)
    )
    return (platform_rank, detail)


def deduplicate_items(items: list[RawItem]) -> list[RawItem]:
    """Deduplicate cross-listed events by normalized URL and fuzzy title similarity."""
    if not items:
        return []

    # 1. Exact normalized URL / dedup_key dedup, keeping richest entry
    by_id: dict[str, RawItem] = {}
    for item in items:
        key = item.item_id
        existing = by_id.get(key)
        if existing is None or _richness_score(item) > _richness_score(existing):
            by_id[key] = item

    # 2. Fuzzy title dedup across platforms (e.g. Google News RSS vs Devpost)
    deduped: list[RawItem] = []
    norm_titles: list[str] = []
    threshold = config.FUZZY_MATCH_THRESHOLD

    for item in sorted(by_id.values(), key=_richness_score, reverse=True):
        nt = _normalize_title(item.title)
        if not nt or len(nt) < 6:
            deduped.append(item)
            norm_titles.append(nt)
            continue

        is_dup = False
        for existing_nt in norm_titles:
            if not existing_nt:
                continue
            if SequenceMatcher(None, nt, existing_nt).ratio() >= threshold:
                is_dup = True
                break
        if not is_dup:
            deduped.append(item)
            norm_titles.append(nt)

    removed = len(items) - len(deduped)
    if removed > 0:
        logger.info("Cross-source dedup collapsed %d duplicate(s) (%d -> %d).", removed, len(items), len(deduped))
    return deduped


def _build_prompt(batch: list[RawItem], include_repos: bool) -> str:
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    repo_instruction = (
        "Also evaluate notable trending AI/ML/Agentic open-source repositories (type='Repo')."
        if include_repos
        else "Exclude plain GitHub repositories (hint_type='repo')."
    )
    items_json = json.dumps([item.to_prompt_dict() for item in batch], ensure_ascii=False, indent=2)
    return f"""You are HackathonSniper, a strict AI opportunity radar.

Today's date (UTC): {today_utc}
User profile: {config.USER_PROFILE}

Your job:
1. Analyze the candidate items below (already deduplicated across platforms).
2. STRICTLY DISCARD:
   - Expired events whose deadline or event date is before {today_utc}.
   - Non-tech quizzes, essay contests, meme/reel/poster contests, generic blog posts, opinion pieces, or marketing webinars.
   - Events completely unrelated to AI, Machine Learning, Agentic AI, LLM, Data Science, Computer Vision, or Open-Source programs/fellowships.
   - In-person events strictly region-locked outside India (unless online/hybrid open to India).
3. KEEP ONLY:
   - Active or upcoming AI / ML / Agentic AI / Data Science / Computer Vision hackathons & competitions (type='Hackathon').
   - Active or upcoming Open-Source programs, mentorships, fellowships (GSoC, LFX, Outreachy, MLH Fellowship) (type='Open-Source').
   - {repo_instruction}
4. Score every kept item with `relevance_score` (integer 1-10) tailored to an **undergraduate B.Tech CSE (Data Science) student in India**:
   - 9-10: Prime match (global online AI/Agentic/Data Science hackathon with great prizes, major India hackathon, or active GSoC/LFX/Outreachy/MLH Fellowship window).
   - 7-8: Strong match (solid AI/ML/Data Science/Web3-AI hackathon or competition open to Indian students).
   - 1-6: Weak/tangential/unclear match (will be filtered out by threshold >= {config.MIN_RELEVANCE_SCORE}).
5. For every kept item, output clean, concise fields:
   - `title`: crisp event or repo name
   - `platform`: short platform name
   - `type`: exactly "Hackathon", "Open-Source", or "Repo"
   - `mode`: exactly "Online", "In-Person", or "Hybrid"
   - `deadline`: readable date/range or "TBD" / "Rolling"
   - `eligibility`: concise note relevant to Indian undergraduate students
   - `team_min`: integer minimum team members allowed (e.g., 1 for solo), or null if unspecified
   - `team_max`: integer maximum team members allowed (e.g., 4), or null if unspecified
   - `team_size_text`: inspect descriptions, eligibility snippets, and rules text closely for phrases like "team of 2-4", "individual only", "max 5 members", "teams of exactly 4", etc. Format strictly as ONE of:
     * "Solo (1 member)" if min == 1 and max == 1
     * "Fixed: X members" if min == max and > 1
     * "X–Y members" if both min and max are found and different (use en dash –)
     * "Up to Y members" if only max is found
     * "Min X members" if only min is found
     * "Not specified" if the listing doesn't state team size
   - `prize`: prize pool, stipend, or star velocity (or "Not listed")
   - `relevance_score`: integer 1-10
   - `url`: copy the EXACT `url` string from the input item — NEVER invent or modify URLs
   - `summary`: 1 punchy sentence pitching what to build or why it's worth applying

If nothing qualifies, return an empty list.

Candidate items:
{items_json}
"""


def _filter_batch_gemini(
    batch: list[RawItem],
    client: object,
    include_repos: bool,
) -> list[FilteredEvent]:
    from google.genai import types

    prompt = _build_prompt(batch, include_repos=include_repos)
    response = client.models.generate_content(  # type: ignore[attr-defined]
        model=config.GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=FilterBatchResponse,
            temperature=0.1,
        ),
    )

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        return []

    parsed = FilterBatchResponse.model_validate_json(raw_text)

    allowed_urls = {normalize_url(item.url): item.url for item in batch}
    verified: list[FilteredEvent] = []
    for ev in parsed.events:
        norm = normalize_url(ev.url)
        if norm not in allowed_urls:
            logger.debug("Dropped Gemini item with unrecognized URL: %s", ev.url)
            continue
        ev.url = allowed_urls[norm]
        if ev.type == "Repo" and not include_repos:
            continue
        if ev.relevance_score < config.MIN_RELEVANCE_SCORE:
            continue
        if ev.team_min is not None or ev.team_max is not None:
            ev.team_size_text = format_team_size_text(ev.team_min, ev.team_max)
        elif not ev.team_size_text.strip():
            ev.team_size_text = "Not specified"
        verified.append(ev)
    return verified


def _fallback_score(item: RawItem) -> int:
    blob = f"{item.title} {item.description} {item.category}".lower()
    score = 5
    if any(k in blob for k in ("ai", "agent", "llm", "machine learning", "data science", "computer vision", "genai")):
        score += 2
    if any(k in blob for k in ("gsoc", "outreachy", "lfx", "fellowship", "google summer of code")):
        score += 3
    if any(k in blob for k in ("india", "unstop", "devfolio", "online", "global")):
        score += 1
    if item.prize:
        score += 1
    if item.item_type == "repo":
        score = 7
    return min(10, score)


def keyword_fallback_filter(
    items: list[RawItem],
    include_repos: bool = False,
) -> list[FilteredEvent]:
    """Deterministic keyword filter + heuristic score used when Gemini is unavailable."""
    target_pattern = re.compile(
        "|".join(re.escape(k) for k in config.TARGET_KEYWORDS),
        re.IGNORECASE,
    )
    exclude_pattern = re.compile(
        "|".join(re.escape(k) for k in config.EXCLUDE_KEYWORDS),
        re.IGNORECASE,
    )

    kept: list[FilteredEvent] = []
    for item in items:
        if item.item_type == "repo" and not include_repos:
            continue
        blob = f"{item.title} {item.description} {item.platform}"
        if exclude_pattern.search(blob):
            continue
        if item.item_type != "repo" and not target_pattern.search(blob):
            continue

        score = _fallback_score(item)
        if score < config.MIN_RELEVANCE_SCORE:
            continue

        ev_type: Literal["Hackathon", "Open-Source", "Repo"]
        if item.item_type == "repo":
            ev_type = "Repo"
        elif item.item_type == "opensource":
            ev_type = "Open-Source"
        else:
            ev_type = "Hackathon"

        raw_mode = (item.mode or "").lower()
        mode: Literal["Online", "In-Person", "Hybrid"]
        if "hybrid" in raw_mode:
            mode = "Hybrid"
        elif "in-person" in raw_mode or "offline" in raw_mode:
            mode = "In-Person"
        else:
            mode = "Online"

        summary = item.description.strip()
        if not summary:
            summary = f"New {ev_type.lower()} spotted on {item.platform}."
        elif len(summary) > 160:
            summary = summary[:157].rstrip() + "..."

        team_min, team_max, team_size_text = extract_team_size(
            f"{item.title} {item.description} {item.eligibility}"
        )

        kept.append(
            FilteredEvent(
                title=item.title.strip(),
                platform=item.platform,
                type=ev_type,
                mode=mode,
                deadline=item.deadline or "TBD",
                eligibility=item.eligibility or "Check registration page",
                team_min=team_min,
                team_max=team_max,
                team_size_text=team_size_text,
                prize=item.prize or "Not listed",
                relevance_score=score,
                url=item.url,
                summary=summary,
            )
        )
    return sorted(kept, key=lambda e: e.relevance_score, reverse=True)


def filter_events(
    items: list[RawItem],
    include_repos: bool = False,
) -> tuple[list[FilteredEvent], bool]:
    """Deduplicate, score, and filter raw items via Gemini API with keyword fallback.

    Returns (filtered_events_sorted_by_score, used_gemini_successfully).
    """
    if not items:
        return [], True

    candidates = [
        item for item in items if include_repos or item.item_type != "repo"
    ]
    if not candidates:
        return [], True

    candidates = deduplicate_items(candidates)

    keys = config.GEMINI_API_KEYS
    if not keys:
        logger.warning("GEMINI_API_KEY is not set; using keyword fallback filter.")
        return keyword_fallback_filter(candidates, include_repos=include_repos), False

    try:
        from google import genai
    except Exception as exc:
        logger.warning("Failed to import google-genai (%s); using fallback.", exc)
        return keyword_fallback_filter(candidates, include_repos=include_repos), False

    clients: list[tuple[int, object]] = []
    for idx, api_key in enumerate(keys, 1):
        try:
            clients.append((idx, genai.Client(api_key=api_key)))
        except Exception as exc:
            logger.warning("Failed to initialize Gemini key #%d (%s).", idx, exc)

    if not clients:
        return keyword_fallback_filter(candidates, include_repos=include_repos), False

    results: list[FilteredEvent] = []
    batch_size = max(1, config.MAX_BATCH_SIZE)
    had_fallback = False

    for i in range(0, len(candidates), batch_size):
        batch = candidates[i : i + batch_size]
        batch_out: list[FilteredEvent] | None = None
        last_exc: Exception | None = None

        for key_idx, client in clients:
            try:
                batch_out = _filter_batch_gemini(batch, client=client, include_repos=include_repos)
                logger.info(
                    "Gemini (key #%d) filtered batch %d-%d: kept %d / %d items (score >= %d).",
                    key_idx,
                    i + 1,
                    i + len(batch),
                    len(batch_out),
                    len(batch),
                    config.MIN_RELEVANCE_SCORE,
                )
                break
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Gemini key #%d failed on batch %d-%d (%s)%s",
                    key_idx,
                    i + 1,
                    i + len(batch),
                    exc,
                    "; trying backup key." if key_idx < len(clients) else ".",
                )

        if batch_out is not None:
            results.extend(batch_out)
        else:
            had_fallback = True
            logger.warning(
                "All Gemini keys failed on batch %d-%d (%s); falling back to keyword filter.",
                i + 1,
                i + len(batch),
                last_exc,
            )
            results.extend(keyword_fallback_filter(batch, include_repos=include_repos))

    results.sort(key=lambda e: e.relevance_score, reverse=True)
    return results, not had_fallback
