"""Configuration, eligibility profile, and tiered source registry for HackathonSniper."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# --- User Eligibility & Focus ---
USER_PROFILE: str = (
    "Undergraduate B.Tech CSE (Data Science) student based in India, "
    "open to Online/Global and India In-Person events"
)

TARGET_KEYWORDS: list[str] = [
    "AI",
    "Agentic",
    "LLM",
    "Machine Learning",
    "Data Science",
    "Computer Vision",
    "Open Source",
    "GSOC",
    "Fellowship",
    "Generative AI",
    "GenAI",
    "Deep Learning",
    "NLP",
    "RAG",
    "AI Agent",
    "MCP",
    "Outreachy",
    "LFX",
    "Google Summer of Code",
    "Hackathon",
    "Competition",
    "Mentorship",
    "Datathon",
]

EXCLUDE_KEYWORDS: list[str] = [
    "essay contest",
    "photography",
    "poster making",
    "reel making",
    "poetry",
    "meme contest",
    "painting",
    "dance",
    "singing",
    "debate competition",
    "case study only",
    "general quiz",
    "trivia",
    "coloring contest",
    "video editing contest",
]

# --- Tiered Source Registry ---
# Each entry:
#   key: unique CLI slug used by `--source <key>`
#   name: display name for logs, alerts, and summary tables
#   url: primary listing or feed URL
#   tier: "rss" | "http" | "playwright"
#   tier_group: 1 (fast RSS/HTTP/APIs), 2 (shared Playwright), 3 (OS programs/fellowships)
#   category: "hackathon" | "ai_comp" | "opensource" | "web3" | "india"
#   enabled: bool
SOURCES: list[dict[str, Any]] = [
    # ==================== TIER 1: Fast RSS & Public JSON/APIs ====================
    {
        "key": "gnews_ai_hackathons",
        "name": "Google News (AI Hackathons)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=(%22AI+hackathon%22+OR+%22agentic+hackathon%22+OR+%22machine+learning+hackathon%22)"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        ),
        "tier": "rss",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
    },
    {
        "key": "gnews_opensource",
        "name": "Google News (OS Programs)",
        "url": (
            "https://news.google.com/rss/search?"
            "q=(%22open+source+program%22+OR+%22GSoC%22+OR+%22LFX+mentorship%22+OR+%22Outreachy%22)"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        ),
        "tier": "rss",
        "tier_group": 1,
        "category": "opensource",
        "enabled": True,
    },
    {
        "key": "hn_hackathons",
        "name": "Hacker News RSS",
        "url": "https://hnrss.org/newest?q=hackathon",
        "tier": "rss",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
    },
    {
        "key": "reddit_hackathons",
        "name": "Reddit r/hackathons",
        "url": "https://old.reddit.com/r/hackathons/new.rss",
        "tier": "rss",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
        "fallback_rss": (
            "https://news.google.com/rss/search?"
            "q=site:reddit.com/r/hackathons+OR+site:reddit.com/r/opensource+OR+"
            "site:reddit.com/r/developersIndia+OR+site:reddit.com/r/MachineLearning+hackathon"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    {
        "key": "reddit_opensource",
        "name": "Reddit r/opensource",
        "url": "https://old.reddit.com/r/opensource/new.rss",
        "tier": "rss",
        "tier_group": 1,
        "category": "opensource",
        "enabled": True,
        "fallback_rss": (
            "https://news.google.com/rss/search?"
            "q=site:reddit.com/r/hackathons+OR+site:reddit.com/r/opensource+OR+"
            "site:reddit.com/r/developersIndia+OR+site:reddit.com/r/MachineLearning+hackathon"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    {
        "key": "reddit_developersindia",
        "name": "Reddit r/developersIndia",
        "url": "https://old.reddit.com/r/developersIndia/new.rss",
        "tier": "rss",
        "tier_group": 1,
        "category": "india",
        "enabled": True,
        "fallback_rss": (
            "https://news.google.com/rss/search?"
            "q=site:reddit.com/r/hackathons+OR+site:reddit.com/r/opensource+OR+"
            "site:reddit.com/r/developersIndia+OR+site:reddit.com/r/MachineLearning+hackathon"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    {
        "key": "reddit_ml",
        "name": "Reddit r/MachineLearning",
        "url": "https://old.reddit.com/r/MachineLearning/new.rss",
        "tier": "rss",
        "tier_group": 1,
        "category": "ai_comp",
        "enabled": True,
        "fallback_rss": (
            "https://news.google.com/rss/search?"
            "q=site:reddit.com/r/hackathons+OR+site:reddit.com/r/opensource+OR+"
            "site:reddit.com/r/developersIndia+OR+site:reddit.com/r/MachineLearning+hackathon"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        ),
    },
    {
        "key": "devto_hackathon",
        "name": "Dev.to #hackathon",
        "url": "https://dev.to/feed/tag/hackathon",
        "tier": "rss",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
    },
    {
        "key": "devto_opensource",
        "name": "Dev.to #opensource",
        "url": "https://dev.to/feed/tag/opensource",
        "tier": "rss",
        "tier_group": 1,
        "category": "opensource",
        "enabled": True,
    },
    {
        "key": "kaggle",
        "name": "Kaggle",
        "url": "https://www.kaggle.com/blog/feed",
        "tier": "rss",
        "tier_group": 1,
        "category": "ai_comp",
        "enabled": True,
        "fallback_url": "https://www.kaggle.com/competitions",
    },
    {
        "key": "github_trending",
        "name": "GitHub Trending",
        "url": "https://github.com/trending/python?since=daily",
        "tier": "http",
        "tier_group": 1,
        "category": "opensource",
        "enabled": True,
        "api_url": "https://api.github.com/search/repositories",
        "item_type": "repo",
    },
    {
        "key": "devpost",
        "name": "Devpost",
        "url": "https://devpost.com/c/artificial-intelligence",
        "tier": "http",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
        "extra_url": "https://devpost.com/hackathons",
        "api_url": (
            "https://devpost.com/api/hackathons"
            "?themes[]=Machine+Learning/AI&status[]=open&status[]=upcoming"
        ),
    },
    {
        "key": "mlh",
        "name": "MLH",
        "url": "https://mlh.io/seasons/2027/events",
        "tier": "http",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
        "extra_url": "https://www.mlh.com/seasons/2026/events",
    },
    {
        "key": "zindi",
        "name": "Zindi",
        "url": "https://zindi.world/competitions",
        "tier": "http",
        "tier_group": 1,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/competitions/",
    },
    {
        "key": "drivendata",
        "name": "DrivenData",
        "url": "https://www.drivendata.org/competitions/",
        "tier": "http",
        "tier_group": 1,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/competitions/",
    },
    {
        "key": "aicrowd",
        "name": "AICrowd",
        "url": "https://www.aicrowd.com/challenges",
        "tier": "http",
        "tier_group": 1,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/challenges/",
    },
    {
        "key": "codabench",
        "name": "Codabench",
        "url": "https://www.codabench.org/competitions/public/",
        "tier": "http",
        "tier_group": 1,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/competitions/",
    },
    {
        "key": "hackster",
        "name": "Hackster.io",
        "url": "https://www.hackster.io/contests",
        "tier": "http",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
        "link_contains": "/contests/",
    },
    {
        "key": "hackaday",
        "name": "Hackaday",
        "url": "https://hackaday.io/contests",
        "tier": "http",
        "tier_group": 1,
        "category": "hackathon",
        "enabled": True,
        "link_contains": "/contest/",
    },
    {
        "key": "ethglobal",
        "name": "ETHGlobal",
        "url": "https://ethglobal.com/events",
        "tier": "http",
        "tier_group": 1,
        "category": "web3",
        "enabled": True,
        "link_contains": "/events/",
    },
    {
        "key": "taikai",
        "name": "TAIKAI",
        "url": "https://taikai.network/hackathons",
        "tier": "http",
        "tier_group": 1,
        "category": "web3",
        "enabled": True,
        "link_contains": "/hackathons/",
    },

    # ==================== TIER 2: Shared Playwright Browser ====================
    {
        "key": "unstop",
        "name": "Unstop",
        "url": "https://unstop.com/hackathons",
        "tier": "playwright",
        "tier_group": 2,
        "category": "india",
        "enabled": True,
        "api_url": (
            "https://unstop.com/api/public/opportunity/search-result"
            "?opportunity=hackathons&per_page=30&oppstatus=open"
        ),
        "link_contains": "/hackathons/",
    },
    {
        "key": "devfolio",
        "name": "Devfolio",
        "url": "https://devfolio.co/hackathons",
        "tier": "playwright",
        "tier_group": 2,
        "category": "india",
        "enabled": True,
        "link_contains": ".devfolio.co",
    },
    {
        "key": "dorahacks",
        "name": "DoraHacks",
        "url": "https://dorahacks.io/hackathon",
        "tier": "playwright",
        "tier_group": 2,
        "category": "web3",
        "enabled": True,
        "link_contains": "/hackathon/",
    },
    {
        "key": "lablab",
        "name": "Lablab.ai",
        "url": "https://lablab.build/ai-hackathons",
        "tier": "playwright",
        "tier_group": 2,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/ai-hackathons/",
    },
    {
        "key": "hackerearth",
        "name": "HackerEarth",
        "url": "https://www.hackerearth.com/challenges/hackathon/",
        "tier": "playwright",
        "tier_group": 2,
        "category": "hackathon",
        "enabled": True,
        "link_contains": "/challenges/",
    },
    {
        "key": "analyticsvidhya",
        "name": "Analytics Vidhya DataHack",
        "url": "https://datahack.analyticsvidhya.com/contest/all/",
        "tier": "playwright",
        "tier_group": 2,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/contest/",
    },
    {
        "key": "machinehack",
        "name": "MachineHack",
        "url": "https://machinehack.com/hackathons",
        "tier": "playwright",
        "tier_group": 2,
        "category": "ai_comp",
        "enabled": True,
        "link_contains": "/hackathons/",
    },
    {
        "key": "techgig",
        "name": "TechGig",
        "url": "https://www.techgig.com/challenge",
        "tier": "playwright",
        "tier_group": 2,
        "category": "india",
        "enabled": True,
        "link_contains": "/challenge/",
    },
    {
        "key": "geeksforgeeks",
        "name": "GeeksforGeeks Events",
        "url": "https://www.geeksforgeeks.org/events",
        "tier": "playwright",
        "tier_group": 2,
        "category": "india",
        "enabled": True,
        "link_contains": "/events/",
    },
    {
        "key": "superteam",
        "name": "Superteam Earn",
        "url": "https://earn.superteam.fun/",
        "tier": "playwright",
        "tier_group": 2,
        "category": "web3",
        "enabled": True,
        "link_contains": "/listings/",
    },

    # ==================== TIER 3: Open-Source Programs & Fellowships ====================
    {
        "key": "gsoc",
        "name": "Google Summer of Code",
        "url": "https://summerofcode.withgoogle.com/",
        "tier": "http",
        "tier_group": 3,
        "category": "opensource",
        "enabled": True,
        "item_type": "opensource",
    },
    {
        "key": "lfx",
        "name": "LFX Mentorship",
        "url": "https://mentorship.lfx.linuxfoundation.org/",
        "tier": "http",
        "tier_group": 3,
        "category": "opensource",
        "enabled": True,
        "item_type": "opensource",
    },
    {
        "key": "outreachy",
        "name": "Outreachy",
        "url": "https://www.outreachy.org/",
        "tier": "http",
        "tier_group": 3,
        "category": "opensource",
        "enabled": True,
        "item_type": "opensource",
    },
    {
        "key": "mlh_fellowship",
        "name": "MLH Fellowship",
        "url": "https://fellowship.mlh.io/",
        "tier": "http",
        "tier_group": 3,
        "category": "opensource",
        "enabled": True,
        "item_type": "opensource",
    },
    {
        "key": "mygov_innovate",
        "name": "MyGov / Innovate India",
        "url": "https://innovateindia.mygov.in/",
        "tier": "http",
        "tier_group": 3,
        "category": "india",
        "enabled": True,
        "item_type": "hackathon",
    },
]

# --- API & Delivery Settings (from environment variables / GitHub Secrets) ---
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_API_KEY_2: str = os.getenv("GEMINI_API_KEY_2", "").strip()
GEMINI_API_KEYS: list[str] = list(
    dict.fromkeys(k for k in (GEMINI_API_KEY, GEMINI_API_KEY_2) if k)
)
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

# Primary alert channel: Telegram Bot API
TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_MAX_MESSAGE_LEN: int = 3900
TELEGRAM_RATE_DELAY_SECONDS: float = 1.1

# Optional secondary backup: ntfy.sh
NTFY_SERVER: str = os.getenv("NTFY_SERVER", "https://ntfy.sh").strip().rstrip("/")
NTFY_TOPIC: str = os.getenv("NTFY_TOPIC", "").strip()

GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "").strip()

# --- Runtime Tuning ---
PER_SOURCE_TIMEOUT: float = float(os.getenv("PER_SOURCE_TIMEOUT", "25"))
REQUEST_TIMEOUT: float = float(os.getenv("REQUEST_TIMEOUT", "20"))
PLAYWRIGHT_CONCURRENCY: int = int(os.getenv("PLAYWRIGHT_CONCURRENCY", "3"))
MAX_BATCH_SIZE: int = int(os.getenv("MAX_BATCH_SIZE", "20"))
MAX_ITEMS_PER_SOURCE: int = int(os.getenv("MAX_ITEMS_PER_SOURCE", "20"))
MAX_ALERTS_PER_RUN: int = int(os.getenv("MAX_ALERTS_PER_RUN", "15"))
MIN_RELEVANCE_SCORE: int = int(os.getenv("MIN_RELEVANCE_SCORE", "7"))
FUZZY_MATCH_THRESHOLD: float = float(os.getenv("FUZZY_MATCH_THRESHOLD", "0.84"))
MIN_GITHUB_STARS_DAILY: int = int(os.getenv("MIN_GITHUB_STARS_DAILY", "50"))
MIN_GITHUB_STARS_TOTAL: int = int(os.getenv("MIN_GITHUB_STARS_TOTAL", "150"))

BASE_DIR: Path = Path(__file__).resolve().parent
SEEN_EVENTS_FILE: Path = BASE_DIR / "seen_events.json"

USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "en-US,en;q=0.9",
}
