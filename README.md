# HackathonSniper 🎯

Zero-cost automated **Global AI Hackathon, Data Science Competition & Open-Source Program Radar**.

Every day at **8:00 AM IST (02:30 UTC)** via GitHub Actions, HackathonSniper concurrently scans **36 platforms** across 3 tiers, deduplicates cross-listed events by URL and fuzzy title matching, filters strictly with **Google Gemini 2.5 Flash** (structured JSON output + dual-key failover + keyword fallback), scores each opportunity `1–10` for an undergraduate **B.Tech CSE (Data Science) student in India**, extracts **team size requirements**, and sends crisp HTML cards to **Telegram** (with an optional `ntfy.sh` backup).

---

## Features

- **36-Source Concurrent Plugin Architecture** (`asyncio.gather` + per-source 25s timeout)
  - **Tier 1 (21 fast RSS & HTTP/API sources):** Google News RSS (AI Hackathons + OS Programs), Hacker News RSS, Reddit RSS (`r/hackathons`, `r/opensource`, `r/developersIndia`, `r/MachineLearning`), Dev.to (`#hackathon`, `#opensource`), Kaggle, GitHub Trending & Search API, Devpost, MLH, Zindi, DrivenData, AICrowd, Codabench, Hackster.io, Hackaday, ETHGlobal, TAIKAI.
  - **Tier 2 (10 JS-rendered sources via one shared Playwright Chromium context):** Unstop (API first + Playwright fallback), Devfolio, DoraHacks, Lablab.ai, HackerEarth, Analytics Vidhya DataHack, MachineHack, TechGig, GeeksforGeeks Events, Superteam Earn.
  - **Tier 3 (5 official program status/deadline watchers):** Google Summer of Code, LFX Mentorship, Outreachy, MLH Fellowship, MyGov / Innovate India.
- **Cross-Source Deduplication:** Collapses duplicate listings across news/RSS and hackathon platforms using normalized URLs and fuzzy title matching before calling Gemini.
- **Smart Gemini Filtering & Team Size Extraction:** Scores events `1–10` (`MIN_RELEVANCE_SCORE = 7`), extracts `team_min`, `team_max`, and formatted `team_size_text` (`Solo (1 member)`, `Fixed: X members`, `X–Y members`, `Up to Y members`, `Min X members`, `Not specified`), and fails over automatically across `GEMINI_API_KEY` → `GEMINI_API_KEY_2` → keyword fallback.
- **Telegram-First Rich Alerts:** Sends a daily summary header plus one HTML card per opportunity (capped at `MAX_ALERTS_PER_RUN = 15`) with an inline **🚀 Open Registration** button, `< 3,900` character safety chunking, `1.1s` rate-limit pacing, and HTTP `429` `retry_after` backoff.
- **Zero-Cost Automation:** GitHub Actions runs daily at `02:30 UTC` (`8:00 AM IST`) with `timeout-minutes: 12` and auto-commits `seen_events.json` back to the repo.

---

## Project Structure

| File | Purpose |
| --- | --- |
| `config.py` | 36-source tiered registry, keywords, eligibility profile, caps, and env vars |
| `sources.py` | Concurrent Tier 1/2/3 plugin fetchers with shared `httpx` & Playwright clients |
| `filter_ai.py` | Cross-source dedup, Gemini structured JSON scoring, team size extraction, dual-key failover |
| `notifier.py` | Telegram Bot API rich HTML cards + inline button (`ntfy.sh` optional backup) |
| `main.py` | CLI runner (`--tier`, `--source`, `--dry-run`, `--include-repos`, `--test-telegram`) |
| `seen_events.json` | Deduplication state auto-committed by GitHub Actions |
| `.github/workflows/hackathon_sniper.yml` | Daily 02:30 UTC (8:00 AM IST) workflow + manual `workflow_dispatch` |

---

## 1. Local Setup & Testing (Windows PowerShell)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Install Playwright Chromium (needed for Tier 2 JS-rendered sites)
playwright install chromium

# 4. Create your local .env (gitignored)
Copy-Item .env.example .env
# Edit .env and add TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, GEMINI_API_KEY (and optional GEMINI_API_KEY_2)

# 5. Verify Telegram delivery immediately
python main.py --test-telegram

# 6. Fast Tier 1 dry-run (RSS + public APIs/HTTP only, zero browser overhead)
python main.py --tier 1 --dry-run

# 7. Test a single source
python main.py --source devpost --dry-run

# 8. Full dry-run across all 3 tiers (including trending GitHub AI repos)
python main.py --dry-run --include-repos

# 9. Live run (sends Telegram alerts & updates seen_events.json)
python main.py
```

---

## 2. GitHub Secrets & Actions Setup

1. Go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `TELEGRAM_BOT_TOKEN` — From `@BotFather`
   - `TELEGRAM_CHAT_ID` — Your Telegram chat ID
   - `GEMINI_API_KEY` — Primary free API key from [Google AI Studio](https://aistudio.google.com/)
   - `GEMINI_API_KEY_2` *(optional)* — Backup Gemini key for automatic failover
   - `NTFY_TOPIC` *(optional)* — Secondary backup push topic on [ntfy.sh](https://ntfy.sh/)
2. Go to **Settings → Actions → General → Workflow permissions**:
   - Select **Read and write permissions** → **Save** (required to auto-commit `seen_events.json`).
3. Go to **Actions → HackathonSniper Daily Radar → Run workflow** to test manually (you can toggle `tier`, `source`, `dry_run`, and `include_repos`).

The workflow runs automatically every day at **8:00 AM IST (02:30 UTC)**.

---

## License

MIT — built for zero-cost automated opportunity tracking.
