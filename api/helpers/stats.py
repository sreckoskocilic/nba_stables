import re
import threading
import time
import unicodedata
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

import requests
from curl_cffi import requests as curl_requests
from nba_api.library.http import NBAHTTP
from nba_api.stats.endpoints import (
    boxscoretraditionalv3,
    commonallplayers,
    scoreboardv3,
)
from nba_api.stats.library.http import NBAStatsHTTP

from constants import (
    GH_GAME_ID,
    GH_GAME_STATUS,
    GL_AST,
    GL_GAME_ID,
    GL_PERSON_ID,
    GL_PLAYER_NAME,
    GL_PTS,
    GL_REB,
    GL_TEAM_ID,
    STATUS_SCHEDULED,
)
from helpers.common import (
    CACHE_TTL,
    SEASON_CUTOFF_DAY,
    SEASON_CUTOFF_MONTH,
    STATS_PROXY,
    STATS_TIMEOUT,
    cache,
)
from helpers.logger import log_exceptions


# nba_api #633: a reused keep-alive session can hang later stats.nba.com calls
def _reset_nba_stats_http_session() -> None:
    try:
        sess = NBAHTTP._session
        if sess is not None:  # pragma: no cover
            sess.close()
    except Exception:  # pragma: no cover
        pass
    NBAHTTP._session = None

    try:
        stats_sess = NBAStatsHTTP._session
        if stats_sess is not None:
            stats_sess.close()
    except Exception:  # pragma: no cover
        pass
    if "_session" in NBAStatsHTTP.__dict__:
        NBAStatsHTTP._session = None


_TZ_ET = ZoneInfo("US/Eastern")
_TZ_CET = ZoneInfo("Europe/Berlin")
_ET_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})\s*(am|pm)", re.IGNORECASE)


def _today_et() -> date:
    return datetime.now(_TZ_ET).date()


def scoreboard_date() -> date:
    now_cet = datetime.now(_TZ_CET)
    if now_cet.hour < 13:
        return now_cet.date() - timedelta(days=1)
    return now_cet.date()


@lru_cache(maxsize=32)
def _display_date_cached(days_offset: int, today: date) -> str:
    return (today - timedelta(days=days_offset)).strftime("%B %d, %Y")


def get_display_date(days_offset: int = 0) -> str:
    return _display_date_cached(days_offset, _today_et())


def get_current_season() -> str:
    today = _today_et()
    year = (
        today.year
        if (
            today.month > SEASON_CUTOFF_MONTH
            or (today.month == SEASON_CUTOFF_MONTH and today.day >= SEASON_CUTOFF_DAY)
        )
        else today.year - 1
    )
    return f"{year}-{str(year + 1)[-2:]}"


def get_wnba_current_season() -> str:
    today = _today_et()
    year = today.year if today.month >= 5 else today.year - 1
    return f"{year}-{str(year + 1)[-2:]}"


def convert_et_to_cet(time_str: str) -> str:
    try:
        m = _ET_TIME_RE.match(time_str.strip())
        if not m:
            return time_str
        hour, minute, ampm = int(m.group(1)), int(m.group(2)), m.group(3).lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        now_et = datetime.now(_TZ_ET)
        et_dt = now_et.replace(hour=hour, minute=minute, second=0, microsecond=0)
        cet_dt = et_dt.astimezone(_TZ_CET)
        return cet_dt.strftime("%H:%M CET")
    except Exception as ex:  # pragma: no cover
        log_exceptions(ex)
        return time_str


def reformat_player_minutes(total_seconds: int) -> str:
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    return f"{minutes}:{seconds:02d}"


_ISO_MIN_RE = re.compile(r"PT(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?")


def parse_iso_minutes(iso_str: str) -> str:
    try:
        m = _ISO_MIN_RE.fullmatch(iso_str)
        return reformat_player_minutes(
            int(m.group(1) or 0) * 60 + int(float(m.group(2) or 0))
        )
    except Exception as ex:  # pragma: no cover
        log_exceptions(ex)
        return "0:00"


def live_clock_seconds(iso_str: str | None) -> float:
    m = _ISO_MIN_RE.fullmatch(iso_str or "")
    return int(m.group(1) or 0) * 60 + float(m.group(2) or 0) if m else 0.0


def live_status_text(game: dict) -> str:
    text = game["gameStatusText"].strip()
    clock = game.get("gameClock") or ""
    if game.get("gameStatus") != 2 or not clock:
        return text
    remaining = parse_iso_minutes(clock)
    if remaining == "0:00":
        return text
    period = game.get("period") or 0
    label = f"Q{period}" if period <= 4 else f"OT{period - 4}"
    return f"{label} {remaining}"


def parse_minutes(mm_ss: str) -> tuple[int, int]:
    try:
        parts = mm_ss.split(":")
        return int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        return (0, 0)


@lru_cache(maxsize=1024)
def fix_encoding(s: str) -> str:
    try:
        return s.encode("iso-8859-1").decode("utf-8")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return s


def count_double_digits(pts: int, reb: int, ast: int, stl: int, blk: int) -> int:
    return sum(1 for v in (pts, reb, ast, stl, blk) if v >= 10)


_RETRY_ATTEMPTS = 3
_RETRY_DELAY = 0.2


def with_retry(fn):
    last_err: Exception | None = None
    for i in range(_RETRY_ATTEMPTS):
        try:
            return fn()
        except curl_requests.exceptions.HTTPError:
            raise
        except (
            ConnectionError,
            TimeoutError,
            OSError,
            requests.RequestException,
        ) as ex:  # pragma: no cover - retry logic for network issues
            last_err = ex
            _reset_nba_stats_http_session()
            if i == _RETRY_ATTEMPTS - 1:
                break
            time.sleep(_RETRY_DELAY * (2**i))
    if last_err:
        raise last_err


def call_stats(endpoint_cls, **params):
    try:
        return with_retry(
            lambda: endpoint_cls(proxy=STATS_PROXY, timeout=STATS_TIMEOUT, **params)
        )
    finally:
        _reset_nba_stats_http_session()


def fetch_regular_and_playoffs(endpoint_cls, **params):
    regular = call_stats(endpoint_cls, season_type_all_star="Regular Season", **params)
    playoffs = call_stats(endpoint_cls, season_type_all_star="Playoffs", **params)
    return regular, playoffs


_players_cache: dict[str, list] = {}
_players_dict_cache: dict[str, dict] = {}
_players_cache_lower: dict[str, list] = {}
_players_cache_expires: dict[str, float] = {}
_players_locks = {"00": threading.Lock(), "10": threading.Lock()}


def fold_name(s: str) -> str:
    decomposed = unicodedata.normalize("NFKD", s)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _fetch_players(league_id: str = "00") -> list:
    try:
        is_current = 0 if league_id == "10" else 1
        season = (
            get_wnba_current_season() if league_id == "10" else get_current_season()
        )
        cap = call_stats(
            commonallplayers.CommonAllPlayers,
            is_only_current_season=is_current,
            league_id=league_id,
            season=season,
        )
        data = cap.common_all_players.get_dict()
        players = []

        current_year = season[:4] if league_id == "10" else None

        for row in data["data"]:
            p = dict(zip(data["headers"], row))
            if (
                is_current == 0
                and p["ROSTERSTATUS"] != 1
                and p["TO_YEAR"] != current_year
            ):
                continue
            person_id = p["PERSON_ID"]
            name_raw = p["DISPLAY_LAST_COMMA_FIRST"]

            if "," in name_raw:
                last, first = [part.strip() for part in name_raw.split(",", 1)]
                name = f"{first} {last}"
            else:
                name = name_raw

            players.append([person_id, fix_encoding(name)])

        return players
    finally:
        _reset_nba_stats_http_session()


def load_players_file(league_id: str = "00") -> list:  # pragma: no cover
    with _players_locks[league_id]:
        if league_id in _players_cache and time.time() < _players_cache_expires.get(
            league_id, 0
        ):
            return _players_cache[league_id]

        try:
            _players_cache[league_id] = _fetch_players(league_id)
            _players_dict_cache[league_id] = {
                p[0]: p for p in _players_cache[league_id]
            }
            _players_cache_lower[league_id] = [
                (p, fold_name(p[1])) for p in _players_cache[league_id]
            ]
            _players_cache_expires[league_id] = time.time() + CACHE_TTL["players"]
        except Exception as ex:
            log_exceptions(ex)
            if _players_cache.get(league_id):
                _players_cache_expires[league_id] = time.time() + 300
                return _players_cache[league_id]
            _players_cache[league_id] = []
            _players_dict_cache[league_id] = {}
            _players_cache_lower[league_id] = []
            _players_cache_expires[league_id] = time.time() + 300

        return _players_cache[league_id]


def load_players_dict(league_id: str = "00") -> dict:
    load_players_file(league_id)
    return _players_dict_cache.get(league_id, {})


def load_players_with_lower(league_id: str = "00") -> list:
    load_players_file(league_id)
    return _players_cache_lower.get(league_id, [])


_LIVE_HOSTS = {"00": "https://cdn.nba.com", "10": "https://cdn.wnba.com"}


def _fetch_live_json(
    league_id: str, path: str, kind: str = "liveData"
) -> Any:  # pragma: no cover
    r = curl_requests.get(
        f"{_LIVE_HOSTS[league_id]}/static/json/{kind}/{path}",
        impersonate="chrome",
        headers={"Referer": "https://www.nba.com/"},
        timeout=STATS_TIMEOUT,
        proxies=({"https": STATS_PROXY, "http": STATS_PROXY} if STATS_PROXY else None),
    )
    r.raise_for_status()
    return r.json()


def get_cached_scoreboard(league_id: str = "00") -> Any:
    sb_key = f"raw_scoreboard_{league_id}_{scoreboard_date().isoformat()}"
    with cache.lock(sb_key):
        cached = cache.get(sb_key)
        if cached is not None:
            return cached
        data = with_retry(
            lambda: _fetch_live_json(
                league_id, f"scoreboard/todaysScoreboard_{league_id}.json"
            )
        )["scoreboard"]["games"]
        cache.set(sb_key, data, CACHE_TTL["scoreboard"])
        return data


def unfinished_game_ids(league_id: str = "00") -> frozenset:
    try:
        return frozenset(
            g["gameId"]
            for g in get_cached_scoreboard(league_id)
            if g["gameStatus"] != 3
        )
    except Exception as ex:
        log_exceptions(ex, "unfinished_game_ids")
        return frozenset()


def get_cached_live_boxscore(
    game_id: str,
    league_id: str = "00",
) -> dict:
    cache_key = f"raw_live_boxscore_{game_id}"
    with cache.lock(cache_key):
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        data = with_retry(
            lambda: _fetch_live_json(league_id, f"boxscore/boxscore_{game_id}.json")
        )
        status = data.get("game", {}).get("gameStatusText", "")
        ttl = (
            CACHE_TTL["historical"]
            if status.startswith("Final")
            else CACHE_TTL["boxscores"]
        )
        cache.set(cache_key, data, ttl)
        return data


def get_cached_scoreboard_v3(days_offset: int = 1, league_id: str = "00") -> dict:
    target_date = _today_et() - timedelta(days=days_offset)
    return get_scoreboard_v3_by_date(
        target_date, historical=days_offset >= 1, league_id=league_id
    )


def get_scoreboard_v3_by_date(
    game_date: date, historical: bool = False, league_id: str = "00"
) -> dict:
    date_str = game_date.strftime("%Y-%m-%d")
    # historical is in the key: both callers can hit the same date with different TTLs
    cache_key = f"raw_scoreboard_v3_{league_id}_{date_str}_{int(historical)}"
    with cache.lock(cache_key):
        cached = cache.get(cache_key)
        if cached is not None:  # pragma: no cover
            return cached
        endpoint = call_stats(
            scoreboardv3.ScoreboardV3, game_date=date_str, league_id=league_id
        )
        sb = {
            name: getattr(endpoint, name).get_dict()["data"]
            for name in ("game_header", "line_score", "game_leaders")
        }
        ttl = CACHE_TTL["historical"] if historical else CACHE_TTL["scoreboard"]
        cache.set(cache_key, sb, ttl)
        return sb


_CL_PLAYER_NAME = 0
_CL_PTS = 1
_CL_REB = 2
_CL_AST = 3
_CL_TEAM_ID = 4
_CL_PERSON_ID = 5


def find_category_leaders(
    items: list[dict], categories: list[tuple[str, str]]
) -> tuple[dict[str, int], dict[str, list[dict]]]:
    max_vals = {key: 0 for key, _ in categories}
    max_entries = {key: [] for key, _ in categories}
    for item in items:
        for key, _ in categories:
            val = item.get(key) or 0
            if val > max_vals[key]:
                max_vals[key] = val
                max_entries[key] = [item]
            elif val == max_vals[key] and val != 0:
                max_entries[key].append(item)
    return max_vals, max_entries


def _scoreboard_v3_or_none(days_offset: int, league_id: str) -> dict | None:
    try:
        return get_cached_scoreboard_v3(days_offset, league_id=league_id)
    except Exception as ex:
        if days_offset != 0:
            raise
        log_exceptions(ex, "scoreboard_v3_today")
        return None


def tip_off_passed(game: dict) -> bool:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return game["gameStatus"] == STATUS_SCHEDULED and game["gameTimeUTC"] <= now


def _box_started(game: dict, league_id: str) -> bool:
    try:
        box = get_cached_live_boxscore(game["gameId"], league_id=league_id)
        return box["game"]["gameStatus"] > STATUS_SCHEDULED
    except Exception as ex:
        log_exceptions(ex, f"live_box_started game_id={game['gameId']}")
        return False


def _live_started_games_today(league_id: str) -> list:
    day = _today_et().strftime("%Y%m%d")
    return [
        g
        for g in get_cached_scoreboard(league_id)
        if g.get("gameCode", "").startswith(day)
        and (
            g["gameStatus"] > STATUS_SCHEDULED
            or (tip_off_passed(g) and _box_started(g, league_id))
        )
    ]


def _live_started_today(days_offset: int, league_id: str, sb: dict | None) -> list:
    if days_offset != 0:
        return []
    try:
        return _live_started_games_today(league_id)
    except Exception as ex:
        if sb is None:
            raise
        log_exceptions(ex, "live_scoreboard_today")
        return []


def _live_leaders(g: dict) -> list:
    return [
        [
            fix_encoding(ld["name"] or ""),
            ld["points"],
            ld["rebounds"],
            ld["assists"],
            g[f"{side}Team"]["teamId"],
            ld.get("personId"),
        ]
        for side in ("home", "away")
        for ld in [g["gameLeaders"][f"{side}Leaders"]]
    ]


def get_games_list(days_offset: int = 1, league_id: str = "00") -> list:
    sb = _scoreboard_v3_or_none(days_offset, league_id)
    ids = set()
    if sb is not None:
        ids = {
            g[GH_GAME_ID]
            for g in sb["game_header"]
            if g[GH_GAME_STATUS] > STATUS_SCHEDULED
        }
    ids.update(g["gameId"] for g in _live_started_today(days_offset, league_id, sb))
    return list(ids)


def get_games_leaders_list(days_offset: int = 1, league_id: str = "00") -> dict:
    sb = _scoreboard_v3_or_none(days_offset, league_id)
    g_dict: dict = {}
    if sb is not None:
        g_dict = {
            g[GH_GAME_ID]: []
            for g in sb["game_header"]
            if g[GH_GAME_STATUS] > STATUS_SCHEDULED
        }
        for ld in sb["game_leaders"]:
            game_id = ld[GL_GAME_ID]
            if game_id in g_dict:
                g_dict[game_id].append(
                    [
                        fix_encoding(ld[GL_PLAYER_NAME]),
                        ld[GL_PTS],
                        ld[GL_REB],
                        ld[GL_AST],
                        ld[GL_TEAM_ID],
                        ld[GL_PERSON_ID],
                    ]
                )
    for g in _live_started_today(days_offset, league_id, sb):
        g_dict.setdefault(g["gameId"], _live_leaders(g))
    return g_dict


def get_cached_boxscore_v3(game_id: str) -> dict:
    cache_key = f"raw_boxscore_{game_id}"
    with cache.lock(cache_key):
        cached = cache.get(cache_key)
        if cached is not None:  # pragma: no cover
            return cached
        bs_stats = call_stats(
            boxscoretraditionalv3.BoxScoreTraditionalV3, game_id=game_id
        ).player_stats.get_dict()
        cache.set(cache_key, bs_stats, CACHE_TTL["historical"])
        return bs_stats


def fetch_single_boxscore(
    game_id: str,
    leaders_data: list,
    league_id: str = "00",
) -> dict | None:
    game_box = None
    try:
        data = get_cached_live_boxscore(game_id, league_id=league_id)
        game = data.get("game", {})
        game_box = {"gameId": game_id, "teams": []}
        leaders_by_team = {
            ld[_CL_TEAM_ID]: ld for ld in leaders_data if len(ld) > _CL_PERSON_ID
        }

        for team_key in ["homeTeam", "awayTeam"]:
            team = game[team_key]
            team_id = team["teamId"]
            s = team["statistics"]

            leader = {
                "playerId": None,
                "name": "",
                "points": 0,
                "rebounds": 0,
                "assists": 0,
            }
            ld = leaders_by_team.get(team_id)
            top = max(
                (p for p in team.get("players", []) if p.get("status") == "ACTIVE"),
                key=lambda p: p["statistics"]["points"],
                default=None,
            )
            if top and top["statistics"]["points"] > 0:
                ts = top["statistics"]
                leader = {
                    "playerId": top.get("personId"),
                    "name": fix_encoding(top["name"]),
                    "points": ts["points"],
                    "rebounds": ts["reboundsTotal"],
                    "assists": ts["assists"],
                }
            elif ld:
                leader = {
                    "playerId": ld[_CL_PERSON_ID],
                    "name": ld[_CL_PLAYER_NAME],
                    "points": ld[_CL_PTS],
                    "rebounds": ld[_CL_REB],
                    "assists": ld[_CL_AST],
                }

            game_box["teams"].append(
                {
                    "name": f"{team['teamCity']} {team['teamName']}",
                    "score": team["score"],
                    "stats": {
                        "fg": f"{s['fieldGoalsMade']}/{s['fieldGoalsAttempted']}",
                        "fgPct": s["fieldGoalsPercentage"],
                        "threePt": f"{s['threePointersMade']}/{s['threePointersAttempted']}",
                        "threePtPct": s["threePointersPercentage"],
                        "ft": f"{s['freeThrowsMade']}/{s['freeThrowsAttempted']}",
                        "ftPct": s["freeThrowsPercentage"],
                        "rebounds": s["reboundsTotal"],
                        "assists": s["assists"],
                        "steals": s["steals"],
                        "blocks": s["blocks"],
                        "turnovers": s["turnovers"],
                    },
                    "leader": leader,
                }
            )

        return game_box
    except Exception as ex:
        log_exceptions(ex)
        return None


def _home_away(matchup: str) -> str:
    if " @ " in matchup:
        away, home = matchup.split(" @ ")
    elif " vs. " in matchup:
        home, away = matchup.split(" vs. ")
    else:
        return matchup
    return f"{home}-{away}"


def _parse_game_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    try:
        return datetime.strptime(s, "%b %d, %Y").date()
    except ValueError:
        return None


def game_label(game_date: str | None, matchup: str) -> str:
    teams = _home_away(matchup)
    d = _parse_game_date(game_date)
    return f"{d:%Y/%m/%d} {teams}" if d else teams
