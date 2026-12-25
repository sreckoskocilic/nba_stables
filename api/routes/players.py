import asyncio
import re
from concurrent.futures import wait
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Path, Query
from nba_api.stats.endpoints import (
    commonplayerinfo,
    playercareerstats,
    playergamelogs,
    playerprofilev2,
)

from constants import ET_SUFFIX, STATUS_SCHEDULED
from helpers.common import CACHE_TTL, STATS_TIMEOUT, cache, executor
from helpers.decorators import route_error_handler
from helpers.logger import log_exceptions
from helpers.stats import (
    _TZ_CET,
    _today_et,
    call_stats,
    fix_encoding,
    fold_name,
    game_label,
    get_cached_boxscore_v3,
    get_cached_live_boxscore,
    get_cached_scoreboard,
    get_current_season,
    get_wnba_current_season,
    live_status_text,
    load_players_dict,
    load_players_with_lower,
    parse_iso_minutes,
    parse_minutes,
)

router = APIRouter()


def _avg_pct(row, h, gp):

    def avg(key):
        return round((row[h[key]] or 0) / gp, 1)

    def pct(key):
        val = row[h[key]]
        return round(val * 100, 1) if val else 0.0

    return avg, pct


def _game_log_entry(r: dict) -> dict:
    return {
        "matchup": game_label(r["GAME_DATE"], r["MATCHUP"]),
        "minutes": (r["MIN_SEC"] or "").split(":")[0],
        "points": r["PTS"],
        "fg": f"{r['FGM']}/{r['FGA']}",
        "threePointers": f"{r['FG3M']}/{r['FG3A']}",
        "ft": f"{r['FTM']}/{r['FTA']}",
        "rebounds": r["REB"],
        "assists": r["AST"],
        "blocks": r["BLK"],
        "steals": r["STL"],
        "fouls": r["PF"],
    }


@router.get("/api/players/search")
@route_error_handler("Failed to search players")
async def search_players(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    league: str = Query(default="nba"),
):
    cleaned = " ".join(q.split())
    if not cleaned:
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    if not re.match(r"^[\w\s.'-]+$", cleaned):
        raise HTTPException(status_code=400, detail="Invalid characters in query")

    league_id = "10" if league == "wnba" else "00"

    def _sync():
        players = load_players_with_lower(league_id)
        results = []
        query = fold_name(cleaned)

        total = 0

        for player, player_lower in players:
            if query in player_lower:
                if total >= offset and len(results) < limit:
                    results.append({"id": player[0], "name": player[1]})
                total += 1

        return {"players": results, "total": total, "limit": limit, "offset": offset}

    return await asyncio.to_thread(_sync)


def _tracker_status(game: dict) -> str:
    status = live_status_text(game)
    if status.lower() == "pregame" or ET_SUFFIX in status:
        start = datetime.fromisoformat(game["gameTimeUTC"]).astimezone(_TZ_CET)
        return start.strftime("%H:%M")
    return status


@router.get("/api/players/stats")
@route_error_handler("Failed to fetch player stats")
async def get_player_stats(
    ids: str = Query(...),
    league: str = Query(default="nba"),
):
    players_ids = {
        int(pid)
        for pid in (p.strip() for p in ids.split(","))
        if pid.isascii() and pid.isdigit()
    }

    if not players_ids:
        return {"players": []}

    if len(players_ids) > 25:
        raise HTTPException(status_code=400, detail="Too many player IDs (max 25)")

    league_id = "10" if league == "wnba" else "00"

    def _sync():
        results = []
        # all games, not the player's team: team IDs go stale after trades
        soon_utc = (datetime.now(UTC) + timedelta(hours=1)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        try:
            # the CDN publishes zero-stat pregame boxscores about an hour before tip-off
            relevant_games = [
                game
                for game in get_cached_scoreboard(league_id)
                if game["gameStatus"] >= 2 or game["gameTimeUTC"] <= soon_utc
            ]
        except Exception as ex:
            log_exceptions(ex, "player_tracker_scoreboard")
            relevant_games = []

        def fetch_player_boxscore(game):
            try:
                return get_cached_live_boxscore(game["gameId"], league_id=league_id)
            except Exception as ex:
                if game["gameStatus"] >= 2:
                    log_exceptions(ex, f"game_id={game['gameId']}")
                return None

        futures = [executor.submit(fetch_player_boxscore, g) for g in relevant_games]
        done, pending = wait(futures, timeout=STATS_TIMEOUT)
        if pending:
            log_exceptions(
                TimeoutError(f"{len(pending)} boxscore(s) timed out"),
                "player_tracker_timeout",
            )
        boxscores = [f.result() for f in futures if f in done]

        for bs in boxscores:
            if not bs:
                continue
            live = bs["game"].get("gameStatus") == 2
            scheduled = bs["game"].get("gameStatus") == STATUS_SCHEDULED
            status = _tracker_status(bs["game"])
            for team_key, opponent_key in [
                ("homeTeam", "awayTeam"),
                ("awayTeam", "homeTeam"),
            ]:
                team = bs["game"][team_key]
                opponent = bs["game"][opponent_key]
                score = "" if scheduled else f"{team['score']}-{opponent['score']}"
                for player in team["players"]:
                    if (
                        player["personId"] in players_ids
                        and player["status"] == "ACTIVE"
                    ):
                        stats = player["statistics"]
                        results.append(
                            {
                                "id": player["personId"],
                                "name": fix_encoding(player["name"]),
                                "team": team["teamTricode"],
                                "score": score,
                                "status": status,
                                "minutes": parse_iso_minutes(stats["minutes"]),
                                "points": stats["points"],
                                "fg": f"{stats['fieldGoalsMade']}/{stats['fieldGoalsAttempted']}",
                                "threePointers": f"{stats['threePointersMade']}/{stats['threePointersAttempted']}",
                                "ft": f"{stats['freeThrowsMade']}/{stats['freeThrowsAttempted']}",
                                "rebounds": stats["reboundsTotal"],
                                "assists": stats["assists"],
                                "blocks": stats["blocks"],
                                "steals": stats["steals"],
                                "fouls": stats["foulsPersonal"],
                                "onCourt": live and player.get("oncourt") == "1",
                            }
                        )

        return {"players": results}

    return await asyncio.to_thread(_sync)


@router.get("/api/games/{game_id}/players")
@route_error_handler("Failed to fetch game players")
async def get_game_players(
    game_id: str = Path(..., pattern=r"^(?:00[1-6]|10[0-9])\d{7}$"),
):
    cache_key = f"game_players_{game_id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    is_wnba = game_id.startswith("10")

    league_id = "10" if is_wnba else "00"

    def _sync():
        try:
            return _game_players_from_live(game_id, league_id=league_id)
        except Exception as ex:
            log_exceptions(ex, f"game_players_live_fallback game_id={game_id}")
            unfinished = {
                g["gameId"]
                for g in get_cached_scoreboard(league_id)
                if g["gameStatus"] != 3
            }
            if game_id in unfinished:
                raise
            return _game_players_from_v3(game_id)

    result = await asyncio.to_thread(_sync)
    if result["status"].startswith("Final"):
        cache.set(cache_key, result, CACHE_TTL["historical"])
    return result


def _player_box_entry(
    player_id, name: str, minutes: str, stats: dict, starter: bool
) -> dict:
    fgm = stats["fieldGoalsMade"]
    fga = stats["fieldGoalsAttempted"]
    return {
        "playerId": player_id,
        "name": name,
        "starter": starter,
        "minutes": minutes,
        "points": stats["points"],
        "rebounds": stats["reboundsTotal"],
        "offRebounds": stats["reboundsOffensive"],
        "defRebounds": stats["reboundsDefensive"],
        "assists": stats["assists"],
        "steals": stats["steals"],
        "blocks": stats["blocks"],
        "turnovers": stats["turnovers"],
        "fouls": stats["foulsPersonal"],
        "fg": f"{fgm}/{fga}",
        "fgPct": round(fgm / fga, 3) if fga > 0 else 0,
        "threePt": f"{stats['threePointersMade']}/{stats['threePointersAttempted']}",
        "ft": f"{stats['freeThrowsMade']}/{stats['freeThrowsAttempted']}",
        "plusMinus": round(stats["plusMinusPoints"] or 0),
    }


def _finalize_game_players(
    game_id: str,
    status: str,
    teams: list,
    arena: str = "",
    attendance: int = 0,
    officials: list | None = None,
    lead_changes: int | None = None,
    times_tied: int | None = None,
) -> dict:
    return {
        "gameId": game_id,
        "status": status,
        "arena": arena,
        "attendance": attendance,
        "officials": officials or [],
        "leadChanges": lead_changes,
        "timesTied": times_tied,
        "teams": teams,
    }


_INACTIVE_REASONS = {
    "INACTIVE_GLEAGUE_TWOWAY": "G League two-way",
    "INACTIVE_GLEAGUE_ON_ASSIGNMENT": "G League assignment",
    "INACTIVE_COACH": "Coach's decision",
    "INACTIVE_NOT_WITH_TEAM": "Not with team",
}


def _inactive_reason(player: dict) -> str:
    desc = (player.get("notPlayingDescription") or "").split(";")[0].strip()
    if desc:
        return desc
    reason = player.get("notPlayingReason") or ""
    return _INACTIVE_REASONS.get(
        reason, reason.removeprefix("INACTIVE_").replace("_", " ").capitalize()
    )


def _team_flow(stats: dict) -> dict:
    return {
        "paint": stats["pointsInThePaint"],
        "secondChance": stats["pointsSecondChance"],
        "fastBreak": stats["pointsFastBreak"],
        "offTurnovers": stats["pointsFromTurnovers"],
        "bench": stats["benchPoints"],
        "biggestLead": stats["biggestLead"],
        "biggestRun": stats["biggestScoringRun"],
    }


def _game_players_from_live(game_id: str, league_id: str = "00") -> dict:
    bs = get_cached_live_boxscore(game_id, league_id=league_id)
    game = bs["game"]

    teams = []
    live = game.get("gameStatus") == 2

    for team_key in ["homeTeam", "awayTeam"]:
        team = game[team_key]
        periods = [{"score": p.get("score", 0)} for p in team.get("periods", [])]
        team_stats = team.get("statistics")
        team_data = {
            "name": f"{team['teamCity']} {team['teamName']}",
            "tricode": team["teamTricode"],
            "score": team["score"],
            "periods": periods,
            "flow": _team_flow(team_stats) if team_stats else None,
            "players": [],
            "inactive": [],
        }

        for player in team["players"]:
            name = fix_encoding(player["name"])
            if player["status"] != "ACTIVE":
                team_data["inactive"].append(
                    {
                        "playerId": player.get("personId"),
                        "name": name,
                        "reason": _inactive_reason(player),
                    }
                )
                continue
            stats = player["statistics"]
            row = _player_box_entry(
                player.get("personId"),
                name,
                parse_iso_minutes(stats["minutes"]),
                stats,
                player.get("starter") == "1",
            )
            if live:
                row["onCourt"] = player.get("oncourt") == "1"
            team_data["players"].append(row)

        team_data["players"].sort(
            key=lambda x: parse_minutes(x["minutes"]),
            reverse=True,
        )
        teams.append(team_data)

    arena_data = game.get("arena") or {}
    arena_name = arena_data.get("arenaName") or ""
    arena_city = arena_data.get("arenaCity") or ""
    arena = (
        f"{arena_name}, {arena_city}"
        if arena_name and arena_city
        else arena_name or arena_city
    )

    officials = []
    for o in game.get("officials") or []:
        name = o.get("name")
        if not name:
            first = o.get("firstName", "")
            last = o.get("familyName", "")
            name = f"{first} {last}".strip()
        if name:
            officials.append({"name": name})

    home_stats = game["homeTeam"].get("statistics") or {}
    return _finalize_game_players(
        game_id,
        live_status_text(game),
        teams,
        arena=arena,
        attendance=game.get("attendance") or 0,
        officials=officials,
        lead_changes=home_stats.get("leadChanges"),
        times_tied=home_stats.get("timesTied"),
    )


def _game_players_from_v3(game_id: str) -> dict:
    box = get_cached_boxscore_v3(game_id)

    teams_by_id: dict = {}
    home_id = None

    for row in box["data"]:
        stats = dict(zip(box["headers"], row))
        home_id = stats["homeTeamId"]
        team = teams_by_id.setdefault(
            stats["teamId"],
            {
                "name": f"{stats['teamCity']} {stats['teamName']}",
                "tricode": stats["teamTricode"],
                "score": 0,
                "periods": [],
                "flow": None,
                "players": [],
                "inactive": [],
            },
        )
        team["score"] += stats["points"] or 0
        minutes = stats["minutes"] or ""
        if not minutes or minutes == "0:00":
            continue
        name = fix_encoding(
            f"{stats['firstName'] or ''} {stats['familyName'] or ''}".strip()
        )
        team["players"].append(
            _player_box_entry(
                stats.get("personId"), name, minutes, stats, bool(stats["position"])
            )
        )

    teams = [
        teams_by_id[tid] for tid in sorted(teams_by_id, key=lambda t: t != home_id)
    ]
    for team in teams:
        team["players"].sort(key=lambda x: parse_minutes(x["minutes"]), reverse=True)

    return _finalize_game_players(game_id, "Final", teams)


@router.get("/api/players/{player_id}/last-n-games")
@route_error_handler("Failed to fetch last N games")
async def get_last_n_games_stats(
    player_id: int = Path(..., gt=0),
    n: int = Query(default=5, ge=1, le=15),
    league: str = Query(default="nba"),
):
    league_id = "10" if league == "wnba" else "00"
    season_fn = get_wnba_current_season if league_id == "10" else get_current_season
    cache_key = f"last_n_games_{league_id}_{player_id}_{n}_{season_fn()}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    _not_found = object()
    _unavailable = object()

    def _sync():
        players_dict = load_players_dict(league_id)
        player = players_dict.get(player_id)
        if not player:
            return _not_found

        player_name = fix_encoding(player[1])

        season = season_fn()
        raw_cache_key = f"player_games_raw_{league_id}_{season}_{player_id}"
        cached = cache.get(raw_cache_key)
        if cached is None:
            try:
                logs = [
                    call_stats(
                        playergamelogs.PlayerGameLogs,
                        player_id_nullable=player_id,
                        season_nullable=season,
                        season_type_nullable=season_type,
                        league_id_nullable=league_id,
                    ).player_game_logs.get_dict()
                    for season_type in ("Playoffs", "Regular Season")
                ]
            except Exception as e:
                log_exceptions(e)
                return _unavailable
            rows = [
                dict(zip(log["headers"], row)) for log in logs for row in log["data"]
            ]
            cached = ([_game_log_entry(r) for r in rows], len(logs[0]["data"]))
            cache.set(raw_cache_key, cached, CACHE_TTL["season_leaders"])
        games_all, playoff_count = cached

        games = games_all[:n]
        return {
            "playerId": player_id,
            "playerName": player_name,
            "games": games,
            "playoffGames": min(playoff_count, len(games)),
        }

    result = await asyncio.to_thread(_sync)
    if result is _not_found:
        raise HTTPException(status_code=404, detail="Player not found")
    if result is _unavailable:
        raise HTTPException(
            status_code=503, detail="Player game data temporarily unavailable"
        )
    cache.set(cache_key, result, CACHE_TTL["season_leaders"])
    return result


def _career_regular_season(player_id: int, league_id: str) -> dict:
    cache_key = f"raw_career_{league_id}_{player_id}"
    with cache.lock(cache_key):
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        career = call_stats(
            playercareerstats.PlayerCareerStats,
            player_id=player_id,
            league_id_nullable=league_id,
        )
        data = career.season_totals_regular_season.get_dict()
        cache.set(cache_key, data, CACHE_TTL["season_leaders"])
        return data


@router.get("/api/players/{player_id}/season-avg")
@route_error_handler("Failed to fetch season averages")
async def get_player_season_avg(
    player_id: int = Path(..., gt=0),
    league: str = Query(default="nba"),
):
    league_id = "10" if league == "wnba" else "00"
    season_fn = get_wnba_current_season if league_id == "10" else get_current_season
    cache_key = f"season_avg_{league_id}_{player_id}_{season_fn()}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    _no_data = object()

    def _sync():
        season_data = _career_regular_season(player_id, league_id)
        headers = season_data["headers"]
        rows = season_data["data"]

        if not rows:
            return _no_data

        h = {k: i for i, k in enumerate(headers)}
        target_season = rows[-1][h["SEASON_ID"]]
        season_rows = [r for r in rows if r[h["SEASON_ID"]] == target_season]
        tot = [r for r in season_rows if r[h["TEAM_ABBREVIATION"]] == "TOT"]
        row = tot[0] if tot else season_rows[-1]
        gp = row[h["GP"]] or 1
        avg, pct = _avg_pct(row, h, gp)

        return {
            "season": row[h["SEASON_ID"]],
            "gp": gp,
            "minutes": avg("MIN"),
            "points": avg("PTS"),
            "rebounds": avg("REB"),
            "assists": avg("AST"),
            "steals": avg("STL"),
            "blocks": avg("BLK"),
            "turnovers": avg("TOV"),
            "fouls": avg("PF"),
            "fgm": avg("FGM"),
            "fga": avg("FGA"),
            "fgPct": pct("FG_PCT"),
            "fg3m": avg("FG3M"),
            "fg3a": avg("FG3A"),
            "fg3Pct": pct("FG3_PCT"),
            "ftm": avg("FTM"),
            "fta": avg("FTA"),
            "ftPct": pct("FT_PCT"),
        }

    result = await asyncio.to_thread(_sync)
    if result is _no_data:
        raise HTTPException(status_code=404, detail="No season data found")
    cache.set(cache_key, result, CACHE_TTL["season_leaders"])
    return result


def _calc_age(birthdate_str: str | None) -> int | None:
    if not birthdate_str:
        return None
    try:
        bd = date.fromisoformat(birthdate_str[:10])
        today = _today_et()
        return today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))
    except ValueError:
        return None


_CAREER_HIGH_STATS = {
    "PTS": "PTS",
    "REB": "REB",
    "AST": "AST",
    "STL": "STL",
    "BLK": "BLK",
    "FG3M": "3PM",
}


@router.get("/api/players/{player_id}/profile")
@route_error_handler("Failed to fetch player profile")
async def get_player_profile(
    player_id: int = Path(..., gt=0),
    league: str = Query(default="nba"),
):
    league_id = "10" if league == "wnba" else "00"
    cache_key = f"player_profile_{league_id}_{player_id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    _not_found = object()

    def _fetch_bio():
        info = call_stats(
            commonplayerinfo.CommonPlayerInfo,
            player_id=player_id,
            league_id_nullable=league_id,
        )
        data = info.common_player_info.get_dict()
        if not data["data"]:
            return None
        h = {k: i for i, k in enumerate(data["headers"])}
        row = data["data"][0]

        def g(key):
            return row[h[key]] if key in h else None

        return {
            "name": fix_encoding(g("DISPLAY_FIRST_LAST") or ""),
            "team": g("TEAM_ABBREVIATION") or "",
            "teamName": f"{g('TEAM_CITY') or ''} {g('TEAM_NAME') or ''}".strip(),
            "jersey": g("JERSEY") or "",
            "position": g("POSITION") or "",
            "height": g("HEIGHT") or "",
            "weight": g("WEIGHT") or "",
            "age": _calc_age(g("BIRTHDATE")),
            "country": g("COUNTRY") or "",
            "draftYear": g("DRAFT_YEAR") or "",
            "draftNumber": g("DRAFT_NUMBER") or "",
            "school": g("SCHOOL") or "",
            "experience": g("SEASON_EXP"),
        }

    def _fetch_career():
        season_dict = _career_regular_season(player_id, league_id)
        sh = {k: i for i, k in enumerate(season_dict["headers"])}
        career_rows = []
        for row in season_dict["data"]:
            if row[sh["TEAM_ABBREVIATION"]] == "TOT":
                continue
            gp = row[sh["GP"]] or 1
            avg, pct = _avg_pct(row, sh, gp)

            career_rows.append(
                {
                    "season": row[sh["SEASON_ID"]],
                    "team": row[sh["TEAM_ABBREVIATION"]] or "",
                    "gp": gp,
                    "minutes": avg("MIN"),
                    "points": avg("PTS"),
                    "rebounds": avg("REB"),
                    "assists": avg("AST"),
                    "steals": avg("STL"),
                    "blocks": avg("BLK"),
                    "fgPct": pct("FG_PCT"),
                    "fg3Pct": pct("FG3_PCT"),
                    "ftPct": pct("FT_PCT"),
                }
            )
        return career_rows

    def _fetch_highs():
        if league_id != "00":
            return []
        prof = call_stats(
            playerprofilev2.PlayerProfileV2,
            player_id=player_id,
            league_id_nullable=league_id,
        )
        data = prof.career_highs.get_dict()
        h = {k: i for i, k in enumerate(data["headers"])}
        best = {}
        for row in data["data"]:
            stat = row[h["STAT"]]
            if stat not in _CAREER_HIGH_STATS:
                continue
            day = (row[h["DATE_EST"]] or "")[:10]
            if stat in best and best[stat]["date"] >= day:
                continue
            best[stat] = {
                "stat": _CAREER_HIGH_STATS[stat],
                "value": row[h["STAT_VALUE"]],
                "opponent": row[h["VS_TEAM_ABBREVIATION"]] or "",
                "date": day,
            }
        return [best[s] for s in _CAREER_HIGH_STATS if s in best]

    def _sync():
        complete = True
        try:
            bio = _fetch_bio()
        except Exception as ex:
            log_exceptions(ex, f"profile_bio player_id={player_id}")
            bio = None
            complete = False
        try:
            career = _fetch_career()
        except Exception as ex:
            log_exceptions(ex, f"profile_career player_id={player_id}")
            career = []
            complete = False
        try:
            highs = _fetch_highs()
        except Exception as ex:
            log_exceptions(ex, f"profile_highs player_id={player_id}")
            highs = []
            complete = False

        if bio is None and not career:
            return _not_found

        return {
            "playerId": player_id,
            "bio": bio or {},
            "career": career,
            "careerHighs": highs,
        }, complete

    result = await asyncio.to_thread(_sync)
    if result is _not_found:
        raise HTTPException(status_code=404, detail="Player not found")
    result, complete = result
    if complete:
        cache.set(cache_key, result, CACHE_TTL["season_leaders"])
    return result
