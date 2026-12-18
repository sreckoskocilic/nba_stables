import logging
import os
import socket
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

logging.getLogger("helpers.logger").setLevel(logging.CRITICAL)


_LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost", "testserver")


@pytest.fixture(autouse=True)
def _no_network():
    attempts = []
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def connect(sock, address, *args, **kwargs):
        if isinstance(address, tuple) and address[0] not in _LOCAL_HOSTS:
            attempts.append(address[0])
            raise OSError(f"network blocked in tests: {address[0]}")
        return real_connect(sock, address, *args, **kwargs)

    def getaddrinfo(host, *args, **kwargs):
        if host not in _LOCAL_HOSTS:
            attempts.append(host)
            raise OSError(f"network blocked in tests: {host}")
        return real_getaddrinfo(host, *args, **kwargs)

    def curl_get(url, *args, **kwargs):
        attempts.append(url)
        raise OSError(f"network blocked in tests: {url}")

    with (
        patch.object(socket.socket, "connect", connect),
        patch.object(socket, "getaddrinfo", getaddrinfo),
        patch("curl_cffi.requests.get", curl_get),
    ):
        yield
    if attempts:
        pytest.fail(f"test tried to reach the network: {sorted(set(attempts))}")


@pytest.fixture(autouse=True)
def _patch_lgf_playoffs():
    m = MagicMock()
    m.return_value.get_dict.return_value = {
        "resultSets": [
            {
                "headers": [
                    "GAME_ID",
                    "GAME_DATE",
                    "MATCHUP",
                    "TEAM_ID",
                    "WL",
                    "PTS",
                ],
                "rowSet": [],
            }
        ]
    }
    with patch("routes.scores.LeagueGameFinder", m):
        yield


@pytest.fixture(autouse=True)
def _no_career_highs_lookup():
    m = MagicMock()
    m.return_value.career_highs.get_dict.return_value = {"headers": [], "data": []}
    with patch("routes.players.playerprofilev2.PlayerProfileV2", m):
        yield


@pytest.fixture(autouse=True)
def _no_live_unfinished_lookup():
    with (
        patch("routes.scores.unfinished_game_ids", return_value=frozenset()),
        patch("routes.players.get_cached_scoreboard", return_value=[]),
    ):
        yield


@pytest.fixture(autouse=True)
def _no_scoreboard_box_refresh():
    with patch(
        "routes.scores._refresh_live_games",
        side_effect=lambda games, league_id: games,
    ):
        yield


@pytest.fixture(autouse=True)
def _clear_cache():
    from helpers.common import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _clear_players_cache():
    import helpers.stats as hs

    def _reset():
        hs._players_cache.clear()
        hs._players_dict_cache.clear()
        hs._players_cache_lower.clear()
        hs._players_cache_expires.clear()

    _reset()
    yield
    _reset()


GAME_ID = "0022301234"
PLAYER_ID = 2544
TEAM_ID_LAL = 1610612747
TEAM_ID_BOS = 1610612738

FAKE_PLAYERS = [
    [PLAYER_ID, "LeBron James"],
    [1629029, "Jayson Tatum"],
]


# column lists recorded from real stats.nba.com responses
NBA_STANDINGS_HEADERS = [
    "LeagueID",
    "SeasonID",
    "TeamID",
    "TeamCity",
    "TeamName",
    "Conference",
    "ConferenceRecord",
    "PlayoffRank",
    "ClinchIndicator",
    "Division",
    "DivisionRecord",
    "DivisionRank",
    "WINS",
    "LOSSES",
    "WinPCT",
    "LeagueRank",
    "Record",
    "HOME",
    "ROAD",
    "L10",
    "Last10Home",
    "Last10Road",
    "OT",
    "ThreePTSOrLess",
    "TenPTSOrMore",
    "LongHomeStreak",
    "strLongHomeStreak",
    "LongRoadStreak",
    "strLongRoadStreak",
    "LongWinStreak",
    "LongLossStreak",
    "CurrentHomeStreak",
    "strCurrentHomeStreak",
    "CurrentRoadStreak",
    "strCurrentRoadStreak",
    "CurrentStreak",
    "strCurrentStreak",
    "ConferenceGamesBack",
    "DivisionGamesBack",
    "ClinchedConferenceTitle",
    "ClinchedDivisionTitle",
    "ClinchedPlayoffBirth",
    "EliminatedConference",
    "EliminatedDivision",
    "AheadAtHalf",
    "BehindAtHalf",
    "TiedAtHalf",
    "AheadAtThird",
    "BehindAtThird",
    "TiedAtThird",
    "Score100PTS",
    "OppScore100PTS",
    "OppOver500",
    "LeadInFGPCT",
    "LeadInReb",
    "FewerTurnovers",
    "PointsPG",
    "OppPointsPG",
    "DiffPointsPG",
    "vsEast",
    "vsAtlantic",
    "vsCentral",
    "vsSoutheast",
    "vsWest",
    "vsNorthwest",
    "vsPacific",
    "vsSouthwest",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
    "PreAS",
    "PostAS",
]
WNBA_STANDINGS_HEADERS = [
    "LeagueID",
    "SeasonID",
    "TeamID",
    "TeamCity",
    "TeamName",
    "TeamSlug",
    "Conference",
    "ConferenceRecord",
    "PlayoffRank",
    "ClinchIndicator",
    "Division",
    "DivisionRecord",
    "DivisionRank",
    "WINS",
    "LOSSES",
    "WinPCT",
    "LeagueRank",
    "Record",
    "HOME",
    "ROAD",
    "L10",
    "Last10Home",
    "Last10Road",
    "OT",
    "ThreePTSOrLess",
    "TenPTSOrMore",
    "LongHomeStreak",
    "strLongHomeStreak",
    "LongRoadStreak",
    "strLongRoadStreak",
    "LongWinStreak",
    "LongLossStreak",
    "CurrentHomeStreak",
    "strCurrentHomeStreak",
    "CurrentRoadStreak",
    "strCurrentRoadStreak",
    "CurrentStreak",
    "strCurrentStreak",
    "ConferenceGamesBack",
    "DivisionGamesBack",
    "ClinchedConferenceTitle",
    "ClinchedDivisionTitle",
    "ClinchedPlayoffBirth",
    "ClinchedPlayIn",
    "EliminatedConference",
    "EliminatedDivision",
    "AheadAtHalf",
    "BehindAtHalf",
    "TiedAtHalf",
    "AheadAtThird",
    "BehindAtThird",
    "TiedAtThird",
    "Score100PTS",
    "OppScore100PTS",
    "OppOver500",
    "LeadInFGPCT",
    "LeadInReb",
    "FewerTurnovers",
    "PointsPG",
    "OppPointsPG",
    "DiffPointsPG",
    "vsEast",
    "vsAtlantic",
    "vsCentral",
    "vsSoutheast",
    "vsWest",
    "vsNorthwest",
    "vsPacific",
    "vsSouthwest",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
    "Score_80_Plus",
    "Opp_Score_80_Plus",
    "Score_Below_80",
    "Opp_Score_Below_80",
    "TotalPoints",
    "OppTotalPoints",
    "DiffTotalPoints",
    "LeagueGamesBack",
    "PlayoffSeeding",
    "ClinchedPostSeason",
    "NEUTRAL",
]
CAP_HEADERS = [
    "PERSON_ID",
    "DISPLAY_LAST_COMMA_FIRST",
    "DISPLAY_FIRST_LAST",
    "ROSTERSTATUS",
    "FROM_YEAR",
    "TO_YEAR",
    "PLAYERCODE",
    "PLAYER_SLUG",
    "TEAM_ID",
    "TEAM_CITY",
    "TEAM_NAME",
    "TEAM_ABBREVIATION",
    "TEAM_SLUG",
    "TEAM_CODE",
    "GAMES_PLAYED_FLAG",
    "OTHERLEAGUE_EXPERIENCE_CH",
]


def standings_payload(rows, headers=NBA_STANDINGS_HEADERS):
    return {"resultSets": [{"headers": headers, "rowSet": rows}]}


def make_cap_row(person_id, name, roster_status=1, to_year="2026"):
    row = [None] * 16
    row[0] = person_id
    row[1] = name
    row[3] = roster_status
    row[5] = to_year
    return row


@pytest.fixture(autouse=True, scope="session")
def _block_player_fetch():
    import helpers.stats as hs

    mock_cap = MagicMock()
    mock_cap.common_all_players.get_dict.return_value = {
        "headers": CAP_HEADERS,
        "data": [make_cap_row(pid, name) for pid, name in FAKE_PLAYERS],
    }
    with patch.object(hs.commonallplayers, "CommonAllPlayers", lambda **_: mock_cap):
        yield


GAME_LOGS_HEADERS = [
    "GAME_ID",
    "GAME_DATE",
    "MATCHUP",
    "MIN_SEC",
    "PTS",
    "FGM",
    "FGA",
    "FG3M",
    "FG3A",
    "FTM",
    "FTA",
    "REB",
    "AST",
    "BLK",
    "STL",
    "PF",
]


def make_game_log_row(**kw):
    row = {
        "GAME_ID": GAME_ID,
        "GAME_DATE": "2026-02-27T00:00:00",
        "MATCHUP": "LAL vs. BOS",
        "MIN_SEC": "34:12",
        "PTS": 28,
        "FGM": 11,
        "FGA": 20,
        "FG3M": 2,
        "FG3A": 5,
        "FTM": 4,
        "FTA": 4,
        "REB": 8,
        "AST": 6,
        "BLK": 0,
        "STL": 1,
        "PF": 2,
    }
    row.update(kw)
    return row


def make_game_logs(rows=()):
    m = MagicMock()
    m.player_game_logs.get_dict.return_value = {
        "headers": GAME_LOGS_HEADERS,
        "data": [[r[h] for h in GAME_LOGS_HEADERS] for r in rows],
    }
    return m


CAREER_HEADERS = [
    "PLAYER_ID",
    "SEASON_ID",
    "LEAGUE_ID",
    "TEAM_ID",
    "TEAM_ABBREVIATION",
    "PLAYER_AGE",
    "GP",
    "GS",
    "MIN",
    "FGM",
    "FGA",
    "FG_PCT",
    "FG3M",
    "FG3A",
    "FG3_PCT",
    "FTM",
    "FTA",
    "FT_PCT",
    "OREB",
    "DREB",
    "REB",
    "AST",
    "STL",
    "BLK",
    "TOV",
    "PF",
    "PTS",
]


def make_live_player_stats(**kw):
    stats = {
        "points": 28,
        "reboundsTotal": 8,
        "assists": 6,
        "steals": 1,
        "blocks": 0,
        "turnovers": 2,
        "fieldGoalsMade": 11,
        "fieldGoalsAttempted": 20,
        "threePointersMade": 2,
        "threePointersAttempted": 5,
        "freeThrowsMade": 4,
        "freeThrowsAttempted": 4,
        "reboundsOffensive": 1,
        "reboundsDefensive": 7,
        "foulsPersonal": 2,
        "minutes": "PT28M00.00S",
        "plusMinusPoints": 8,
    }
    stats.update(kw)
    return stats


def make_live_player(
    person_id=PLAYER_ID, name="LeBron James", status="ACTIVE", **stats_kw
):
    return {
        "personId": person_id,
        "name": name,
        "status": status,
        "statistics": make_live_player_stats(**stats_kw),
    }


def make_live_game(**kw):
    game = {
        "gameId": GAME_ID,
        "gameStatus": 3,
        "gameStatusText": "Final",
        "gameTimeUTC": "2999-01-01T00:00:00Z",
        "homeTeam": {
            "teamCity": "Los Angeles",
            "teamName": "Lakers",
            "teamTricode": "LAL",
            "teamId": TEAM_ID_LAL,
            "score": 110,
        },
        "awayTeam": {
            "teamCity": "Boston",
            "teamName": "Celtics",
            "teamTricode": "BOS",
            "teamId": TEAM_ID_BOS,
            "score": 105,
        },
        "gameLeaders": {
            "homeLeaders": {
                "personId": 2544,
                "name": "LeBron James",
                "points": 28,
                "rebounds": 8,
                "assists": 6,
            },
            "awayLeaders": {
                "personId": 1628369,
                "name": "Jayson Tatum",
                "points": 32,
                "rebounds": 9,
                "assists": 4,
            },
        },
    }
    game.update(kw)
    return game


def make_live_boxscore(game_id=GAME_ID, status="Final"):
    return {
        "game": {
            "gameStatus": 3 if status.startswith("Final") else 2,
            "gameStatusText": status,
            "arena": {"arenaName": "Crypto.com Arena", "arenaCity": "Los Angeles"},
            "attendance": 18997,
            "officials": [
                {"name": "Tony Brothers"},
                {"firstName": "Scott", "familyName": "Foster"},
            ],
            "homeTeam": {
                "teamCity": "Los Angeles",
                "teamName": "Lakers",
                "teamTricode": "LAL",
                "teamId": TEAM_ID_LAL,
                "score": 110,
                "periods": [
                    {"period": 1, "score": 28},
                    {"period": 2, "score": 25},
                    {"period": 3, "score": 30},
                    {"period": 4, "score": 27},
                ],
                "players": [make_live_player()],
            },
            "awayTeam": {
                "teamCity": "Boston",
                "teamName": "Celtics",
                "teamTricode": "BOS",
                "teamId": TEAM_ID_BOS,
                "score": 105,
                "periods": [
                    {"period": 1, "score": 22},
                    {"period": 2, "score": 30},
                    {"period": 3, "score": 28},
                    {"period": 4, "score": 25},
                ],
                "players": [
                    make_live_player(
                        person_id=1629029,
                        name="Jayson Tatum",
                        points=32,
                        reboundsTotal=9,
                    )
                ],
            },
        }
    }


def make_scoreboard_v3(games=None):
    if games is None:
        games = []

    header_data = []
    line_score_data = []
    leaders_data = []

    for g in games:
        gid = g["gameId"]
        home = g["homeTeam"]
        away = g["awayTeam"]
        status_text = g.get("gameStatusText", "Final")
        game_status = 3 if "Final" in status_text else (2 if "Q" in status_text else 1)
        game_code = f"20260307/{away['teamTricode']}{home['teamTricode']}"  # date portion is arbitrary; only tricodes are parsed
        game_et = g.get("gameEt", "2026-03-07T19:00:00Z")

        header_data.append(
            [
                gid,
                game_code,
                game_status,
                status_text,
                0,
                "",
                "2026-03-08T00:00:00Z",
                game_et,
                4,
                "",
                "",
                "",
                "",
                False,
                "",
                "",
                "",
                False,
            ]
        )

        line_score_data.append(
            [
                gid,
                home["teamId"],
                home["teamCity"],
                home["teamName"],
                home["teamTricode"],
                home["teamName"].lower(),
                0,
                0,
                home.get("score", 0),
                0,
                None,
                0,
            ]
        )
        line_score_data.append(
            [
                gid,
                away["teamId"],
                away["teamCity"],
                away["teamName"],
                away["teamTricode"],
                away["teamName"].lower(),
                0,
                0,
                away.get("score", 0),
                0,
                None,
                0,
            ]
        )

        for team_key in ("homeLeaders", "awayLeaders"):
            leader = g["gameLeaders"][team_key]
            tid = home["teamId"] if team_key == "homeLeaders" else away["teamId"]
            leaders_data.append(
                [
                    gid,
                    tid,
                    0,
                    leader.get("personId", 0),
                    leader.get("name", ""),
                    0,
                    0,
                    0,
                    0,
                    leader.get("points", 0),
                    leader.get("rebounds", 0),
                    leader.get("assists", 0),
                ]
            )

    return {
        "game_header": header_data,
        "line_score": line_score_data,
        "game_leaders": leaders_data,
    }


def make_standings_row(rank, city, name, conf, wins, losses, team_id=1610612738):
    row = [None] * 81
    row[2] = team_id
    row[3] = city
    row[4] = name
    row[5] = conf
    row[7] = rank
    row[12] = wins
    row[13] = losses
    row[14] = wins / (wins + losses) if (wins + losses) else 0.0
    row[17] = f"{wins // 2}-{losses // 2}"
    row[18] = f"{wins // 2}-{losses // 2}"
    row[19] = "8-2"
    row[36] = "W3"
    row[37] = 2.5
    row[56] = 112.4
    row[57] = 108.1
    row[58] = 4.3
    return row


def make_wnba_standings_row(rank, city, name, conf, wins, losses, team_id=1611661313):
    row = [None] * 92
    row[2] = team_id
    row[3] = city
    row[4] = name
    row[6] = conf
    row[8] = rank
    row[13] = wins
    row[14] = losses
    row[15] = wins / (wins + losses) if (wins + losses) else 0.0
    row[18] = f"{wins // 2}-{losses // 2}"
    row[19] = f"{wins // 2}-{losses // 2}"
    row[20] = "8-2"
    row[37] = "W3"
    row[38] = 2.5
    row[58] = 84.2
    row[59] = 80.0
    row[60] = 4.2
    return row


WNBA_GAME_ID = "1022600001"
WNBA_TEAM_ID_NYL = 1611661313
WNBA_TEAM_ID_LVA = 1611661319


def _make_v3_player_stats(**kw):
    stats = {
        "minutes": "28:00",
        "fieldGoalsMade": 11,
        "fieldGoalsAttempted": 20,
        "threePointersMade": 2,
        "threePointersAttempted": 5,
        "freeThrowsMade": 4,
        "freeThrowsAttempted": 4,
        "reboundsOffensive": 1,
        "reboundsDefensive": 7,
        "reboundsTotal": 8,
        "assists": 6,
        "steals": 1,
        "blocks": 0,
        "turnovers": 2,
        "foulsPersonal": 2,
        "points": 28,
        "position": "",
        "plusMinusPoints": 0.0,
    }
    stats.update(kw)
    return stats


V3_PLAYER_STATS_HEADERS = (
    "gameId",
    "teamId",
    "teamCity",
    "teamName",
    "teamTricode",
    "personId",
    "firstName",
    "familyName",
    *_make_v3_player_stats(),
    "homeTeamId",
    "awayTeamId",
)


def make_v3_player_row(game_id, team, person_id, first, last, **stats):
    team_id, city, name, tricode = team
    values = {
        "gameId": game_id,
        "teamId": team_id,
        "teamCity": city,
        "teamName": name,
        "teamTricode": tricode,
        "personId": person_id,
        "firstName": first,
        "familyName": last,
        **_make_v3_player_stats(**stats),
        "homeTeamId": WNBA_TEAM_ID_NYL,
        "awayTeamId": WNBA_TEAM_ID_LVA,
    }
    return [values[h] for h in V3_PLAYER_STATS_HEADERS]


WNBA_NYL = (WNBA_TEAM_ID_NYL, "New York", "Liberty", "NYL")
WNBA_LVA = (WNBA_TEAM_ID_LVA, "Las Vegas", "Aces", "LVA")


def make_v3_boxscore(game_id=WNBA_GAME_ID):
    return {
        "headers": V3_PLAYER_STATS_HEADERS,
        "data": [
            make_v3_player_row(
                game_id, WNBA_NYL, 100001, "Sabrina", "Ionescu", points=25, assists=8
            ),
            make_v3_player_row(
                game_id,
                WNBA_LVA,
                100002,
                "A'ja",
                "Wilson",
                points=30,
                reboundsTotal=12,
                reboundsOffensive=3,
                reboundsDefensive=9,
                assists=3,
            ),
        ],
    }


def make_wnba_live_boxscore(game_id=WNBA_GAME_ID, status="Final"):
    return {
        "game": {
            "gameStatusText": status,
            "homeTeam": {
                "teamCity": "New York",
                "teamName": "Liberty",
                "teamTricode": "NYL",
                "teamId": WNBA_TEAM_ID_NYL,
                "score": 85,
                "statistics": {
                    "fieldGoalsMade": 30,
                    "fieldGoalsAttempted": 65,
                    "fieldGoalsPercentage": 0.462,
                    "threePointersMade": 8,
                    "threePointersAttempted": 20,
                    "threePointersPercentage": 0.4,
                    "freeThrowsMade": 17,
                    "freeThrowsAttempted": 20,
                    "freeThrowsPercentage": 0.85,
                    "reboundsTotal": 35,
                    "reboundsOffensive": 8,
                    "assists": 20,
                    "steals": 7,
                    "blocks": 4,
                    "turnovers": 12,
                    "foulsPersonal": 18,
                    "pointsInThePaint": 38,
                    "pointsSecondChance": 10,
                    "pointsFastBreak": 8,
                    "pointsFromTurnovers": 14,
                    "benchPoints": 20,
                    "biggestLead": 12,
                    "biggestScoringRun": 9,
                    "leadChanges": 7,
                    "timesTied": 5,
                },
                "players": [
                    {
                        "personId": 100001,
                        "name": "Sabrina Ionescu",
                        "status": "ACTIVE",
                        "statistics": make_live_player_stats(
                            points=25,
                            assists=8,
                        ),
                    },
                ],
            },
            "awayTeam": {
                "teamCity": "Las Vegas",
                "teamName": "Aces",
                "teamTricode": "LVA",
                "teamId": WNBA_TEAM_ID_LVA,
                "score": 80,
                "statistics": {
                    "fieldGoalsMade": 28,
                    "fieldGoalsAttempted": 62,
                    "fieldGoalsPercentage": 0.452,
                    "threePointersMade": 6,
                    "threePointersAttempted": 18,
                    "threePointersPercentage": 0.333,
                    "freeThrowsMade": 18,
                    "freeThrowsAttempted": 22,
                    "freeThrowsPercentage": 0.818,
                    "reboundsTotal": 32,
                    "reboundsOffensive": 6,
                    "assists": 18,
                    "steals": 5,
                    "blocks": 3,
                    "turnovers": 14,
                    "foulsPersonal": 20,
                    "pointsInThePaint": 34,
                    "pointsSecondChance": 10,
                    "pointsFastBreak": 8,
                    "pointsFromTurnovers": 14,
                    "benchPoints": 20,
                    "biggestLead": 4,
                    "biggestScoringRun": 9,
                    "leadChanges": 7,
                    "timesTied": 5,
                },
                "players": [
                    {
                        "personId": 100002,
                        "name": "A'ja Wilson",
                        "status": "ACTIVE",
                        "statistics": make_live_player_stats(
                            points=30,
                            reboundsTotal=12,
                            reboundsOffensive=3,
                            reboundsDefensive=9,
                            assists=3,
                        ),
                    },
                ],
            },
        }
    }
