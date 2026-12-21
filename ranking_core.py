"""Pure helpers for ChuniSupport chart lookup and ranking."""
from __future__ import annotations

from typing import Any

DIFFICULTIES = ("BASIC", "ADVANCED", "EXPERT", "MASTER", "ULTIMA")


def index_user(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep only chart data required for rankings, not the entire API payload."""
    player = payload.get("player") or {}
    records = payload.get("records") or {}
    result: dict[str, Any] = {
        "username": payload.get("username", ""),
        "player_name": player.get("name") or payload.get("username", ""),
        "rating": player.get("rating"),
        "updated_at": records.get("updated_at"),
        "charts": {},
    }
    for record in records.get("standard") or []:
        if not isinstance(record, dict) or not record.get("is_played"):
            continue
        chart_id = record.get("id")
        difficulty = (record.get("difficulty") or "").upper()
        score = record.get("score")
        if not chart_id or difficulty not in DIFFICULTIES or not isinstance(score, int):
            continue
        key = (chart_id, difficulty)
        existing = result["charts"].get(key)
        if existing is None or score > existing["score"]:
            result["charts"][key] = {
                "score": score,
                "combo_lamp": record.get("combo_lamp"),
                "clear_lamp": record.get("clear_lamp"),
                "updated_at": record.get("updated_at"),
            }
    return result


def rank_players(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Descending score; equal scores receive the same competition rank."""
    ordered = sorted(entries, key=lambda x: (-x["score"], x["discord_id"]))
    last_score = None
    current_rank = 0
    for index, entry in enumerate(ordered, 1):
        if entry["score"] != last_score:
            current_rank = index
            last_score = entry["score"]
        entry["rank"] = current_rank
    return ordered


def resolve_song(query: str, songs: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Prefer song ID or exact title. Return candidates for ambiguous searches."""
    term = query.strip().casefold()
    if not term:
        return None, []
    exact_ids = [s for s in songs if s["id"].casefold() == term]
    if exact_ids:
        return exact_ids[0], []
    exact_titles = [s for s in songs if s["title"].casefold() == term]
    if len(exact_titles) == 1:
        return exact_titles[0], []
    if exact_titles:
        return None, exact_titles
    matches = [s for s in songs if term in s["title"].casefold() or term in (s.get("reading") or "").casefold()]
    if len(matches) == 1:
        return matches[0], []
    return None, matches[:5]
