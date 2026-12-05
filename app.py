import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import psycopg
import requests
from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
APP_PORT = int(os.getenv("PORT", "8080"))
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
LINKS_FILE = BASE_DIR / "stream_links.json"

try:
    TIMEZONE = ZoneInfo("Europe/Tirane")
except ZoneInfoNotFoundError:
    TIMEZONE = timezone(timedelta(hours=1))

CACHE_TTL_SECONDS = 180
_CACHE = {"expires_at": 0.0, "matches": []}

FULL_COMPETITION_SLUGS = {
    "uefa.champions": "UEFA Champions League",
    "fifa.world": "FIFA World Cup",
    "uefa.euro": "UEFA Euro",
}

TEAM_FILTERED_SLUGS = {
    "ger.1": "Bundesliga",
    "esp.1": "La Liga",
    "ita.1": "Serie A",
    "eng.1": "Premier League",
    "uefa.nations": "UEFA Nations League",
    "fifa.worldq.uefa": "Kualifikueset e Botërorit",
    "uefa.euroq": "Kualifikueset e Euro",
    "fifa.friendly": "Ndeshje Miqësore",
}

SELECTED_TEAMS = [
    "bayern",
    "barcelona",
    "albania",
    "skenderbeu",
    "germany",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

app = Flask(__name__, static_folder=str(BASE_DIR), static_url_path="")


def init_db() -> None:
    if not DATABASE_URL:
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS match_links (
                    id SERIAL PRIMARY KEY,
                    match_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    url TEXT NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
                """
            )
        conn.commit()


def read_stream_links() -> dict[str, list[dict]]:
    if DATABASE_URL:
        links_map: dict[str, list[dict]] = {}
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, match_id, label, url FROM match_links ORDER BY id ASC;")
                for row_id, match_id, label, url in cur.fetchall():
                    links_map.setdefault(str(match_id), []).append(
                        {"id": row_id, "label": label, "url": url}
                    )
        return links_map

    if not LINKS_FILE.exists():
        return {}
    try:
        with LINKS_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def sanitize_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"https://{cleaned}"
    return cleaned


def normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.strip().lower()


def is_selected_team(name: str) -> bool:
    norm = normalize_text(name)
    if not norm:
        return False
    if any(skip in norm for skip in ("women", "femenil", "u17", "u19", "u21", "ii", "b team")):
        return False
    return any(target in norm for target in SELECTED_TEAMS)


def parse_tirana_dt(iso_str: str) -> datetime | None:
    raw = (iso_str or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TIMEZONE)
    except ValueError:
        return None


def translate_status(status_obj: dict, home_score: str, away_score: str) -> str:
    state = ((status_obj.get("type") or {}).get("state")) or "pre"
    detail = ((status_obj.get("type") or {}).get("shortDetail")) or ""

    if state == "in":
        return f"LIVE ({detail}) • Rezultati: {home_score} - {away_score}"
    if state == "post":
        return f"Përfunduar • Rezultati: {home_score} - {away_score}"
    return "Programuar • Nuk ka filluar ende"


def fetch_espn_single_day(slug: str, fallback_league: str, yyyymmdd: str, include_all: bool, today_d, tomorrow_d) -> list[dict]:
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
    resp = requests.get(url, params={"dates": yyyymmdd}, headers=HEADERS, timeout=10)
    if resp.status_code in (400, 404):
        return []
    resp.raise_for_status()

    events = (resp.json() or {}).get("events") or []
    results: list[dict] = []

    for ev in events:
        local_dt = parse_tirana_dt(ev.get("date") or "")
        if local_dt is None:
            continue

        if local_dt.date() == today_d:
            day_label = "Sot"
        elif local_dt.date() == tomorrow_d:
            day_label = "Nesër"
        else:
            continue

        comp = (ev.get("competitions") or [{}])[0]
        competitors = comp.get("competitors") or []
        if len(competitors) < 2:
            continue

        home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

        home_name = ((home_c.get("team") or {}).get("displayName")) or ""
        away_name = ((away_c.get("team") or {}).get("displayName")) or ""

        if not include_all and not (is_selected_team(home_name) or is_selected_team(away_name)):
            continue

        home_score = str(home_c.get("score") or "0")
        away_score = str(away_c.get("score") or "0")
        venue = ((comp.get("venue") or {}).get("fullName")) or "Nuk specifikohet"

        broadcasts = comp.get("broadcasts") or []
        channel_names = [
            name
            for b in broadcasts
            for name in (b.get("names") or [])
            if name
        ]
        channel_str = ", ".join(channel_names) if channel_names else "Nuk specifikohet"

        results.append(
            {
                "id": str(ev.get("id") or f"{slug}-{home_name}-{away_name}"),
                "dayLabel": day_label,
                "homeTeam": home_name,
                "awayTeam": away_name,
                "competition": fallback_league,
                "time": local_dt.strftime("%H:%M"),
                "channel": channel_str,
                "stadium": venue,
                "status": translate_status(comp.get("status") or {}, home_score, away_score),
            }
        )

    return results


def get_matches_cached(force_refresh: bool = False) -> list[dict]:
    now_ts = time.time()
    if not force_refresh and now_ts < float(_CACHE["expires_at"]) and _CACHE["matches"]:
        base_matches = list(_CACHE["matches"])
    else:
        now_tirana = datetime.now(TIMEZONE)
        today_d = now_tirana.date()
        tomorrow_d = (now_tirana + timedelta(days=1)).date()
        query_dates = [
            today_d.strftime("%Y%m%d"),
            tomorrow_d.strftime("%Y%m%d"),
            (tomorrow_d + timedelta(days=1)).strftime("%Y%m%d"),
        ]

        collected: list[dict] = []
        seen_ids: set[str] = set()

        all_sources = [
            (slug, name, True) for slug, name in FULL_COMPETITION_SLUGS.items()
        ] + [
            (slug, name, False) for slug, name in TEAM_FILTERED_SLUGS.items()
        ]

        for slug, league_name, include_all in all_sources:
            for d_str in query_dates:
                try:
                    items = fetch_espn_single_day(slug, league_name, d_str, include_all, today_d, tomorrow_d)
                except requests.RequestException as exc:
                    print(f"[WARN] {slug} ({d_str}): {exc}")
                    continue

                for item in items:
                    if item["id"] not in seen_ids:
                        seen_ids.add(item["id"])
                        collected.append(item)

        collected.sort(key=lambda m: (0 if m["dayLabel"] == "Sot" else 1, m["time"]))
        if collected:
            _CACHE["matches"] = collected
            _CACHE["expires_at"] = now_ts + CACHE_TTL_SECONDS
        base_matches = list(collected)

    links_map = read_stream_links()
    return [
        {**match, "streamLinks": links_map.get(str(match["id"]), [])}
        for match in base_matches
    ]


init_db()


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/api/matches")
def api_matches():
    force = request.args.get("refresh") == "1"
    return jsonify(get_matches_cached(force_refresh=force))


@app.get("/api/matches/<match_id>/links")
def get_match_links(match_id: str):
    links_map = read_stream_links()
    return jsonify(links_map.get(str(match_id), []))


@app.post("/api/matches/<match_id>/links")
def add_match_link(match_id: str):
    payload = request.get_json(silent=True) or {}
    url = sanitize_url(payload.get("url") or "")
    label = (payload.get("label") or "").strip() or "Shiko Transmetimin"

    if not url:
        return jsonify({"error": "Mungon adresa e lidhjes."}), 400

    key = str(match_id)
    if DATABASE_URL:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO match_links (match_id, label, url) VALUES (%s, %s, %s);",
                    (key, label, url),
                )
            conn.commit()
        return jsonify(read_stream_links().get(key, [])), 201

    links_map = read_stream_links()
    current = list(links_map.get(key) or [])
    current.append({"label": label, "url": url})
    links_map[key] = current
    with LINKS_FILE.open("w", encoding="utf-8") as f:
        json.dump(links_map, f, ensure_ascii=False, indent=2)
    return jsonify(current), 201


@app.delete("/api/matches/<match_id>/links/<int:link_index>")
def delete_match_link(match_id: str, link_index: int):
    key = str(match_id)
    links_map = read_stream_links()
    current = list(links_map.get(key) or [])
    if link_index < 0 or link_index >= len(current):
        return jsonify({"error": "Lidhja nuk u gjet."}), 404

    if DATABASE_URL:
        row_id = current[link_index]["id"]
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM match_links WHERE id = %s AND match_id = %s;", (row_id, key))
            conn.commit()
        return jsonify(read_stream_links().get(key, []))

    current.pop(link_index)
    links_map[key] = current
    with LINKS_FILE.open("w", encoding="utf-8") as f:
        json.dump(links_map, f, ensure_ascii=False, indent=2)
    return jsonify(current)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=APP_PORT, debug=True)