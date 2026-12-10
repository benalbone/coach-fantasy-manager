import json, os, stat, tempfile, unittest, urllib.parse
from unittest import mock
from _util import fixture, FIX, captured
import yahoo_data as yd


class OAuth(unittest.TestCase):
    def test_auth_url(self):
        u = urllib.parse.urlparse(yd.auth_url("my-id", "oob"))
        q = urllib.parse.parse_qs(u.query)
        self.assertEqual(u.netloc, "api.login.yahoo.com")
        self.assertEqual(q, {"client_id": ["my-id"], "redirect_uri": ["oob"], "response_type": ["code"], "language": ["en-us"]})

    def test_token_bodies(self):
        b = urllib.parse.parse_qs(yd.token_request_body("authorization_code", "abc", "oob").decode())
        self.assertEqual(b, {"grant_type": ["authorization_code"], "code": ["abc"], "redirect_uri": ["oob"]})
        b = urllib.parse.parse_qs(yd.token_request_body("refresh_token", "rt", "https://localhost:8080").decode())
        self.assertEqual(b["grant_type"], ["refresh_token"]); self.assertEqual(b["refresh_token"], ["rt"])

    def test_basic_auth(self):
        self.assertEqual(yd.basic_auth("id", "secret"), "Basic aWQ6c2VjcmV0")

    def test_missing_creds_exit(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                yd.creds()

    def test_token_saved_private_and_refresh_used(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"YAHOO_TOKEN_FILE": os.path.join(d, "t.json"), "YAHOO_CLIENT_ID": "i", "YAHOO_CLIENT_SECRET": "s"}
            with mock.patch.dict(os.environ, env, clear=True):
                yd.save_token({"access_token": "old", "refresh_token": "r1", "expires_at": 0})
                self.assertEqual(stat.S_IMODE(os.stat(env["YAHOO_TOKEN_FILE"]).st_mode), 0o600)
                with mock.patch.object(yd, "_post_token", return_value={"access_token": "new", "expires_at": 9e12}) as post:
                    self.assertEqual(yd.access_token(), "new")
                    body = urllib.parse.parse_qs(post.call_args[0][0].decode())
                    self.assertEqual(body["refresh_token"], ["r1"])
                saved = json.load(open(env["YAHOO_TOKEN_FILE"]))
                self.assertEqual(saved["refresh_token"], "r1")  # kept when Yahoo doesn't rotate it
                self.assertEqual(yd.access_token(), "new")       # still valid: no second refresh

    def test_no_token_exits(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"YAHOO_TOKEN_FILE": os.path.join(d, "x")}, clear=True):
            with self.assertRaises(SystemExit):
                yd.access_token()

    def test_refresh_token_env_bootstrap(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"YAHOO_TOKEN_FILE": os.path.join(d, "x"),
                                                                             "YAHOO_REFRESH_TOKEN": "boot"}, clear=True):
            self.assertEqual(yd.load_token()["refresh_token"], "boot")


class Urls(unittest.TestCase):
    def test_league_key(self):
        self.assertEqual(yd.league_key("12345"), "nfl.l.12345")
        self.assertEqual(yd.league_key("461.l.12345"), "461.l.12345")
        self.assertEqual(yd.league_key("https://football.fantasysports.yahoo.com/f1/12345/3"), "nfl.l.12345")
        with self.assertRaises(SystemExit):
            yd.league_key("not a league")

    def test_resources(self):
        A = lambda **k: type("A", (), k)
        self.assertEqual(yd.resource("leagues", A(season=None)), "users;use_login=1/games;game_keys=nfl/leagues")
        self.assertEqual(yd.resource("leagues", A(season="2025")), "users;use_login=1/games;game_codes=nfl;seasons=2025/leagues")
        self.assertEqual(yd.resource("rosters", A(league="1", week=3)), "league/nfl.l.1/teams/roster;week=3")
        self.assertEqual(yd.resource("matchups", A(league="1", week=None)), "league/nfl.l.1/scoreboard")
        self.assertEqual(yd.resource("freeagents", A(league="1", status="A", pos="WR", sort="AR", count=25)),
                         "league/nfl.l.1/players;status=A;position=WR;sort=AR;count=25;start=0/percent_owned")
        self.assertEqual(yd.resource("transactions", A(league="1", types="add,drop", count=5)),
                         "league/nfl.l.1/transactions;types=add,drop;count=5")
        self.assertEqual(yd.api_url("/league/x/settings"), "https://fantasysports.yahooapis.com/fantasy/v2/league/x/settings")


def parsed(name, fn):
    return fn(yd.parse_xml(fixture(name, "rb")))


class Parsing(unittest.TestCase):
    def test_leagues(self):
        ls = parsed("yahoo_leagues.xml", yd.parse_leagues)
        self.assertEqual([l["league_key"] for l in ls], ["461.l.12345", "461.l.67890"])
        self.assertEqual(ls[0]["num_teams"], 12); self.assertEqual(ls[0]["game_code"], "nfl")

    def test_settings(self):
        s = parsed("yahoo_settings.xml", yd.parse_settings)
        self.assertEqual(s["scoring"], "half PPR"); self.assertEqual(s["faab_budget"], 100); self.assertTrue(s["uses_faab"])
        self.assertEqual(s["bench"], 6); self.assertEqual(s["ir"], 1); self.assertIn(("W/R/T", 1), s["roster_slots"])
        self.assertEqual(s["playoff_start_week"], 15); self.assertEqual(s["trade_end_date"], "2026-11-21"); self.assertEqual(s["keepers"], 2)
        self.assertEqual(s["modifiers"]["pass_td"], 4.0)

    def test_rosters(self):
        teams = parsed("yahoo_rosters.xml", yd.parse_rosters)
        self.assertEqual(len(teams), 2)
        p = teams[0]["players"][0]
        self.assertEqual((p["name"], p["team"], p["status"], p["slot"], p["bye"]), ("Bijan Robinson", "ATL", "Q", "RB", 5))
        self.assertEqual(teams[0]["faab"], 37); self.assertEqual(teams[1]["players"][0]["slot"], "WR")

    def test_matchups(self):
        m = parsed("yahoo_scoreboard.xml", yd.parse_matchups)[0]
        self.assertEqual(m["week"], 14); self.assertEqual([t["points"] for t in m["teams"]], [88.42, 97.10])
        self.assertEqual(m["teams"][0]["projected"], 121.3)

    def test_players(self):
        ps = parsed("yahoo_players.xml", yd.parse_players)
        self.assertEqual([p["owned_pct"] for p in ps], [34.0, 12.0]); self.assertEqual(ps[1]["ownership"], "waivers")

    def test_transactions(self):
        tx = parsed("yahoo_transactions.xml", yd.parse_transactions)
        self.assertEqual(tx[0]["faab_bid"], 11); self.assertEqual(tx[0]["players"][0]["move"], "add")
        self.assertEqual(tx[0]["players"][1]["from"], "Gridiron Gang"); self.assertEqual(tx[1]["type"], "trade")

    def test_standings(self):
        st = parsed("yahoo_standings.xml", yd.parse_standings)
        self.assertEqual([t["rank"] for t in st], [1, 5]); self.assertEqual(st[1]["wins"], 6)


class Cli(unittest.TestCase):
    def test_fixture_json_round_trip(self):
        with captured() as out:
            yd.main(["settings", "12345", "--json", "--fixture", os.path.join(FIX, "yahoo_settings.xml")])
        self.assertEqual(json.loads(out.getvalue())["num_teams"], 12)

    def test_text_output(self):
        with captured() as out:
            yd.main(["freeagents", "12345", "--fixture", os.path.join(FIX, "yahoo_players.xml")])
        self.assertIn("Waiver Wonder", out.getvalue())

    def test_auth_url_cli_never_prints_secret(self):
        with mock.patch.dict(os.environ, {"YAHOO_CLIENT_ID": "cid", "YAHOO_CLIENT_SECRET": "TOPSECRET"}, clear=True):
            with captured() as out:
                yd.main(["auth-url"])
        self.assertIn("client_id=cid", out.getvalue()); self.assertNotIn("TOPSECRET", out.getvalue())

    def test_bad_args(self):
        with self.assertRaises(SystemExit):
            yd.main(["freeagents", "1", "--status", "X"])


if __name__ == "__main__":
    unittest.main()
