import json
import os
import tempfile
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi.testclient import TestClient

from conftest import (
    CAREER_HEADERS,
    FAKE_PLAYERS,
    GAME_ID,
    PLAYER_ID,
    TEAM_ID_BOS,
    TEAM_ID_LAL,
    WNBA_GAME_ID,
    WNBA_NYL,
    WNBA_STANDINGS_HEADERS,
    WNBA_TEAM_ID_LVA,
    WNBA_TEAM_ID_NYL,
    make_game_log_row,
    make_game_logs,
    make_live_boxscore,
    make_live_game,
    make_scoreboard_v3,
    make_standings_row,
    make_v3_boxscore,
    make_v3_player_row,
    make_wnba_live_boxscore,
    make_wnba_standings_row,
    standings_payload,
)
from main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def make_career_row(gp=60):
    h = {k: i for i, k in enumerate(CAREER_HEADERS)}
    row = [None] * len(CAREER_HEADERS)
    row[h["SEASON_ID"]] = "2024-25"
    row[h["GP"]] = gp
    row[h["MIN"]] = 1800.0
    row[h["PTS"]] = 1680.0
    row[h["REB"]] = 480.0
    row[h["AST"]] = 360.0
    row[h["STL"]] = 60.0
    row[h["BLK"]] = 36.0
    row[h["TOV"]] = 120.0
    row[h["PF"]] = 90.0
    row[h["FGM"]] = 660.0
    row[h["FGA"]] = 1200.0
    row[h["FG_PCT"]] = 0.55
    row[h["FG3M"]] = 120.0
    row[h["FG3A"]] = 300.0
    row[h["FG3_PCT"]] = 0.40
    row[h["FTM"]] = 240.0
    row[h["FTA"]] = 300.0
    row[h["FT_PCT"]] = 0.80
    return row


class TestHealth:
    def test_returns_200(self, client):
        assert client.get("/api/health").status_code == 200

    def test_ok(self, client):
        assert client.get("/api/health").json() == {"status": "ok"}

    def test_degraded_on_cache_failure(self, client):
        from unittest.mock import MagicMock

        broken_cache = MagicMock()
        broken_cache.set.side_effect = RuntimeError("cache unavailable")
        with patch("main._common.cache", broken_cache):
            body = client.get("/api/health").json()
        assert body == {"status": "degraded"}


class TestDates:
    @pytest.fixture(autouse=True)
    def mock_games_list(self):
        with patch("routes.scores.get_games_list", return_value=[]):
            yield

    def test_returns_200(self, client):
        assert client.get("/api/dates").status_code == 200

    def test_returns_8_dates(self, client):
        assert len(client.get("/api/dates").json()["dates"]) == 8

    def test_all_strings(self, client):
        for d in client.get("/api/dates").json()["dates"]:
            assert isinstance(d, str) and len(d) > 0

    def test_has_games_reflects_each_offset(self, client):
        with patch(
            "routes.scores.get_games_list",
            side_effect=lambda i, league_id="00": ["g"] if i in (0, 2) else [],
        ):
            body = client.get("/api/dates").json()
        assert body["hasGames"] == [
            True,
            False,
            True,
            False,
            False,
            False,
            False,
            False,
        ]


INJURY_PAYLOAD = {
    "injuries": [
        {
            "team": "Los Angeles Lakers",
            "players": [
                {
                    "name": "LeBron James",
                    "injury": "Foot",
                    "status": "Day-To-Day",
                    "updated": "Today",
                },
            ],
        }
    ],
    "lastUpdated": "2025-02-28",
    "source": "CBS Sports",
}


class TestInjuries:
    def test_503_when_file_missing(self, client):
        with patch(
            "routes.injuries.CBS_INJURIES_FILE", "/nonexistent/cbs_injuries.json"
        ):
            r = client.get("/api/injuries")
        assert r.status_code == 503

    def test_returns_data_from_file(self, client):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(INJURY_PAYLOAD, f)
            tmp = f.name
        try:
            with patch("routes.injuries.CBS_INJURIES_FILE", tmp):
                r = client.get("/api/injuries")
            assert r.status_code == 200
            assert r.json()["injuries"][0]["team"] == "Los Angeles Lakers"
        finally:
            os.unlink(tmp)

    def test_unchanged_file_served_from_cache(self, client):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(INJURY_PAYLOAD, f)
            tmp = f.name
        try:
            with patch("routes.injuries.CBS_INJURIES_FILE", tmp):
                r1 = client.get("/api/injuries")
                st = os.stat(tmp)
                with open(tmp, "w") as f:
                    f.write("not json")
                # Same mtime: only a real cache hit can still answer
                os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
                r2 = client.get("/api/injuries")
            assert r2.status_code == 200
            assert r2.json() == r1.json()
        finally:
            os.unlink(tmp)

    def test_rewritten_file_replaces_cache(self, client):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(INJURY_PAYLOAD, f)
            tmp = f.name
        try:
            with patch("routes.injuries.CBS_INJURIES_FILE", tmp):
                r1 = client.get("/api/injuries")
                st = os.stat(tmp)
                with open(tmp, "w") as f:
                    json.dump({**INJURY_PAYLOAD, "source": "Fresh"}, f)
                os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
                r2 = client.get("/api/injuries")
            assert r1.json()["source"] == "CBS Sports"
            assert r2.json()["source"] == "Fresh"
        finally:
            os.unlink(tmp)


class TestScoreboard:
    def _patch_sb(self, games=None, live_raw=None):
        from contextlib import ExitStack
        from datetime import date

        stack = ExitStack()
        sb_v3 = make_scoreboard_v3(games or [])
        stack.enter_context(
            patch("routes.scores.get_scoreboard_v3_by_date", return_value=sb_v3)
        )
        stack.enter_context(
            patch("routes.scores.scoreboard_date", return_value=date(2026, 3, 7))
        )
        stack.enter_context(
            patch("routes.scores.get_cached_scoreboard", return_value=live_raw or [])
        )
        return stack

    def test_empty_games(self, client):
        with self._patch_sb([]):
            r = client.get("/api/scoreboard")
        assert r.status_code == 200
        assert r.json()["games"] == []

    def test_game_shape(self, client):
        with self._patch_sb([make_live_game(gameStatusText="Final")]):
            r = client.get("/api/scoreboard")
        g = r.json()["games"][0]
        assert g["homeTeam"]["tricode"] == "LAL"
        assert g["awayTeam"]["tricode"] == "BOS"
        assert g["status"] == "Final"
        assert g["gameStatus"] == 3

    def test_game_status_from_live_feed(self, client):
        scheduled = make_live_game(gameStatusText="7:30 pm ET")
        live = make_live_game(gameStatus=2, gameStatusText="Q3 5:12")
        with self._patch_sb([scheduled], live_raw=[live]):
            g = client.get("/api/scoreboard").json()["games"][0]
        assert g["gameStatus"] == 2

    def test_wnba_series_uses_wnba_league(self, client):
        game = make_live_game(gameId="1042600101", gameStatusText="Final")
        with (
            self._patch_sb([game]),
            patch(
                "routes.scores._get_playoff_series_cached", return_value=({}, {})
            ) as series_mock,
        ):
            r = client.get("/api/scoreboard?league=wnba")
        assert r.status_code == 200
        series_mock.assert_called_once_with("10", season=None)

    def test_series_not_fetched_without_playoff_games(self, client):
        with (
            self._patch_sb([make_live_game(gameStatusText="Final")]),
            patch("routes.scores._get_playoff_series_cached") as series_mock,
        ):
            client.get("/api/scoreboard")
        series_mock.assert_not_called()

    def test_playin_games_cached(self):
        from routes.scores import LeagueGameFinder, _playin_games

        _playin_games("2025-26")
        _playin_games("2025-26")
        LeagueGameFinder.assert_called_once()

    def test_et_time_converted(self, client):
        with self._patch_sb([make_live_game(gameStatusText="7:30 pm ET")]):
            r = client.get("/api/scoreboard")
        assert not r.json()["games"][0]["status"].endswith(" ET")

    def test_has_date(self, client):
        with self._patch_sb([]):
            r = client.get("/api/scoreboard")
        assert "date" in r.json()

    def test_leader_stats_present(self, client):
        with self._patch_sb([make_live_game(gameStatusText="Final")]):
            r = client.get("/api/scoreboard")
        home = r.json()["games"][0]["homeTeam"]
        assert home["leader"]["points"] == 28
        assert home["leader"]["rebounds"] == 8

    def test_live_et_time_converted(self, client):
        live_game = make_live_game(gameStatus=2, gameStatusText="7:00 pm ET")
        with self._patch_sb(
            [make_live_game(gameStatusText="Q2 5:30")], live_raw=[live_game]
        ):
            r = client.get("/api/scoreboard")
        assert "CET" in r.json()["games"][0]["status"]

    def test_missing_line_score_fallback(self, client):
        sb = {
            "game_header": [
                [
                    GAME_ID,
                    "20260307/BOSLAL",
                    1,
                    "7:00 pm ET",
                    0,
                    "",
                    "2026-03-08T00:00:00Z",
                    "2026-03-07T19:00:00Z",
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
            ],
            "line_score": [],
            "game_leaders": [],
        }

        with (
            patch("routes.scores.get_scoreboard_v3_by_date", return_value=sb),
            patch("routes.scores.scoreboard_date", return_value=date(2026, 3, 7)),
            patch("routes.scores.get_cached_scoreboard", return_value=[]),
        ):
            r = client.get("/api/scoreboard")

        g = r.json()["games"][0]
        assert g["homeTeam"]["name"] == ""
        assert g["homeTeam"]["score"] == 0
        assert g["awayTeam"]["name"] == ""
        assert g["awayTeam"]["score"] == 0

    def test_two_calls_both_succeed(self, client):
        with self._patch_sb([]):
            r1 = client.get("/api/scoreboard")
            r2 = client.get("/api/scoreboard")
        assert r1.status_code == 200
        assert r2.status_code == 200

    def test_get_cached_scoreboard_exception_falls_back(self, client):
        v3_game = make_live_game(gameStatusText="7:00 pm ET")
        sb_v3 = make_scoreboard_v3([v3_game])
        with (
            patch("routes.scores.get_scoreboard_v3_by_date", return_value=sb_v3),
            patch("routes.scores.scoreboard_date", return_value=date(2026, 3, 7)),
            patch("routes.scores.get_cached_scoreboard", side_effect=Exception("boom")),
            patch("routes.scores.log_exceptions"),
        ):
            r = client.get("/api/scoreboard")
        assert r.status_code == 200
        assert r.json()["games"][0]["status"] != ""

    def test_mixed_started_unstarted_games(self, client):
        started_id = GAME_ID
        unstarted_id = "0022500001"

        started_live = make_live_game(
            gameId=started_id, gameStatus=2, gameStatusText="Q2 5:30"
        )
        unstarted_live = make_live_game(
            gameId=unstarted_id, gameStatus=1, gameStatusText="9:00 pm ET"
        )

        v3_started = make_live_game(gameStatusText="Q1 10:00")
        v3_unstarted = make_live_game(gameStatusText="9:00 pm ET")
        v3_unstarted["gameId"] = unstarted_id

        sb_v3 = make_scoreboard_v3([v3_started, v3_unstarted])
        with (
            patch("routes.scores.get_scoreboard_v3_by_date", return_value=sb_v3),
            patch("routes.scores.scoreboard_date", return_value=date(2026, 3, 7)),
            patch(
                "routes.scores.get_cached_scoreboard",
                return_value=[started_live, unstarted_live],
            ),
        ):
            r = client.get("/api/scoreboard")

        games = {g["gameId"]: g for g in r.json()["games"]}
        assert games[started_id]["status"] == "Q2 5:30"
        assert (
            "ET" in games[unstarted_id]["status"]
            or "CET" in games[unstarted_id]["status"]
        )


_BOXSCORE_RESULT = {
    "gameId": GAME_ID,
    "teams": [
        {
            "name": "Los Angeles Lakers",
            "score": 110,
            "stats": {
                "fg": "40/80",
                "fgPct": 0.5,
                "threePt": "10/25",
                "threePtPct": 0.4,
                "ft": "15/20",
                "ftPct": 0.75,
                "rebounds": 35,
                "offRebounds": 5,
                "assists": 20,
                "steals": 5,
                "blocks": 3,
                "turnovers": 10,
                "fouls": 15,
            },
            "leader": {
                "name": "LeBron James",
                "points": 28,
                "rebounds": 8,
                "assists": 6,
            },
        },
        {
            "name": "Boston Celtics",
            "score": 105,
            "stats": {
                "fg": "40/80",
                "fgPct": 0.5,
                "threePt": "10/25",
                "threePtPct": 0.4,
                "ft": "15/20",
                "ftPct": 0.75,
                "rebounds": 35,
                "offRebounds": 5,
                "assists": 20,
                "steals": 5,
                "blocks": 3,
                "turnovers": 10,
                "fouls": 15,
            },
            "leader": {
                "name": "Jayson Tatum",
                "points": 32,
                "rebounds": 9,
                "assists": 4,
            },
        },
    ],
}


class TestBoxscores:
    def test_no_games(self, client):
        with patch("routes.scores.get_games_leaders_list", return_value={}):
            r = client.get("/api/boxscores?days_offset=1")
        assert r.status_code == 200
        assert r.json()["boxscores"] == []

    def test_returns_team_data(self, client):
        leaders = {GAME_ID: [["LeBron James", 28, 8, 6, TEAM_ID_LAL]]}
        with (
            patch("routes.scores.get_games_leaders_list", return_value=leaders),
            patch("routes.scores.fetch_single_boxscore", return_value=_BOXSCORE_RESULT),
        ):
            r = client.get("/api/boxscores?days_offset=1")
        assert r.status_code == 200
        teams = r.json()["boxscores"][0]["teams"]
        assert teams[0]["name"] == "Los Angeles Lakers"
        assert teams[0]["score"] == 110

    def test_offset_too_large_rejected(self, client):
        assert client.get("/api/boxscores?days_offset=99").status_code == 422

    def test_partial_historical_day_not_cached(self, client):
        leaders = {GAME_ID: [], "0022500002": []}
        with (
            patch("routes.scores.get_games_leaders_list", return_value=leaders),
            patch(
                "routes.scores.fetch_single_boxscore",
                side_effect=[_BOXSCORE_RESULT, None],
            ),
            patch("routes.scores.cache.set") as set_mock,
        ):
            client.get("/api/boxscores?days_offset=3")
        set_mock.assert_not_called()

    def test_cache_key_includes_today(self, client):
        with (
            patch("routes.scores.get_games_leaders_list", return_value={}),
            patch("routes.scores._today_et", return_value=date(2026, 10, 4)),
            patch("routes.scores.cache.set") as set_mock,
        ):
            client.get("/api/boxscores?days_offset=3")
        assert set_mock.call_args.args[0] == "00:boxscores_2026-10-04_3"

    def test_has_date_field(self, client):
        with patch("routes.scores.get_games_leaders_list", return_value={}):
            r = client.get("/api/boxscores?days_offset=1")
        assert "date" in r.json()

    def test_default_offset(self, client):
        with patch("routes.scores.get_games_leaders_list", return_value={}) as mock:
            client.get("/api/boxscores")
        mock.assert_called_once_with(1, league_id="00")

    def test_one_game_fails_others_succeed(self, client):
        good_id = "0022500001"
        bad_id = "0022500002"
        leaders = {
            good_id: [["LeBron James", 28, 8, 6, TEAM_ID_LAL]],
            bad_id: [["Jayson Tatum", 32, 9, 4, TEAM_ID_BOS]],
        }

        def _fetch(game_id, leaders_data, league_id="00"):
            if game_id == bad_id:
                return None
            return _BOXSCORE_RESULT

        with (
            patch("routes.scores.get_games_leaders_list", return_value=leaders),
            patch("routes.scores.fetch_single_boxscore", side_effect=_fetch),
        ):
            r = client.get("/api/boxscores?days_offset=1")

        assert r.status_code == 200
        assert len(r.json()["boxscores"]) == 1


class TestLeaders:
    def _bs_dict(self):
        return {
            "game": {
                "homeTeam": {
                    "teamTricode": "LAL",
                    "players": [
                        {
                            "personId": PLAYER_ID,
                            "status": "ACTIVE",
                            "name": "LeBron James",
                            "statistics": {
                                "points": 35,
                                "reboundsTotal": 10,
                                "assists": 8,
                                "blocks": 2,
                                "steals": 3,
                                "threePointersMade": 4,
                            },
                        }
                    ],
                },
                "awayTeam": {
                    "teamTricode": "BOS",
                    "players": [
                        {
                            "status": "ACTIVE",
                            "name": "Jayson Tatum",
                            "statistics": {
                                "points": 30,
                                "reboundsTotal": 8,
                                "assists": 5,
                                "blocks": 1,
                                "steals": 2,
                                "threePointersMade": 3,
                            },
                        }
                    ],
                },
            }
        }

    def test_no_games_returns_empty(self, client):
        with patch("routes.scores.get_games_list", return_value=[]):
            r = client.get("/api/leaders?days_offset=1")
        assert r.status_code == 200
        assert r.json()["leaders"] == {}

    def test_points_leader_computed(self, client):
        with (
            patch("routes.scores.get_games_list", return_value=[GAME_ID]),
            patch(
                "routes.scores.get_cached_live_boxscore", return_value=self._bs_dict()
            ),
        ):
            r = client.get("/api/leaders?days_offset=1")
        leaders = r.json()["leaders"]
        assert leaders["points"]["value"] == 35
        assert leaders["points"]["players"][0]["name"] == "LeBron James"
        assert leaders["points"]["players"][0]["playerId"] == PLAYER_ID

    def test_inactive_player_excluded(self, client):
        bs = self._bs_dict()
        bs["game"]["homeTeam"]["players"].append(
            {
                "status": "INACTIVE",
                "name": "Injured Star",
                "statistics": {
                    "points": 99,
                    "reboundsTotal": 99,
                    "assists": 99,
                    "blocks": 99,
                    "steals": 99,
                    "threePointersMade": 99,
                },
            }
        )
        with (
            patch("routes.scores.get_games_list", return_value=[GAME_ID]),
            patch("routes.scores.get_cached_live_boxscore", return_value=bs),
        ):
            leaders = client.get("/api/leaders?days_offset=1").json()["leaders"]
        assert leaders["points"]["value"] == 35
        names = [p["name"] for cat in leaders.values() for p in cat["players"]]
        assert "Injured Star" not in names

    def test_all_categories_present(self, client):
        with (
            patch("routes.scores.get_games_list", return_value=[GAME_ID]),
            patch(
                "routes.scores.get_cached_live_boxscore", return_value=self._bs_dict()
            ),
        ):
            r = client.get("/api/leaders?days_offset=1")
        leaders = r.json()["leaders"]
        expected = {
            "points": 35,
            "rebounds": 10,
            "assists": 8,
            "blocks": 2,
            "steals": 3,
            "threePointers": 4,
        }
        for cat, value in expected.items():
            assert leaders[cat]["value"] == value
            assert leaders[cat]["players"][0]["name"] == "LeBron James"

    def test_offset_too_large_rejected(self, client):
        assert client.get("/api/leaders?days_offset=10").status_code == 422

    def test_has_date_field(self, client):
        with patch("routes.scores.get_games_list", return_value=[]):
            r = client.get("/api/leaders?days_offset=1")
        assert "date" in r.json()


class TestStandings:
    def _mock(self, rows):
        m = MagicMock()
        m.return_value.get_dict.return_value = standings_payload(rows)
        return m

    def test_east_and_west_split(self, client):
        rows = [
            make_standings_row(1, "Boston", "Celtics", "East", 50, 20),
            make_standings_row(1, "Oklahoma City", "Thunder", "West", 52, 18),
        ]
        with patch("routes.scores.leaguestandings.LeagueStandings", self._mock(rows)):
            r = client.get("/api/standings")
        body = r.json()
        assert len(body["east"]) == 1
        assert len(body["west"]) == 1

    def test_sorted_by_rank(self, client):
        rows = [
            make_standings_row(3, "Philadelphia", "76ers", "East", 30, 40),
            make_standings_row(1, "Boston", "Celtics", "East", 50, 20),
            make_standings_row(2, "Milwaukee", "Bucks", "East", 42, 28),
        ]
        with patch("routes.scores.leaguestandings.LeagueStandings", self._mock(rows)):
            r = client.get("/api/standings")
        ranks = [t["rank"] for t in r.json()["east"]]
        assert ranks == sorted(ranks)

    def test_team_data_shape(self, client):
        rows = [make_standings_row(1, "Boston", "Celtics", "East", 50, 20)]
        with patch("routes.scores.leaguestandings.LeagueStandings", self._mock(rows)):
            r = client.get("/api/standings")
        team = r.json()["east"][0]
        assert team["rank"] == 1
        assert team["name"] == "Boston Celtics"
        assert team["wins"] == 50
        assert team["losses"] == 20
        assert team["winPct"] == round(50 / 70, 3)
        assert team["last10"] == "8-2"
        assert team["streak"] == "W3"
        assert team["gamesBack"] == 2.5


class TestPlayerSearch:
    def test_finds_player(self, client):
        with patch(
            "routes.players.load_players_with_lower",
            return_value=[(p, p[1].lower()) for p in FAKE_PLAYERS],
        ):
            r = client.get("/api/players/search?q=LeBron")
        assert r.status_code == 200
        assert r.json()["players"][0]["name"] == "LeBron James"

    def test_case_insensitive(self, client):
        with patch(
            "routes.players.load_players_with_lower",
            return_value=[(p, p[1].lower()) for p in FAKE_PLAYERS],
        ):
            r = client.get("/api/players/search?q=lebron")
        assert r.json()["players"][0]["name"] == "LeBron James"

    def test_query_too_short_rejected(self, client):
        assert client.get("/api/players/search?q=L").status_code == 422

    def test_no_match_returns_empty(self, client):
        with patch(
            "routes.players.load_players_with_lower",
            return_value=[(p, p[1].lower()) for p in FAKE_PLAYERS],
        ):
            r = client.get("/api/players/search?q=Kobe")
        assert r.json()["players"] == []

    def test_capped_at_20_results(self, client):
        many = [[i, f"Player {i:02d}", 0] for i in range(30)]
        with patch(
            "routes.players.load_players_with_lower",
            return_value=[(p, p[1].lower()) for p in many],
        ):
            r = client.get("/api/players/search?q=Player")
        assert len(r.json()["players"]) == 20
        assert r.json()["total"] == 30

    def test_total_counts_all_matches_not_just_page(self, client):
        many = [[i, f"Player {i:02d}", 0] for i in range(30)]
        with patch(
            "routes.players.load_players_with_lower",
            return_value=[(p, p[1].lower()) for p in many],
        ):
            r = client.get("/api/players/search?q=Player&limit=10&offset=0")
        body = r.json()
        assert len(body["players"]) == 10
        assert body["total"] == 30

    def test_total_with_offset(self, client):
        many = [[i, f"Player {i:02d}", 0] for i in range(25)]
        with patch(
            "routes.players.load_players_with_lower",
            return_value=[(p, p[1].lower()) for p in many],
        ):
            r = client.get("/api/players/search?q=Player&limit=5&offset=10")
        body = r.json()
        assert len(body["players"]) == 5
        assert body["total"] == 25


class TestPlayerStats:
    def test_returns_live_stats(self, client):
        with (
            patch(
                "routes.players.load_players_dict",
                return_value={p[0]: p for p in FAKE_PLAYERS},
            ),
            patch(
                "routes.players.get_cached_scoreboard", return_value=[make_live_game()]
            ),
            patch(
                "routes.players.get_cached_live_boxscore",
                return_value=make_live_boxscore(),
            ),
        ):
            r = client.get(f"/api/players/stats?ids={PLAYER_ID}")

        assert r.status_code == 200
        players = r.json()["players"]
        assert len(players) == 1
        assert players[0]["points"] == 28
        assert players[0]["team"] == "LAL"

    def test_skips_games_not_started(self, client):
        with (
            patch(
                "routes.players.get_cached_scoreboard",
                return_value=[make_live_game(gameStatus=1)],
            ),
            patch("routes.players.get_cached_live_boxscore") as fetch,
        ):
            r = client.get(f"/api/players/stats?ids={PLAYER_ID}")
        assert r.json()["players"] == []
        fetch.assert_not_called()

    def test_invalid_id_returns_empty(self, client):
        r = client.get("/api/players/stats?ids=not_a_number")
        assert r.json()["players"] == []

    def test_player_not_in_game_returns_empty(self, client):
        with (
            patch(
                "routes.players.load_players_dict",
                return_value={p[0]: p for p in FAKE_PLAYERS},
            ),
            patch("routes.players.get_cached_scoreboard", return_value=[]),
        ):
            r = client.get(f"/api/players/stats?ids={PLAYER_ID}")
        assert r.json()["players"] == []

    def test_rejects_too_many_ids(self, client):
        ids = ",".join(str(i) for i in range(26))
        r = client.get(f"/api/players/stats?ids={ids}")
        assert r.status_code == 400


class TestGamePlayers:
    def test_returns_two_teams(self, client):
        with patch(
            "routes.players.get_cached_live_boxscore", return_value=make_live_boxscore()
        ):
            r = client.get(f"/api/games/{GAME_ID}/players")
        assert r.status_code == 200
        assert len(r.json()["teams"]) == 2

    def test_player_stats_present(self, client):
        with patch(
            "routes.players.get_cached_live_boxscore", return_value=make_live_boxscore()
        ):
            r = client.get(f"/api/games/{GAME_ID}/players")
        lal = next(t for t in r.json()["teams"] if t["tricode"] == "LAL")
        assert lal["players"][0]["points"] == 28

    def test_player_data_shape(self, client):
        with patch(
            "routes.players.get_cached_live_boxscore", return_value=make_live_boxscore()
        ):
            r = client.get(f"/api/games/{GAME_ID}/players")
        p = r.json()["teams"][0]["players"][0]
        for key in (
            "name",
            "minutes",
            "points",
            "rebounds",
            "assists",
            "fg",
            "threePt",
            "ft",
        ):
            assert key in p

    def test_rejects_invalid_game_id(self, client):
        r = client.get("/api/games/INVALID/players")
        assert r.status_code == 422

    @pytest.mark.parametrize("gid", ["0032500001", "0062300001"])
    def test_accepts_all_star_and_cup_final_ids(self, client, gid):
        with (
            patch(
                "routes.players._game_players_from_live",
                side_effect=RuntimeError("down"),
            ),
            patch(
                "routes.players._game_players_from_v3",
                return_value={"status": "Final", "teams": []},
            ),
            patch("routes.players.log_exceptions"),
        ):
            r = client.get(f"/api/games/{gid}/players")
        assert r.status_code == 200

    def test_periods_per_team(self, client):
        with patch(
            "routes.players.get_cached_live_boxscore", return_value=make_live_boxscore()
        ):
            r = client.get(f"/api/games/{GAME_ID}/players")
        for team in r.json()["teams"]:
            assert len(team["periods"]) == 4
            assert sum(p["score"] for p in team["periods"]) == team["score"]

    def test_game_info_fields(self, client):
        with patch(
            "routes.players.get_cached_live_boxscore", return_value=make_live_boxscore()
        ):
            r = client.get(f"/api/games/{GAME_ID}/players")
        body = r.json()
        assert body["arena"] == "Crypto.com Arena, Los Angeles"
        assert body["attendance"] == 18997
        assert [o["name"] for o in body["officials"]] == [
            "Tony Brothers",
            "Scott Foster",
        ]

    def test_v3_fallback_when_live_unavailable(self, client):
        gid = "0042500405"
        with (
            patch(
                "routes.players.get_cached_live_boxscore",
                side_effect=requests.RequestException("404"),
            ),
            patch(
                "routes.players.get_cached_boxscore_v3",
                return_value=make_v3_boxscore(gid),
            ),
        ):
            r = client.get(f"/api/games/{gid}/players")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "Final"
        assert len(body["teams"]) == 2
        nyl = next(t for t in body["teams"] if t["tricode"] == "NYL")
        assert nyl["score"] == 25
        assert nyl["periods"] == []
        assert nyl["players"][0]["name"] == "Sabrina Ionescu"

    def test_v3_fallback_orders_home_team_first(self, client):
        gid = "0042500403"
        box = make_v3_boxscore(gid)
        box["data"].reverse()
        with (
            patch(
                "routes.players.get_cached_live_boxscore",
                side_effect=requests.RequestException("404"),
            ),
            patch("routes.players.get_cached_boxscore_v3", return_value=box),
        ):
            teams = client.get(f"/api/games/{gid}/players").json()["teams"]
        assert [t["tricode"] for t in teams] == ["NYL", "LVA"]

    def test_v3_fallback_skips_dnp_players(self, client):
        gid = "0042500404"
        box = make_v3_boxscore(gid)
        box["data"][1:1] = [
            make_v3_player_row(
                gid, WNBA_NYL, 999, "Did", "NotPlay", minutes="", points=0
            ),
            make_v3_player_row(
                gid, WNBA_NYL, 998, "Zero", "Minutes", minutes="0:00", points=0
            ),
        ]
        with (
            patch(
                "routes.players.get_cached_live_boxscore",
                side_effect=requests.RequestException("404"),
            ),
            patch("routes.players.get_cached_boxscore_v3", return_value=box),
        ):
            r = client.get(f"/api/games/{gid}/players")
        assert r.status_code == 200
        nyl = next(t for t in r.json()["teams"] if t["tricode"] == "NYL")
        names = [p["name"] for p in nyl["players"]]
        assert "Did NotPlay" not in names
        assert "Zero Minutes" not in names


class TestLastNGames:
    def _get(self, client, playoffs=(), regular=None, n=5):
        if regular is None:
            regular = (make_game_log_row(),)
        with (
            patch(
                "routes.players.load_players_dict",
                return_value={p[0]: p for p in FAKE_PLAYERS},
            ),
            patch(
                "routes.players.playergamelogs.PlayerGameLogs",
                side_effect=[make_game_logs(playoffs), make_game_logs(regular)],
            ),
        ):
            return client.get(f"/api/players/{PLAYER_ID}/last-n-games?n={n}")

    def test_returns_game_log(self, client):
        r = self._get(client)
        assert r.status_code == 200
        body = r.json()
        assert body["playerId"] == PLAYER_ID
        game = body["games"][0]
        assert game["points"] == 28
        assert game["minutes"] == "34"
        assert game["fg"] == "11/20"
        assert game["matchup"] == "2026/02/27 LAL-BOS"

    def test_playoff_games_come_first_and_are_counted(self, client):
        playoff = make_game_log_row(GAME_ID="0042500101", PTS=40)
        r = self._get(client, playoffs=(playoff,), n=1)
        body = r.json()
        assert [g["points"] for g in body["games"]] == [40]
        assert body["playoffGames"] == 1

    def test_no_games_yet_returns_empty_list(self, client):
        r = self._get(client, regular=())
        assert r.status_code == 200
        assert r.json()["games"] == []

    def test_unknown_player_404(self, client):
        with patch("routes.players.load_players_dict", return_value={}):
            r = client.get("/api/players/9999999/last-n-games?n=5")
        assert r.status_code == 404

    def test_n_out_of_range_rejected(self, client):
        assert (
            client.get(f"/api/players/{PLAYER_ID}/last-n-games?n=99").status_code == 422
        )


class TestSeasonAvg:
    def _mock_career(self, rows=None):
        m = MagicMock()
        m.season_totals_regular_season.get_dict.return_value = {
            "headers": CAREER_HEADERS,
            "data": rows if rows is not None else [make_career_row()],
        }
        return m

    def test_returns_averages(self, client):
        with patch(
            "routes.players.playercareerstats.PlayerCareerStats",
            return_value=self._mock_career(),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/season-avg")
        assert r.status_code == 200
        body = r.json()
        assert body["points"] == 28.0
        assert body["rebounds"] == 8.0
        assert body["gp"] == 60

    def test_response_shape(self, client):
        with patch(
            "routes.players.playercareerstats.PlayerCareerStats",
            return_value=self._mock_career(),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/season-avg")
        for key in (
            "season",
            "gp",
            "points",
            "rebounds",
            "assists",
            "fgPct",
            "fg3Pct",
            "ftPct",
        ):
            assert key in r.json()

    def test_no_data_returns_404(self, client):
        with patch(
            "routes.players.playercareerstats.PlayerCareerStats",
            return_value=self._mock_career(rows=[]),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/season-avg")
        assert r.status_code == 404

    def test_profile_reuses_the_season_avg_career_call(self, client):
        pcs = MagicMock(return_value=self._mock_career())
        with (
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
            patch(
                "routes.players.commonplayerinfo.CommonPlayerInfo",
                side_effect=RuntimeError("down"),
            ),
            patch("routes.players.log_exceptions"),
        ):
            client.get(f"/api/players/{PLAYER_ID}/season-avg")
            r = client.get(f"/api/players/{PLAYER_ID}/profile")
        assert r.status_code == 200
        assert len(r.json()["career"]) == 1
        pcs.assert_called_once()


def _mock_profile_endpoints(bio_overrides=None, career_rows=None):
    bio_headers = [
        "DISPLAY_FIRST_LAST",
        "TEAM_ABBREVIATION",
        "TEAM_CITY",
        "TEAM_NAME",
        "JERSEY",
        "POSITION",
        "HEIGHT",
        "WEIGHT",
        "BIRTHDATE",
        "COUNTRY",
        "DRAFT_YEAR",
        "DRAFT_NUMBER",
        "SCHOOL",
        "SEASON_EXP",
    ]
    bio_row = [
        "LeBron James",
        "LAL",
        "Los Angeles",
        "Lakers",
        "23",
        "F",
        "6-9",
        "250",
        "1984-12-30",
        "USA",
        "2003",
        "1",
        "St. Vincent",
        23,
    ]
    if bio_overrides:
        for i, v in bio_overrides.items():
            bio_row[i] = v
    cpi = MagicMock()
    cpi.return_value.common_player_info.get_dict.return_value = {
        "headers": bio_headers,
        "data": [bio_row],
    }

    if career_rows is None:
        career_rows = [make_career_row()]
    pcs = MagicMock()
    pcs.return_value.season_totals_regular_season.get_dict.return_value = {
        "headers": CAREER_HEADERS,
        "data": career_rows,
    }

    return cpi, pcs


class TestPlayerProfile:
    def test_returns_full_profile(self, client):
        cpi, pcs = _mock_profile_endpoints()
        with (
            patch("routes.players.commonplayerinfo.CommonPlayerInfo", cpi),
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/profile")
        assert r.status_code == 200
        body = r.json()
        assert body["bio"]["name"] == "LeBron James"
        assert body["bio"]["team"] == "LAL"
        assert body["bio"]["jersey"] == "23"
        assert body["bio"]["position"] == "F"
        assert body["bio"]["age"] is not None
        assert len(body["career"]) == 1
        assert body["career"][0]["points"] == 28.0

    def test_career_skips_multi_team_total_row(self, client):
        h = {k: i for i, k in enumerate(CAREER_HEADERS)}
        rows = []
        for team in ("MEM", "ATL", "TOT"):
            row = make_career_row()
            row[h["TEAM_ABBREVIATION"]] = team
            rows.append(row)
        cpi, pcs = _mock_profile_endpoints(career_rows=rows)
        with (
            patch("routes.players.commonplayerinfo.CommonPlayerInfo", cpi),
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/profile")
        assert [c["team"] for c in r.json()["career"]] == ["MEM", "ATL"]

    def test_handles_missing_bio(self, client):
        cpi, pcs = _mock_profile_endpoints()
        cpi.return_value.common_player_info.get_dict.return_value = {
            "headers": [],
            "data": [],
        }
        with (
            patch("routes.players.commonplayerinfo.CommonPlayerInfo", cpi),
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/profile")
        assert r.status_code == 200
        body = r.json()
        assert body["bio"] == {}
        assert len(body["career"]) == 1

    def _highs(self, rows):
        headers = ["STAT", "STAT_VALUE", "VS_TEAM_ABBREVIATION", "DATE_EST"]
        ppv = MagicMock()
        ppv.return_value.career_highs.get_dict.return_value = {
            "headers": headers,
            "data": rows,
        }
        return ppv

    def test_career_highs_pick_latest_tie_and_skip_other_stats(self, client):
        cpi, pcs = _mock_profile_endpoints()
        ppv = self._highs(
            [
                ["FG3M", 7, "LAC", "2024-10-26T00:00:00"],
                ["PTS", 61, "MIN", "2025-04-01T00:00:00"],
                ["FTM", 22, "WAS", "2024-12-07T00:00:00"],
                ["BLK", 5, "OKC", "2017-04-12T00:00:00"],
                ["BLK", 5, "DET", "2024-01-07T00:00:00"],
                ["BLK", 5, "SAC", "2016-01-01T00:00:00"],
            ]
        )
        with (
            patch("routes.players.commonplayerinfo.CommonPlayerInfo", cpi),
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
            patch("routes.players.playerprofilev2.PlayerProfileV2", ppv),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/profile")
        assert r.json()["careerHighs"] == [
            {"stat": "PTS", "value": 61, "opponent": "MIN", "date": "2025-04-01"},
            {"stat": "BLK", "value": 5, "opponent": "DET", "date": "2024-01-07"},
            {"stat": "3PM", "value": 7, "opponent": "LAC", "date": "2024-10-26"},
        ]

    def test_career_highs_skipped_for_wnba(self, client):
        cpi, pcs = _mock_profile_endpoints()
        ppv = self._highs([["PTS", 38, "IND", "2026-09-27T00:00:00"]])
        with (
            patch("routes.players.commonplayerinfo.CommonPlayerInfo", cpi),
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
            patch("routes.players.playerprofilev2.PlayerProfileV2", ppv),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/profile?league=wnba")
        assert r.json()["careerHighs"] == []
        ppv.assert_not_called()

    def test_career_highs_failure_keeps_profile_uncached(self, client):
        cpi, pcs = _mock_profile_endpoints()
        ppv = MagicMock(side_effect=RuntimeError("down"))
        with (
            patch("routes.players.commonplayerinfo.CommonPlayerInfo", cpi),
            patch("routes.players.playercareerstats.PlayerCareerStats", pcs),
            patch("routes.players.playerprofilev2.PlayerProfileV2", ppv),
            patch("routes.players.log_exceptions"),
        ):
            r = client.get(f"/api/players/{PLAYER_ID}/profile")
        body = r.json()
        assert body["careerHighs"] == []
        assert body["bio"]["name"] == "LeBron James"
        from helpers.common import cache

        assert cache.get(f"player_profile_00_{PLAYER_ID}") is None


class TestTrades:
    def _resp(self, rows):
        m = MagicMock()
        m.raise_for_status.return_value = None
        m.json.return_value = {"NBA_Player_Movement": {"rows": rows}}
        return m

    def _row(self, **kw):
        row = {
            "Transaction_Type": "Signing",
            "TRANSACTION_DATE": "2026-02-01T00:00:00",
            "TRANSACTION_DESCRIPTION": "Brooklyn Nets signed LeBron James to a 10-Day Contract.",
            "TEAM_ID": 1610612751.0,
            "TEAM_SLUG": "nets",
            "PLAYER_ID": float(PLAYER_ID),
            "PLAYER_SLUG": "lebron-james",
            "Additional_Sort": 0.0,
            "GroupSort": "Signing 999",
        }
        row.update(kw)
        return row

    def test_returns_200(self, client):
        with (
            patch("routes.trades.requests.get", return_value=self._resp([])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.status_code == 200

    def test_response_shape(self, client):
        with (
            patch("routes.trades.requests.get", return_value=self._resp([])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        body = r.json()
        assert "transactions" in body
        assert "total" in body

    def test_team_name_resolved(self, client):
        with (
            patch("routes.trades.requests.get", return_value=self._resp([self._row()])),
            patch(
                "routes.trades.load_players_dict",
                return_value={PLAYER_ID: [PLAYER_ID, "LeBron James", TEAM_ID_LAL]},
            ),
        ):
            r = client.get("/api/trades")
        t = r.json()["transactions"][0]
        assert t["teamName"] == "Brooklyn Nets"
        assert t["teamTricode"] == "BKN"

    def test_player_name_resolved_from_dict(self, client):
        with (
            patch("routes.trades.requests.get", return_value=self._resp([self._row()])),
            patch(
                "routes.trades.load_players_dict",
                return_value={PLAYER_ID: [PLAYER_ID, "LeBron James", TEAM_ID_LAL]},
            ),
        ):
            r = client.get("/api/trades")
        assert r.json()["transactions"][0]["playerName"] == "LeBron James"
        assert r.json()["transactions"][0]["playerId"] == PLAYER_ID

    def test_player_name_falls_back_to_slug(self, client):
        row = self._row(PLAYER_ID=9999999.0, PLAYER_SLUG="grant-nelson")
        with (
            patch("routes.trades.requests.get", return_value=self._resp([row])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.json()["transactions"][0]["playerName"] == "Grant Nelson"

    def test_sorted_by_date_descending(self, client):
        rows = [
            self._row(TRANSACTION_DATE="2026-01-10T00:00:00"),
            self._row(TRANSACTION_DATE="2026-01-20T00:00:00"),
            self._row(TRANSACTION_DATE="2026-01-05T00:00:00"),
        ]
        with (
            patch("routes.trades.requests.get", return_value=self._resp(rows)),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        dates = [t["date"] for t in r.json()["transactions"]]
        assert dates == sorted(dates, reverse=True)

    def test_description_included(self, client):
        row = self._row(
            TRANSACTION_DESCRIPTION="Brooklyn Nets signed LeBron James to a 10-Day Contract."
        )
        with (
            patch("routes.trades.requests.get", return_value=self._resp([row])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert (
            r.json()["transactions"][0]["description"]
            == "Brooklyn Nets signed LeBron James to a 10-Day Contract."
        )

    def test_total_matches_row_count(self, client):
        rows = [self._row() for _ in range(5)]
        with (
            patch("routes.trades.requests.get", return_value=self._resp(rows)),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.json()["total"] == 5

    def test_bad_team_id_skips_row(self, client):
        row = self._row(TEAM_ID="not_a_number", PLAYER_ID="also_bad")
        good_row = self._row()
        with (
            patch(
                "routes.trades.requests.get",
                return_value=self._resp([row, good_row]),
            ),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.json()["total"] == 1

    def test_cached_on_second_call(self, client):
        with (
            patch(
                "routes.trades.requests.get", return_value=self._resp([])
            ) as mock_req,
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            client.get("/api/trades")
            client.get("/api/trades")
        mock_req.assert_called_once()

    def test_503_on_request_error(self, client):
        with (
            patch(
                "routes.trades.requests.get",
                side_effect=requests.RequestException("timeout"),
            ),
            patch("routes.trades.load_players_dict", return_value={}),
            patch("routes.trades.log_exceptions"),
        ):
            r = client.get("/api/trades")
        assert r.status_code == 503

    def test_unknown_team_id_returns_unknown(self, client):
        row = self._row(TEAM_ID=9999999.0)
        with (
            patch("routes.trades.requests.get", return_value=self._resp([row])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        t = r.json()["transactions"][0]
        assert t["teamName"] == "Unknown Team"
        assert t["teamTricode"] == ""

    def test_type_field_preserved(self, client):
        row = self._row(Transaction_Type="Trade")
        with (
            patch("routes.trades.requests.get", return_value=self._resp([row])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.json()["transactions"][0]["type"] == "Trade"

    def test_date_normalised_to_yyyy_mm_dd(self, client):
        row = self._row(TRANSACTION_DATE="2026-02-15T00:00:00")
        with (
            patch("routes.trades.requests.get", return_value=self._resp([row])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.json()["transactions"][0]["date"] == "2026-02-15"

    def test_player_name_falls_back_to_unknown_when_slug_empty(self, client):
        row = self._row(PLAYER_ID=9999999.0, PLAYER_SLUG="")
        with (
            patch("routes.trades.requests.get", return_value=self._resp([row])),
            patch("routes.trades.load_players_dict", return_value={}),
        ):
            r = client.get("/api/trades")
        assert r.json()["transactions"][0]["playerName"] == "Unknown Player"


WNBA_LEADERS_DATA = [
    ["Sabrina Ionescu", 25, 8, 8, WNBA_TEAM_ID_NYL],
    ["A'ja Wilson", 30, 12, 3, WNBA_TEAM_ID_LVA],
]


class TestWnbaCurrentSeason:
    def test_may_onwards_uses_current_year(self):
        with patch("helpers.stats._today_et", return_value=date(2026, 6, 15)):
            from helpers.stats import get_wnba_current_season

            assert get_wnba_current_season() == "2026-27"

    def test_before_may_uses_previous_year(self):
        with patch("helpers.stats._today_et", return_value=date(2027, 3, 1)):
            from helpers.stats import get_wnba_current_season

            assert get_wnba_current_season() == "2026-27"


class TestWnbaBoxscores:
    def test_passes_league_id(self, client):
        leaders = {WNBA_GAME_ID: WNBA_LEADERS_DATA}
        with (
            patch("routes.scores.get_games_leaders_list", return_value=leaders),
            patch("routes.scores.fetch_single_boxscore") as mock_fetch,
        ):
            mock_fetch.return_value = None
            client.get("/api/boxscores?days_offset=1&league=wnba")
        mock_fetch.assert_called_once_with(
            WNBA_GAME_ID, WNBA_LEADERS_DATA, league_id="10"
        )


class TestWnbaLeaders:
    def test_passes_league_id(self, client):
        with (
            patch("routes.scores.get_games_list", return_value=[WNBA_GAME_ID]),
            patch("routes.scores.get_cached_live_boxscore") as mock_bs,
        ):
            mock_bs.return_value = make_wnba_live_boxscore()
            r = client.get("/api/leaders?days_offset=1&league=wnba")
        mock_bs.assert_called_with(WNBA_GAME_ID, league_id="10")
        points = r.json()["leaders"]["points"]
        assert points["value"] == 30
        assert points["players"][0]["name"] == "A'ja Wilson"


class TestWnbaStandings:
    def _mock_http(self, rows):
        m = MagicMock()
        m.return_value.get_dict.return_value = standings_payload(
            rows, WNBA_STANDINGS_HEADERS
        )
        return m

    def test_unified_standings(self, client):
        rows = [
            make_wnba_standings_row(1, "New York", "Liberty", "East", 2, 0),
            make_wnba_standings_row(1, "Las Vegas", "Aces", "West", 2, 0),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/standings?league=wnba")
        body = r.json()
        assert "all" in body
        assert "east" not in body
        assert len(body["all"]) == 2
        names = {t["name"] for t in body["all"]}
        assert "New York Liberty" in names
        assert "Las Vegas Aces" in names

    def test_sorted_by_rank(self, client):
        rows = [
            make_wnba_standings_row(3, "Connecticut", "Sun", "East", 1, 2),
            make_wnba_standings_row(
                1, "New York", "Liberty", "East", 3, 0, team_id=WNBA_TEAM_ID_NYL
            ),
            make_wnba_standings_row(
                2, "Indiana", "Fever", "East", 2, 1, team_id=1611661325
            ),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/standings?league=wnba")
        ranks = [t["rank"] for t in r.json()["all"]]
        assert ranks == [1, 2, 3]

    def test_team_data_shape(self, client):
        rows = [
            make_wnba_standings_row(1, "New York", "Liberty", "East", 2, 0),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/standings?league=wnba")
        team = r.json()["all"][0]
        assert team["rank"] == 1
        assert team["name"] == "New York Liberty"
        assert team["wins"] == 2
        assert team["losses"] == 0
        assert team["winPct"] == 1.0
        assert team["last10"] == "8-2"
        assert team["streak"] == "W3"
        assert team["gamesBack"] == "-"  # leader's games-back is recomputed to "-"
        assert team["homeRecord"] == "1-0"
        assert team["awayRecord"] == "1-0"

    def test_tricode_from_teams_dict(self, client):
        rows = [
            make_wnba_standings_row(
                1, "New York", "Liberty", "East", 2, 0, team_id=WNBA_TEAM_ID_NYL
            ),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/standings?league=wnba")
        assert r.json()["all"][0]["tricode"] == "NYL"

    def test_unknown_team_falls_back_to_city(self, client):
        rows = [
            make_wnba_standings_row(
                1, "Atlantis", "Mermaids", "West", 1, 0, team_id=9999999
            ),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/standings?league=wnba")
        assert r.json()["all"][0]["tricode"] == "ATL"


class TestWnbaPlayoffs:
    def _mock_http(self, rows):
        m = MagicMock()
        m.return_value.get_dict.return_value = standings_payload(
            rows, WNBA_STANDINGS_HEADERS
        )
        return m

    def test_unified_bracket(self, client):
        rows = [
            make_wnba_standings_row(1, "New York", "Liberty", "East", 10, 2),
            make_wnba_standings_row(1, "Las Vegas", "Aces", "West", 9, 3),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/playoffs?league=wnba")
        body = r.json()
        assert "all" in body
        assert "east" not in body
        assert len(body["all"]) == 2

    def test_sorted_by_rank(self, client):
        rows = [
            make_wnba_standings_row(3, "Connecticut", "Sun", "East", 7, 5),
            make_wnba_standings_row(
                1, "New York", "Liberty", "East", 10, 2, team_id=WNBA_TEAM_ID_NYL
            ),
            make_wnba_standings_row(
                2, "Indiana", "Fever", "East", 8, 4, team_id=1611661325
            ),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
        ):
            r = client.get("/api/playoffs?league=wnba")
        ranks = [t["rank"] for t in r.json()["all"]]
        assert ranks == [1, 2, 3]

    def test_series_results_key_present(self, client):
        rows = [
            make_wnba_standings_row(1, "New York", "Liberty", "East", 10, 2),
        ]
        with (
            patch(
                "routes.scores.leaguestandingsv3.LeagueStandingsV3",
                self._mock_http(rows),
            ),
            patch(
                "routes.scores._get_playoff_series_cached", return_value=({}, {})
            ) as series_mock,
        ):
            r = client.get("/api/playoffs?league=wnba")
        assert "seriesResults" in r.json()
        series_mock.assert_called_once_with("10", season=None)


class TestWnbaGamePlayers:
    def test_passes_league_id(self, client):
        with patch(
            "routes.players.get_cached_live_boxscore",
            return_value=make_wnba_live_boxscore(),
        ) as mock_bs:
            r = client.get(f"/api/games/{WNBA_GAME_ID}/players")
        mock_bs.assert_called_once_with(WNBA_GAME_ID, league_id="10")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "Final"
        assert body["leadChanges"] == 7
        nyl, lva = body["teams"]
        assert (nyl["tricode"], nyl["score"]) == ("NYL", 85)
        assert (lva["tricode"], lva["score"]) == ("LVA", 80)
        assert nyl["flow"]["paint"] == 38
        assert nyl["players"][0]["name"] == "Sabrina Ionescu"
        assert lva["players"][0]["points"] == 30


class TestWnbaDates:
    def test_passes_league_id(self, client):
        with patch("routes.scores.get_games_list", return_value=[]) as mock:
            client.get("/api/dates?league=wnba")
        calls = mock.call_args_list
        assert all(c.kwargs.get("league_id") == "10" for c in calls)
