# ⚡ JobFinder

**Intelligent job matching and automated resume optimization platform.**

JobFinder sources jobs from Indian career portals and remote job boards worldwide, matches them against your uploaded resume using NLP, dynamically optimizes your resume when a match exceeds 60%, and initiates the application process — all automatically.

---

## 🔄 Workflow

```
┌──────────┐    ┌──────────────┐    ┌───────────────┐    ┌─────────────────┐    ┌───────────────┐
│  ⏰ Cron  │───▸│  🌐 Fetch    │───▸│  🎯 Match &   │───▸│  ✨ Tailor      │───▸│  📧 Apply &   │
│  Trigger  │    │  Jobs        │    │  Filter (≥60%) │    │  Resume (AI)    │    │  Notify       │
└──────────┘    └──────────────┘    └───────────────┘    └─────────────────┘    └───────────────┘
```

1. **Cron Trigger** — Scheduler runs at configurable intervals (default: 60 min)
2. **Fetch Jobs** — Scrapes RemoteOK, Himalayas, Arbeitnow, and Indian career portals
3. **Match & Filter** — TF-IDF + skills overlap scoring; keeps matches ≥ 60%
4. **Tailor Resume** — AI (GitHub Copilot) rewrites your resume for each job description
5. **Apply & Notify** — Creates application records and sends email notifications

---

## 🏗️ Project Structure

```
JobFinder/
├── backend/
│   ├── main.py                     # FastAPI app entry point
│   ├── config.py                   # Environment-based configuration
│   ├── models/
│   │   ├── database.py             # SQLAlchemy models & DB setup
│   │   └── schemas.py              # Pydantic request/response schemas
│   ├── services/
│   │   ├── resume_parser.py        # PDF/DOCX parsing → skills, experience, education
│   │   ├── job_scraper.py          # Multi-source job fetcher (APIs + scraping)
│   │   ├── job_matcher.py          # TF-IDF cosine + skills overlap scoring
│   │   ├── resume_optimizer.py     # AI-powered resume tailoring
│   │   ├── auto_applicant.py       # Application creation & email notifications
│   │   └── scheduler.py            # APScheduler cron-like workflow orchestrator
│   ├── routers/
│   │   ├── resumes.py              # Resume upload/management API
│   │   ├── jobs.py                 # Job listing/search/match API
│   │   └── applications.py         # Application tracking & auto-apply API
│   └── utils/
│       └── helpers.py              # Utility functions
├── frontend/
│   ├── index.html                  # Single-page dashboard UI
│   ├── styles.css                  # Dark theme styling
│   └── app.js                      # Frontend logic & API integration
├── data/                           # Runtime data (resumes, DB)
├── requirements.txt                # Python dependencies
├── .env.example                    # Environment variable template
└── README.md
```

---

## 🚀 Quick Start

### 1. Clone & Setup

```bash
cd JobFinder
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
copy .env.example .env
# Edit .env with your settings:
#   - GITHUB_TOKEN (required for AI resume optimization via GitHub Copilot)
#   - SMTP settings (optional, for email notifications)
```

### 3. Run

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** in your browser.

---

## 📡 API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/users/` | Create a user account |
| `POST` | `/resumes/upload/{user_id}` | Upload & parse a resume |
| `GET` | `/resumes/{user_id}` | List user's resumes |
| `GET` | `/resumes/detail/{resume_id}` | Parsed resume details |
| `POST` | `/jobs/fetch?keywords=...` | Fetch jobs from all sources |
| `GET` | `/jobs/` | Browse jobs (with filters) |
| `GET` | `/jobs/match/{resume_id}` | Match resume against all jobs |
| `POST` | `/applications/auto-apply/{user_id}/{resume_id}` | Full auto-apply pipeline |
| `GET` | `/applications/{user_id}` | List user's applications |
| `POST` | `/workflow/run` | Trigger the full workflow manually |

Interactive API docs: **http://localhost:8000/docs**

---

## ⚙️ Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `GITHUB_TOKEN` | — | GitHub PAT for AI resume optimization via Copilot |
| `LLM_MODEL` | `gpt-4o-mini` | LLM model (gpt-4o-mini, gpt-4o, o4-mini) |
| `MATCH_THRESHOLD` | `0.60` | Minimum match score to trigger optimization |
| `JOB_SCAN_INTERVAL_MINUTES` | `60` | How often the scheduler fetches new jobs |
| `SMTP_HOST` | `smtp.gmail.com` | SMTP server for email notifications |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_USER` | — | Email address for sending notifications |
| `SMTP_PASSWORD` | — | Email password / app password |
| `NOTIFICATION_EMAIL` | — | Where to send notifications |

---

## 🧠 How Matching Works

The match score is a composite of three signals:

| Component | Weight | Method |
|-----------|--------|--------|
| **Text Similarity** | 40% | TF-IDF cosine similarity between resume and job description |
| **Skills Overlap** | 40% | Intersection of detected skills vs. job requirements |
| **Keyword Frequency** | 20% | Top-20 job keywords found in resume |

Jobs scoring **≥ 60%** trigger the resume optimization and application pipeline.

---

## 📋 Job Sources

| Source | Type | Focus |
|--------|------|-------|
| **RemoteOK** | API | Remote jobs worldwide |
| **Himalayas** | API | Remote-first companies |
| **Arbeitnow** | API | Remote + international listings |
| **Indian Portals** | Web search | Company career pages in India |

---

## 🔒 Notes

- The platform works **without** a GitHub token — it falls back to template-based keyword injection for resume optimization.
- Email notifications are **optional** — the system tracks applications in the database regardless.
- All data is stored locally in an SQLite database (`data/jobfinder.db`).
- The frontend is served directly by FastAPI — no separate build step needed.
