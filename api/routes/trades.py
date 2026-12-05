import asyncio

import requests
from fastapi import APIRouter, HTTPException

from helpers.common import CACHE_TTL, STATS_PROXY, STATS_TIMEOUT, TEAMS, cache
from helpers.decorators import route_error_handler
from helpers.logger import log_exceptions
from helpers.stats import load_players_dict, with_retry

router = APIRouter()

NBA_PLAYER_MOVEMENT_URL = (
    "https://stats.nba.com/js/data/playermovement/NBA_Player_Movement.json"
)

_NBA_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.nba.com",
    "Referer": "https://www.nba.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36",
    "x-nba-stats-origin": "stats",
    "x-nba-stats-token": "true",
}


@router.get("/api/trades")
@route_error_handler("Failed to fetch trades")
async def get_trades():
    """Get NBA player movement transactions with resolved team and player names"""
    cached = cache.get("trades")
    if cached is not None:
        return cached

    _unavailable = object()

    def _sync():
        proxies = {"https": STATS_PROXY} if STATS_PROXY else None

        def _fetch():
            r = requests.get(
                NBA_PLAYER_MOVEMENT_URL,
                headers=_NBA_HEADERS,
                timeout=STATS_TIMEOUT,
                proxies=proxies,
            )
            r.raise_for_status()
            return r

        try:
            resp = with_retry(_fetch)
        except requests.RequestException as e:
            log_exceptions(e)
            return _unavailable
        try:
            data = resp.json()
        except ValueError:
            return _unavailable

        rows = data.get("NBA_Player_Movement", {}).get("rows", [])
        players_dict = load_players_dict()

        transactions = []
        for row in rows:
            try:
                team_id = int(row.get("TEAM_ID") or 0)
                player_id = int(row.get("PLAYER_ID") or 0)
            except (ValueError, TypeError):
                continue
            date_raw = row.get("TRANSACTION_DATE", "")
            date_key = date_raw[:10] if date_raw else ""

            tricode, team_name = TEAMS.get(team_id, ("", "Unknown Team"))

            player_row = players_dict.get(player_id)
            player_name = (
                player_row[1]
                if player_row
                else (
                    row.get("PLAYER_SLUG", "").replace("-", " ").title()
                    or "Unknown Player"
                )
            )

            transactions.append(
                {
                    "date": date_key,
                    "teamTricode": tricode,
                    "teamName": team_name,
                    "playerId": player_id or None,
                    "playerName": player_name,
                    "type": row.get("Transaction_Type", ""),
                    "description": row.get("TRANSACTION_DESCRIPTION", ""),
                }
            )

        transactions.sort(key=lambda x: x["date"], reverse=True)
        return {"transactions": transactions, "total": len(transactions)}, bool(
            players_dict
        )

    result = await asyncio.to_thread(_sync)
    if result is _unavailable:
        raise HTTPException(
            status_code=503, detail="Failed to fetch player movement data"
        )
    result, names_resolved = result
    ttl = CACHE_TTL["trades"] if names_resolved else CACHE_TTL["leaders"]
    cache.set("trades", result, ttl)
    return result
