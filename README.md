# ☕ Cafe Finder

Find good cafes near you, **ranked by what matters to you**: distance, opening hours, what other people liked, and your own taste.

![Cafe Finder screenshot](docs/screenshot.png)

[![CI](https://github.com/farras1508/cafe-finder/actions/workflows/ci.yml/badge.svg)](https://github.com/farras1508/cafe-finder/actions/workflows/ci.yml)

## Features

- **Search by area or your location**: cafes come from OpenStreetMap (Overpass + Nominatim), so there are no paid API keys
- **Match score (0–100)** for every cafe, with a breakdown of why it ranked where it did
- **Tune the ranking**: sliders for how much distance, opening hours, community likes and your taste matter
- **Favourites and 👍/👎 feedback** that change future rankings
- **Filters**: open now, Wi-Fi, outdoor seating, saved only
- **Works on phones**: the list becomes a draggable bottom sheet; supports light and dark mode

## How the ranking works

```
score = 100 × (w_quality·quality + w_distance·distance + w_open·open + w_pref·pref)
```

- **quality**: a Bayesian average of likes, so 1 like out of 1 vote doesn't beat 40 out of 50
- **distance**: closer is better, scaled to the search radius
- **open**: parsed from OpenStreetMap `opening_hours`, in the area's local time zone
- **pref**: your own saves and votes

The ranking code is made of pure functions in [`backend/app/ranking.py`](backend/app/ranking.py), with unit tests.

## Tech stack

| Part | Tools |
|------|-------|
| Backend | Python 3.11, FastAPI, SQLAlchemy, Alembic, httpx |
| Data | PostgreSQL 16, Redis (caching + rate limiting) |
| Frontend | Vanilla JavaScript, Vite, Leaflet |
| Quality | pytest, ruff, GitHub Actions CI |
| Deploy | Docker (multi-stage build serving the API and the frontend) |

## Engineering notes

- **Caching:** OpenStreetMap results are cached in Redis, so repeat searches are instant and the free public servers aren't overloaded.
- **Rate limiting:** each visitor gets 30 searches a minute (HTTP 429 with `Retry-After`).
- **Graceful failure:** if Redis is down, the app keeps working without the cache. If OpenStreetMap is busy, users get a friendly message instead of a crash.
- **Tests without external services:** the tests use SQLite and an in-memory cache, and mock the OpenStreetMap calls, so CI needs no external services.

## Run it locally

You need Python 3.11, Node 22 and Docker.

```bash
# 1. Database and Redis
docker compose up -d

# 2. Backend (http://localhost:8000, API docs at /docs)
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload

# 3. Frontend (http://localhost:5173), in a second terminal
cd frontend
npm install
npm run dev
```

Run the tests with `cd backend && pytest`.

Or run everything as one container: `docker compose --profile app up --build`, then open http://localhost:8080.

## Credits

Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.