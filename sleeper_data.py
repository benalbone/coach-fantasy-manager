#!/usr/bin/env python3
"""Sleeper public READ API helper for the fantasy football manager skill.

No login, no credentials. Reads only: Sleeper has no public write API, so lineups,
waiver claims and trades must be done in the signed-in Sleeper web app.

Usage:
  sleeper_data.py state                                   current NFL season/week
  sleeper_data.py user <username>                         username -> user_id
  sleeper_data.py leagues <username|user_id> [--season Y] leagues a user is in
  sleeper_data.py league <league_id>                      settings summary (scoring, slots, waivers, playoffs, deadline)
  sleeper_data.py rosters <league_id>                     rosters with owner, record, starters, bench
  sleeper_data.py matchups <league_id> [--week N]         head-to-head scores/points for a week
  sleeper_data.py transactions <league_id> [--week N]     trades, waiver claims, adds/drops for a week
  sleeper_data.py players "Name|Name"                     look up players in the (cached) players dictionary
  sleeper_data.py trending add|drop [--hours 24] [--limit 25]
  sleeper_data.py projections [--week N] [--pos WR] [--scoring ppr|half|std] [--limit 30]

Env: FANTASY_CACHE_DIR (default ~/.cache/fantasy-skill) holds the players dictionary, refreshed at most daily.
"""
import argparse, json, os, sys, time, urllib.error, urllib.request, urllib.parse
from datetime import datetime, timezone

API = "https://api.sleeper.app/v1"
PROJ = "https://api.sleeper.com/projections/nfl"
CACHE_DIR = os.environ.get("FANTASY_CACHE_DIR", os.path.expanduser("~/.cache/fantasy-skill"))
PLAYERS_FILE = os.path.join(CACHE_DIR, "sleeper_players_nfl.json")
WAIVER_TYPES = {0: "rolling (standard)", 1: "reverse standings", 2: "FAAB"}
LEAGUE_TYPES = {0: "redraft", 1: "keeper", 2: "dynasty"}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def state():
    return get(f"{API}/state/nfl")


def players_dict(max_age_h=24):
    """Players dictionary (~5 MB). Sleeper asks for at most one fetch per day, so cache it."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    if os.path.exists(PLAYERS_FILE) and time.time() - os.path.getmtime(PLAYERS_FILE) < max_age_h * 3600:
        return json.load(open(PLAYERS_FILE))
    d = get(f"{API}/players/nfl")
    tmp = PLAYERS_FILE + ".tmp"
    json.dump(d, open(tmp, "w"))
    os.replace(tmp, PLAYERS_FILE)
    return d


def pname(pl, pid):
    p = pl.get(str(pid))
    if not p:
        return str(pid)
    if p.get("position") == "DEF":
        return f"{p.get('team')} D/ST"
    return f"{p.get('first_name', '')} {p.get('last_name', '')}".strip() + f" ({p.get('position')}, {p.get('team') or 'FA'})"


def resolve_user(u):
    if u.isdigit():
        return u
    d = get(f"{API}/user/{urllib.parse.quote(u)}")
    if not d:
        sys.exit(f"No Sleeper user named {u!r}")
    return d["user_id"]


def week_or_current(a):
    return a.week or state()["week"]


# ---- commands ---------------------------------------------------------------
def c_state(a):
    s = state()
    print(f"season={s['season']} type={s['season_type']} week={s['week']} display_week={s.get('display_week')}")


def c_user(a):
    d = get(f"{API}/user/{urllib.parse.quote(a.username)}")
    if not d:
        sys.exit("not found")
    print(f"user_id={d['user_id']} display_name={d['display_name']} username={d.get('username')}")


def c_leagues(a):
    uid = resolve_user(a.user)
    season = a.season or state()["league_season"]
    ls = get(f"{API}/user/{uid}/leagues/nfl/{season}") or []
    print(f"{len(ls)} NFL leagues for {a.user} in {season}")
    for l in ls:
        s = l["settings"]
        print(f"{l['league_id']}  {l['name']!r:34} {l['status']:10} teams={l['total_rosters']} "
              f"type={LEAGUE_TYPES.get(s.get('type'), s.get('type'))} waivers={WAIVER_TYPES.get(s.get('waiver_type'))}")


def scoring_label(sc):
    rec = sc.get("rec", 0)
    fmt = {1.0: "PPR", 0.5: "half PPR", 0.0: "standard"}.get(rec, f"rec={rec}")
    extras = []
    if sc.get("bonus_rec_te"):
        extras.append(f"TE premium +{sc['bonus_rec_te']}")
    if sc.get("pass_td", 4) != 4:
        extras.append(f"pass TD {sc['pass_td']}")
    return fmt + (" (" + ", ".join(extras) + ")" if extras else "")


def c_league(a):
    l = get(f"{API}/league/{a.league_id}")
    if not l:
        sys.exit("league not found (is it public / the right id?)")
    s, sc = l["settings"], l.get("scoring_settings", {})
    pos = l.get("roster_positions", [])
    print(f"{l['name']} | season {l['season']} | status {l['status']} | teams {l['total_rosters']}")
    print(f"format: {LEAGUE_TYPES.get(s.get('type'), s.get('type'))}   scoring: {scoring_label(sc)}")
    print(f"roster slots: {', '.join(p for p in pos if p != 'BN')}  bench={pos.count('BN')} IR={s.get('reserve_slots', 0)} taxi={s.get('taxi_slots', 0)}")
    wt = WAIVER_TYPES.get(s.get("waiver_type"), s.get("waiver_type"))
    extra = f", budget ${s.get('waiver_budget')}" if s.get("waiver_type") == 2 else ""
    day = s.get("waiver_day_of_week")
    dayname = DAYS[day] if isinstance(day, int) and 0 <= day < 7 else "?"
    print(f"waivers: {wt}{extra}; clear days after drop={s.get('waiver_clear_days')}; waiver_day_of_week={day} (~{dayname} if Mon=0; confirm day and time in the app)")
    print(f"playoffs: {s.get('playoff_teams')} teams from week {s.get('playoff_week_start')}; trade deadline: week {s.get('trade_deadline') or 'none'}; leg start week {s.get('start_week')}")
    keys = ("pass_yd", "pass_td", "pass_int", "rush_yd", "rush_td", "rec", "rec_yd", "rec_td", "fum_lost", "bonus_rec_te", "bonus_rec_rb", "bonus_rec_wr", "fgm_0_19", "xpm")
    print("scoring: " + ", ".join(f"{k}={sc[k]}" for k in keys if k in sc))
    print(f"draft_id={l.get('draft_id')}  previous_league_id={l.get('previous_league_id')}")


def owners(lid):
    users = get(f"{API}/league/{lid}/users") or []
    return {u["user_id"]: (u.get("metadata") or {}).get("team_name") or u["display_name"] for u in users}


def c_rosters(a):
    pl = players_dict()
    own = owners(a.league_id)
    for r in get(f"{API}/league/{a.league_id}/rosters"):
        st = r.get("settings", {})
        print(f"\n#{r['roster_id']} {own.get(r.get('owner_id'), '?')}  record {st.get('wins', 0)}-{st.get('losses', 0)}-{st.get('ties', 0)}"
              f"  PF {st.get('fpts', 0)}.{str(st.get('fpts_decimal', 0)).zfill(2)}")
        starters = r.get("starters") or []
        print("  starters: " + "; ".join(pname(pl, p) for p in starters))
        bench = [p for p in (r.get("players") or []) if p not in starters and p not in (r.get("reserve") or [])]
        print("  bench:    " + "; ".join(pname(pl, p) for p in bench))
        if r.get("reserve"):
            print("  IR:       " + "; ".join(pname(pl, p) for p in r["reserve"]))


def c_matchups(a):
    week = week_or_current(a)
    pl = players_dict()
    own = owners(a.league_id)
    rost = {r["roster_id"]: own.get(r.get("owner_id"), "?") for r in get(f"{API}/league/{a.league_id}/rosters")}
    rows = get(f"{API}/league/{a.league_id}/matchups/{week}") or []
    groups = {}
    for r in rows:
        groups.setdefault(r.get("matchup_id"), []).append(r)
    print(f"Week {week}: {len(rows)} teams")
    for mid, g in sorted(groups.items(), key=lambda x: (x[0] is None, x[0])):
        print("  vs  ".join(f"{rost.get(r['roster_id'], '?')} {r.get('points', 0)}" for r in g) + f"   (matchup {mid})")
        if a.detail:
            for r in g:
                print(f"    {rost.get(r['roster_id'])}: " + "; ".join(pname(pl, p) for p in (r.get('starters') or [])))


def c_transactions(a):
    week = week_or_current(a)
    pl = players_dict()
    own = owners(a.league_id)
    rost = {r["roster_id"]: own.get(r.get("owner_id"), "?") for r in get(f"{API}/league/{a.league_id}/rosters")}
    tx = get(f"{API}/league/{a.league_id}/transactions/{week}") or []
    print(f"Week {week}: {len(tx)} transactions")
    for t in sorted(tx, key=lambda x: x.get("created", 0)):
        when = datetime.fromtimestamp(t["created"] / 1000, timezone.utc).strftime("%a %d %b %H:%M UTC")
        who = ", ".join(rost.get(i, str(i)) for i in t.get("roster_ids", []))
        bid = (t.get("settings") or {}).get("waiver_bid")
        print(f"{when}  {t['type']:13} {t['status']:9} {who}" + (f"  bid=${bid}" if bid is not None else ""))
        for pid, rid in (t.get("adds") or {}).items():
            print(f"    + {pname(pl, pid)} -> {rost.get(rid, rid)}")
        for pid, rid in (t.get("drops") or {}).items():
            print(f"    - {pname(pl, pid)} <- {rost.get(rid, rid)}")
        for p in t.get("draft_picks") or []:
            print(f"    pick {p['season']} round {p['round']} -> {rost.get(p['owner_id'])}")


def c_players(a):
    pl = players_dict()
    for n in [x.strip().lower() for x in a.names.split("|") if x.strip()]:
        hits = [(pid, p) for pid, p in pl.items()
                if n in f"{p.get('first_name', '')} {p.get('last_name', '')}".lower() and p.get("active")]
        if not hits:
            print("NOT FOUND:", n)
        for pid, p in hits[:5]:
            print(f"{pid:>6} {p.get('first_name')} {p.get('last_name')} {p.get('position')} {p.get('team') or 'FA'} "
                  f"status={p.get('status')} injury={p.get('injury_status')} depth={p.get('depth_chart_order')} age={p.get('age')}")


def c_trending(a):
    pl = players_dict()
    rows = get(f"{API}/players/nfl/trending/{a.kind}?lookback_hours={a.hours}&limit={a.limit}")
    print(f"Trending {a.kind}s, last {a.hours}h (count = leagues)")
    for r in rows:
        print(f"{r['count']:>7}  {pname(pl, r['player_id'])}")


def proj_points(stats, scoring="ppr", league_scoring=None):
    """Points from Sleeper's projected raw stats. With league_scoring, apply the league's own weights."""
    if league_scoring:
        return round(sum(v * league_scoring[k] for k, v in stats.items() if k in league_scoring and isinstance(v, (int, float))), 2)
    return stats.get({"ppr": "pts_ppr", "half": "pts_half_ppr", "std": "pts_std"}[scoring])


def fetch_projections(week, season=None, positions=("QB", "RB", "WR", "TE", "K", "DEF")):
    season = season or state()["league_season"]
    q = "&".join(f"position[]={p}" for p in positions)
    return get(f"{PROJ}/{season}/{week}?season_type=regular&{q}") or []


def c_projections(a):
    week = week_or_current(a)
    rows = fetch_projections(week, positions=[a.pos] if a.pos else ("QB", "RB", "WR", "TE", "K", "DEF"))
    out = []
    for r in rows:
        pts = proj_points(r.get("stats") or {}, a.scoring)
        if pts is not None:
            p = r.get("player") or {}
            out.append((pts, f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), (r.get('player') or {}).get('position') or '', r.get("team")))
    out.sort(reverse=True)
    print(f"Sleeper projections week {week} ({a.scoring})")
    for pts, n, pos, team in out[:a.limit]:
        print(f"{pts:6.1f}  {n} {pos} {team}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state")
    sub.add_parser("user").add_argument("username")
    s = sub.add_parser("leagues"); s.add_argument("user"); s.add_argument("--season")
    sub.add_parser("league").add_argument("league_id")
    sub.add_parser("rosters").add_argument("league_id")
    for n in ("matchups", "transactions"):
        s = sub.add_parser(n); s.add_argument("league_id"); s.add_argument("--week", type=int)
        if n == "matchups": s.add_argument("--detail", action="store_true")
    sub.add_parser("players").add_argument("names")
    s = sub.add_parser("trending"); s.add_argument("kind", choices=["add", "drop"]); s.add_argument("--hours", type=int, default=24); s.add_argument("--limit", type=int, default=25)
    s = sub.add_parser("projections"); s.add_argument("--week", type=int); s.add_argument("--pos"); s.add_argument("--limit", type=int, default=30)
    s.add_argument("--scoring", choices=["ppr", "half", "std"], default="ppr")
    a = ap.parse_args()
    try:
        {"state": c_state, "user": c_user, "leagues": c_leagues, "league": c_league, "rosters": c_rosters,
         "matchups": c_matchups, "transactions": c_transactions, "players": c_players, "trending": c_trending,
         "projections": c_projections}[a.cmd](a)
    except urllib.error.HTTPError as ex:
        sys.exit(f"HTTP {ex.code} from {ex.url.split('?')[0]} (not found, private, or rate limited)")
    except urllib.error.URLError as ex:
        sys.exit(f"Network error: {ex.reason}")
