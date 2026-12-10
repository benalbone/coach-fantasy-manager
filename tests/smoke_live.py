#!/usr/bin/env python3
"""Light live smoke test against the PUBLIC, keyless endpoints (ESPN site/fantasy APIs, Sleeper, FantasyPros).
No credentials are used. Yahoo is skipped unless a token is already set up (--yahoo-league).

  python3 tests/smoke_live.py [--week N] [--sleeper-league ID] [--sleeper-user NAME] [--sleeper-draft ID] [--yahoo-league KEY]

Each check runs a CLI command and asserts on its output. Exit code = number of failures.
"""
import argparse, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(name, args, must=(), timeout=180):
    t0 = time.time()
    p = subprocess.run([sys.executable] + args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    out = p.stdout + p.stderr
    ok = p.returncode == 0 and all(m in out for m in must)
    print(f"{'PASS' if ok else 'FAIL'}  {name:34} {time.time() - t0:5.1f}s" + ("" if ok else f"\n      rc={p.returncode} {out.strip()[-400:]}"))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", type=int); ap.add_argument("--sleeper-league"); ap.add_argument("--sleeper-user")
    ap.add_argument("--sleeper-draft"); ap.add_argument("--yahoo-league")
    a = ap.parse_args()
    wk = ["--week", str(a.week)] if a.week else []
    checks = [
        ("espn kickoffs", ["fantasy_data.py", "kickoffs", *wk], ["kickoffs in"]),
        ("espn byes", ["fantasy_data.py", "byes"], ["Week "]),
        ("espn odds (Vegas implied totals)", ["fantasy_data.py", "odds", *wk], ["Implied"]),
        ("espn injuries + practice", ["fantasy_data.py", "injuries", "--pos", "WR"], ["Practice"]),
        ("consensus RB top 6", ["fantasy_data.py", "consensus", "--pos", "RB", "--top", "6", *wk], ["Consensus", "ITT"]),
        ("sleeper state", ["sleeper_data.py", "state"], ["season="]),
        ("sleeper trending", ["sleeper_data.py", "trending", "add", "--limit", "5"], ["Trending adds"]),
        ("sleeper projections", ["sleeper_data.py", "projections", "--pos", "TE", "--limit", "5", *wk], ["Sleeper projections"]),
        ("tradevalue chart", ["fantasy_value.py", "tradevalue", "--top", "10"], ["ROS trade value chart", "VORP"]),
        ("tradevalue chart-only trade", ["fantasy_value.py", "tradevalue", "--give", "Josh Allen", "--get", "Joe Burrow"], ["Trade points"]),
        ("keeper (Sleeper ADP)", ["fantasy_value.py", "keeper", "Josh Allen:3|Joe Burrow:9"], ["Keeper values", "ADP"]),
        ("dynasty values", ["fantasy_value.py", "dynasty", "--pos", "WR", "--top", "5"], ["Dynasty values"]),
        ("rookie pick values", ["fantasy_value.py", "pickvalue", "1.01|2.06"], ["Rookie pick values"]),
        ("draft board (synthetic slot)", ["draft_board.py", "--teams", "12", "--slot", "6", "--top", "5"], ["Recommendations", "Our picks"]),
    ]
    yahoo_probe = ("import urllib.request,urllib.error,base64\n"
                   "r=urllib.request.Request('https://api.login.yahoo.com/oauth2/get_token',data=b'grant_type=refresh_token&refresh_token=x&redirect_uri=oob',"
                   "headers={'Authorization':'Basic '+base64.b64encode(b'dummy:dummy').decode()})\n"
                   "try: urllib.request.urlopen(r)\n"
                   "except urllib.error.HTTPError as e: print('token', e.code, e.read()[:60])\n"
                   "try: urllib.request.urlopen('https://fantasysports.yahooapis.com/fantasy/v2/game/nfl')\n"
                   "except urllib.error.HTTPError as e: print('api', e.code)\n")
    checks.append(("yahoo endpoints (no creds: expect 4xx)", ["-c", yahoo_probe], ["token 400", "INVALID_CONSUMER_KEY", "api 401"]))
    if a.sleeper_user:
        checks.append(("sleeper leagues for user", ["sleeper_data.py", "leagues", a.sleeper_user], ["NFL leagues"]))
    if a.sleeper_league:
        L = a.sleeper_league
        checks += [
            ("sleeper league settings", ["sleeper_data.py", "league", L], ["scoring:"]),
            ("sleeper rosters", ["sleeper_data.py", "rosters", L], ["starters:"]),
            ("sleeper matchups", ["sleeper_data.py", "matchups", L, *wk], ["Week"]),
            ("sleeper transactions", ["sleeper_data.py", "transactions", L, *wk], ["transactions"]),
            ("consensus w/ league scoring", ["fantasy_data.py", "consensus", "--pos", "WR", "--top", "5", "--sleeper-league", L, *wk], ["Sleeper league"]),
            ("tradevalue w/ league rosters", ["fantasy_value.py", "tradevalue", "--sleeper-league", L, "--my-roster", "1", "--their-roster", "2",
                                              "--give", "Josh Allen", "--get", "Joe Burrow"], ["lineup strength"]),
        ]
    if a.sleeper_draft:
        checks.append(("draft board from Sleeper draft", ["draft_board.py", "--sleeper-draft", a.sleeper_draft, "--slot", "1", "--top", "5"], ["Draft board"]))
    if a.yahoo_league:
        checks += [("yahoo token", ["yahoo_data.py", "token-status"], ["refresh token: present"]),
                   ("yahoo settings", ["yahoo_data.py", "settings", a.yahoo_league], ["roster slots"])]
    fails = sum(not run(*c) for c in checks)
    print(f"\n{len(checks) - fails}/{len(checks)} live checks passed")
    sys.exit(fails)


if __name__ == "__main__":
    main()
