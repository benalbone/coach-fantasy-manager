#!/usr/bin/env python3
"""Yahoo Fantasy Sports API (read-only) helper for the fantasy football manager skill.

Yahoo has no keyless API: every read needs OAuth2 with the USER'S OWN Yahoo developer app.
The user creates an app at https://developer.yahoo.com/apps/create/ (API permissions: Fantasy Sports, Read)
and supplies its credentials through environment variables (host secrets), never in chat:
  YAHOO_CLIENT_ID, YAHOO_CLIENT_SECRET     required
  YAHOO_REDIRECT_URI                       default "oob" (must match the app; use e.g. https://localhost:8080 if oob is refused)
  YAHOO_REFRESH_TOKEN                      optional: bootstrap from a stored secret instead of the code flow
  YAHOO_TOKEN_FILE                         default $FANTASY_CACHE_DIR/yahoo_token.json (chmod 600, never printed)

Usage:
  yahoo_data.py auth-url                         print the consent URL for the user to open and approve
  yahoo_data.py auth-code [CODE|-]               exchange the one-time code (or read it from stdin with '-')
  yahoo_data.py token-status                     token present? expires when? (no token values shown)
  yahoo_data.py leagues [--season Y]             the user's NFL leagues (league_key, name, teams, scoring)
  yahoo_data.py settings LEAGUE                  scoring, roster slots, waivers/FAAB, trade deadline, playoffs, keepers
  yahoo_data.py standings LEAGUE
  yahoo_data.py rosters LEAGUE [--week N]        every team's roster with lineup slot and status
  yahoo_data.py matchups LEAGUE [--week N]       scoreboard: points and projections per matchup
  yahoo_data.py freeagents LEAGUE [--pos WR] [--status A|FA|W] [--count 25] [--sort AR|OR|PTS]
  yahoo_data.py transactions LEAGUE [--types add,drop,trade] [--count 25]
  yahoo_data.py raw RESOURCE                     GET any fantasy/v2 resource path (debugging; prints XML)
LEAGUE may be a league key (449.l.12345 / nfl.l.12345), a bare league id, or the league URL.
Every read command accepts --json and --fixture FILE (parse a saved XML response offline; used by tests).
Writes (lineups, add/drop, claims, trades) are done in the signed-in Yahoo web UI, not here.
"""
import argparse, base64, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

AUTH_URL = "https://api.login.yahoo.com/oauth2/request_auth"
TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"
API = "https://fantasysports.yahooapis.com/fantasy/v2"
CACHE_DIR = os.environ.get("FANTASY_CACHE_DIR", os.path.expanduser("~/.cache/fantasy-skill"))


# ---- config / OAuth -----------------------------------------------------------------
def token_file():
    return os.environ.get("YAHOO_TOKEN_FILE") or os.path.join(CACHE_DIR, "yahoo_token.json")


def creds():
    cid, sec = os.environ.get("YAHOO_CLIENT_ID"), os.environ.get("YAHOO_CLIENT_SECRET")
    if not cid or not sec:
        sys.exit("Set YAHOO_CLIENT_ID and YAHOO_CLIENT_SECRET (from the user's own Yahoo developer app) as secrets/env vars.")
    return cid, sec, os.environ.get("YAHOO_REDIRECT_URI", "oob")


def auth_url(client_id, redirect_uri="oob"):
    return AUTH_URL + "?" + urllib.parse.urlencode(
        {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "language": "en-us"})


def token_request_body(grant, value, redirect_uri="oob"):
    """Form body for the token endpoint. grant = 'authorization_code' (value=code) or 'refresh_token'."""
    key = "code" if grant == "authorization_code" else "refresh_token"
    return urllib.parse.urlencode({"grant_type": grant, key: value, "redirect_uri": redirect_uri}).encode()


def basic_auth(client_id, secret):
    return "Basic " + base64.b64encode(f"{client_id}:{secret}".encode()).decode()


def _post_token(body):
    cid, sec, _ = creds()
    req = urllib.request.Request(TOKEN_URL, data=body, method="POST", headers={
        "Authorization": basic_auth(cid, sec), "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            tok = json.load(r)
    except urllib.error.HTTPError as ex:
        detail = ex.read().decode("utf-8", "ignore")[:200]
        detail = re.sub(r'"(access|refresh)_token"\s*:\s*"[^"]+"', r'"\1_token":"<hidden>"', detail)
        sys.exit(f"Yahoo token endpoint returned HTTP {ex.code}: {detail}")
    tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
    return tok


def save_token(tok):
    path = token_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({k: tok.get(k) for k in ("access_token", "refresh_token", "expires_at", "token_type", "xoauth_yahoo_guid")}, f)
    os.replace(path + ".tmp", path)
    os.chmod(path, 0o600)


def load_token():
    path = token_file()
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    if os.environ.get("YAHOO_REFRESH_TOKEN"):
        return {"refresh_token": os.environ["YAHOO_REFRESH_TOKEN"], "expires_at": 0}
    return None


def access_token():
    tok = load_token()
    if not tok:
        sys.exit("No Yahoo token yet. Run `yahoo_data.py auth-url`, have the user approve, then `yahoo_data.py auth-code -`.")
    if not tok.get("access_token") or time.time() >= tok.get("expires_at", 0):
        _, _, redirect = creds()
        new = _post_token(token_request_body("refresh_token", tok["refresh_token"], redirect))
        new.setdefault("refresh_token", tok["refresh_token"])  # Yahoo may or may not rotate it
        save_token(new)
        tok = new
    return tok["access_token"]


# ---- URL building ---------------------------------------------------------------------
def league_key(x):
    """Accept a league key, bare id, or league URL; return a key like 'nfl.l.12345' or '449.l.12345'."""
    x = str(x).strip()
    m = re.search(r"football\.fantasysports\.yahoo\.com/f1/(\d+)", x)
    if m:
        return f"nfl.l.{m.group(1)}"
    if re.fullmatch(r"(?:\d+|nfl)\.l\.\d+", x):
        return x
    if x.isdigit():
        return f"nfl.l.{x}"
    sys.exit(f"Not a Yahoo league key, id or URL: {x!r}")


def params(**kw):
    """Yahoo matrix parameters: ;key=value (lists joined by commas), skipping None."""
    out = ""
    for k, v in kw.items():
        if v is None or v == "":
            continue
        out += f";{k}={','.join(map(str, v)) if isinstance(v, (list, tuple)) else v}"
    return out


def resource(cmd, a):
    """Resource path (under fantasy/v2) for each read command."""
    if cmd == "leagues":
        g = params(game_codes="nfl", seasons=a.season) if getattr(a, "season", None) else params(game_keys="nfl")
        return f"users;use_login=1/games{g}/leagues"
    lk = league_key(a.league)
    week = params(week=getattr(a, "week", None))
    return {
        "settings": f"league/{lk}/settings",
        "standings": f"league/{lk}/standings",
        "rosters": f"league/{lk}/teams/roster{week}",
        "matchups": f"league/{lk}/scoreboard{week}",
        "freeagents": f"league/{lk}/players" + params(status=getattr(a, "status", None), position=getattr(a, "pos", None),
                                                       sort=getattr(a, "sort", None), count=getattr(a, "count", None), start=0)
                       + "/percent_owned",
        "transactions": f"league/{lk}/transactions" + params(types=getattr(a, "types", None), count=getattr(a, "count", None)),
    }[cmd]


def api_url(path):
    return f"{API}/{path.lstrip('/')}"


def fetch_xml(path):
    req = urllib.request.Request(api_url(path), headers={"Authorization": f"Bearer {access_token()}", "User-Agent": "fantasy-skill"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


# ---- XML parsing ------------------------------------------------------------------------
def strip_ns(root):
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def parse_xml(data):
    return strip_ns(ET.fromstring(data))


def t(el, path, cast=str, default=None):
    if el is None:
        return default
    x = el.find(path)
    if x is None or x.text is None:
        return default
    try:
        return cast(x.text.strip())
    except ValueError:
        return default


def _player(p):
    return {"player_key": t(p, "player_key"), "name": t(p, "name/full"), "pos": t(p, "display_position"),
            "team": (t(p, "editorial_team_abbr") or "").upper() or None, "status": t(p, "status"),
            "injury": t(p, "injury_note"), "bye": t(p, "bye_weeks/week", int),
            "slot": t(p, "selected_position/position"), "owned_pct": t(p, "ownership/percent_owned/value", float)
            or t(p, "percent_owned/value", float), "ownership": t(p, "ownership/ownership_type"),
            "owner_team": t(p, "ownership/owner_team_name")}


def parse_leagues(root):
    out = []
    for g in root.iter("game"):
        for l in g.iter("league"):
            out.append({"league_key": t(l, "league_key"), "name": t(l, "name"), "season": t(l, "season"),
                        "num_teams": t(l, "num_teams", int), "scoring_type": t(l, "scoring_type"),
                        "draft_status": t(l, "draft_status"), "current_week": t(l, "current_week", int), "url": t(l, "url"),
                        "game_code": t(g, "code")})
    return out


STAT_NAMES = {"4": "pass_yd", "5": "pass_td", "6": "int", "8": "rush_yd", "9": "rush_td", "11": "rec", "12": "rec_yd",
              "13": "rec_td", "18": "fum_lost"}


def parse_settings(root):
    lg = root.find("league")
    s = lg.find("settings")
    names = {t(x, "stat_id"): t(x, "display_name") or t(x, "name") for x in s.iterfind("stat_categories/stats/stat")}
    mods = {t(x, "stat_id"): t(x, "value", float) for x in s.iterfind("stat_modifiers/stats/stat")}
    rec = mods.get("11", 0.0)
    scoring = {1.0: "full PPR", 0.5: "half PPR", 0.0: "standard"}.get(rec, f"{rec} per reception")
    slots = [(t(x, "position"), t(x, "count", int)) for x in s.iterfind("roster_positions/roster_position")]
    return {
        "name": t(lg, "name"), "league_key": t(lg, "league_key"), "season": t(lg, "season"), "num_teams": t(lg, "num_teams", int),
        "scoring": scoring, "rec_points": rec, "pass_td": mods.get("5"),
        "modifiers": {STAT_NAMES.get(k, names.get(k, k)): v for k, v in mods.items()},
        "roster_slots": slots, "bench": sum(c for p, c in slots if p == "BN"), "ir": sum(c for p, c in slots if p == "IR"),
        "draft_type": t(s, "draft_type"), "auction": t(s, "is_auction_draft") == "1",
        "uses_faab": t(s, "uses_faab") == "1", "faab_budget": t(s, "faab_budget", int),
        "waiver_type": t(s, "waiver_type"), "waiver_rule": t(s, "waiver_rule"), "waiver_time_days": t(s, "waiver_time", int),
        "trade_end_date": t(s, "trade_end_date"), "trade_ratify_type": t(s, "trade_ratify_type"),
        "trade_reject_time_days": t(s, "trade_reject_time", int),
        "playoff_start_week": t(s, "playoff_start_week", int), "num_playoff_teams": t(s, "num_playoff_teams", int),
        "uses_playoff_reseeding": t(s, "uses_playoff_reseeding") == "1",
        "keepers": t(s, "max_keepers", int) or t(s, "num_keepers", int), "league_type": t(lg, "league_type"),
        "is_keeper": t(s, "is_keeper") or None, "current_week": t(lg, "current_week", int)}


def parse_standings(root):
    out = []
    for tm in root.iter("team"):
        out.append({"team_key": t(tm, "team_key"), "name": t(tm, "name"), "rank": t(tm, "team_standings/rank", int),
                    "wins": t(tm, "team_standings/outcome_totals/wins", int), "losses": t(tm, "team_standings/outcome_totals/losses", int),
                    "ties": t(tm, "team_standings/outcome_totals/ties", int), "points_for": t(tm, "team_standings/points_for", float),
                    "points_against": t(tm, "team_standings/points_against", float), "faab": t(tm, "faab_balance", int),
                    "waiver_priority": t(tm, "waiver_priority", int)})
    return sorted(out, key=lambda r: r["rank"] or 99)


def parse_rosters(root):
    teams = []
    for tm in root.iter("team"):
        teams.append({"team_key": t(tm, "team_key"), "name": t(tm, "name"),
                      "manager": t(tm, "managers/manager/nickname"), "faab": t(tm, "faab_balance", int),
                      "players": [_player(p) for p in tm.iterfind("roster/players/player")]})
    return teams


def parse_matchups(root):
    out = []
    for m in root.iter("matchup"):
        out.append({"week": t(m, "week", int), "status": t(m, "status"), "playoffs": t(m, "is_playoffs") == "1",
                    "winner": t(m, "winner_team_key"),
                    "teams": [{"team_key": t(x, "team_key"), "name": t(x, "name"), "points": t(x, "team_points/total", float),
                               "projected": t(x, "team_projected_points/total", float)} for x in m.iterfind("teams/team")]})
    return out


def parse_players(root):
    return [_player(p) for p in root.iter("player")]


def parse_transactions(root):
    out = []
    for tx in root.iter("transaction"):
        ts = t(tx, "timestamp", int)
        out.append({"key": t(tx, "transaction_key"), "type": t(tx, "type"), "status": t(tx, "status"), "timestamp": ts,
                    "faab_bid": t(tx, "faab_bid", int),
                    "players": [{"name": t(p, "name/full"), "pos": t(p, "display_position"),
                                 "move": t(p, "transaction_data/type"),
                                 "from": t(p, "transaction_data/source_team_name") or t(p, "transaction_data/source_type"),
                                 "to": t(p, "transaction_data/destination_team_name") or t(p, "transaction_data/destination_type")}
                                for p in tx.iterfind("players/player")]})
    return out


PARSERS = {"leagues": parse_leagues, "settings": parse_settings, "standings": parse_standings, "rosters": parse_rosters,
           "matchups": parse_matchups, "freeagents": parse_players, "transactions": parse_transactions}


# ---- printing -----------------------------------------------------------------------------
def show(cmd, d):
    if cmd == "leagues":
        for l in d:
            print(f"{l['league_key']:16} {l['name']!r:32} season={l['season']} teams={l['num_teams']} draft={l['draft_status']} week={l['current_week']}")
    elif cmd == "settings":
        print(f"{d['name']} | {d['season']} | {d['num_teams']} teams | scoring {d['scoring']} (pass TD {d['pass_td']})")
        print("roster slots: " + ", ".join(f"{p}x{c}" for p, c in d["roster_slots"]))
        wv = f"FAAB ${d['faab_budget']}" if d["uses_faab"] else f"priority ({d['waiver_rule'] or d['waiver_type']})"
        print(f"waivers: {wv}, waiver period {d['waiver_time_days']} day(s); trade deadline {d['trade_end_date']} "
              f"(review: {d['trade_ratify_type']}, {d['trade_reject_time_days']} day(s))")
        print(f"playoffs: {d['num_playoff_teams']} teams from week {d['playoff_start_week']}; draft {d['draft_type']}"
              f"{' auction' if d['auction'] else ''}; keepers {d['keepers'] or 0}")
        print("scoring modifiers: " + ", ".join(f"{k}={v:g}" for k, v in d["modifiers"].items() if v is not None))
    elif cmd == "standings":
        for r in d:
            print(f"{r['rank']:>2}. {r['name']:28} {r['wins']}-{r['losses']}-{r['ties']}  PF {r['points_for']}  PA {r['points_against']}"
                  + (f"  FAAB ${r['faab']}" if r['faab'] is not None else "") + (f"  WP {r['waiver_priority']}" if r['waiver_priority'] else ""))
    elif cmd == "rosters":
        for tm in d:
            print(f"\n{tm['team_key']} {tm['name']} ({tm['manager']})" + (f"  FAAB ${tm['faab']}" if tm["faab"] is not None else ""))
            for p in tm["players"]:
                print(f"   {p['slot'] or '?':5} {p['name']:24} {p['pos']:6} {p['team'] or 'FA':4} {p['status'] or ''}")
    elif cmd == "matchups":
        for m in d:
            print("  vs  ".join(f"{x['name']} {x['points']} (proj {x['projected']})" for x in m["teams"]) + f"   [{m['status']}]")
    elif cmd == "freeagents":
        for p in d:
            print(f"{p['name']:24} {p['pos']:6} {p['team'] or 'FA':4} {p['status'] or '':4} owned={p['owned_pct']}% {p['ownership'] or ''}")
    elif cmd == "transactions":
        for tx in d:
            when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(tx["timestamp"])) if tx["timestamp"] else "?"
            print(f"{when}  {tx['type']:10} {tx['status']}" + (f"  bid ${tx['faab_bid']}" if tx["faab_bid"] is not None else ""))
            for p in tx["players"]:
                print(f"    {p['move']:5} {p['name']} ({p['pos']}) {p['from']} -> {p['to']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth-url")
    sub.add_parser("auth-code").add_argument("code", nargs="?", default="-")
    sub.add_parser("token-status")
    sub.add_parser("raw").add_argument("resource")
    s = sub.add_parser("leagues"); s.add_argument("--season")
    for n in ("settings", "standings", "rosters", "matchups", "freeagents", "transactions"):
        s = sub.add_parser(n); s.add_argument("league")
        if n in ("rosters", "matchups"):
            s.add_argument("--week", type=int)
        if n == "freeagents":
            s.add_argument("--pos"); s.add_argument("--status", default="A", choices=["A", "FA", "W"])
            s.add_argument("--sort", default="AR"); s.add_argument("--count", type=int, default=25)
        if n == "transactions":
            s.add_argument("--types", default="add,drop,trade"); s.add_argument("--count", type=int, default=25)
    for s in sub.choices.values():
        if s.prog.split()[-1] in PARSERS:
            s.add_argument("--json", action="store_true"); s.add_argument("--fixture", help="parse this saved XML instead of calling Yahoo")
    a = ap.parse_args(argv)

    if a.cmd == "auth-url":
        cid, _, redirect = creds()
        print("Ask the user to open this, sign in to Yahoo and approve, then paste back ONLY the code shown:")
        print(auth_url(cid, redirect)); return
    if a.cmd == "auth-code":
        _, _, redirect = creds()
        code = sys.stdin.readline().strip() if a.code == "-" else a.code
        save_token(_post_token(token_request_body("authorization_code", code, redirect)))
        print(f"Saved Yahoo token to {token_file()} (mode 600; values not shown)."); return
    if a.cmd == "token-status":
        tok = load_token()
        if not tok:
            print("No token. Run auth-url then auth-code."); return
        left = tok.get("expires_at", 0) - time.time()
        print(f"Token file: {token_file()}  access token: {'valid for %d min' % (left // 60) if left > 0 else 'expired (auto-refreshes)'}"
              f"  refresh token: {'present' if tok.get('refresh_token') else 'MISSING'}"); return
    if a.cmd == "raw":
        sys.stdout.write(fetch_xml(a.resource).decode()); return
    if a.fixture:
        with open(a.fixture, "rb") as f:
            data = f.read()
    else:
        data = fetch_xml(resource(a.cmd, a))
    out = PARSERS[a.cmd](parse_xml(data))
    if a.json:
        print(json.dumps(out, indent=1))
    else:
        show(a.cmd, out)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as ex:
        hint = {401: "token expired or revoked: run token-status / auth-url again", 403: "no access to that league (is it the user's?)",
                400: "bad resource or key", 999: "rate limited: wait and retry"}.get(ex.code, "")
        sys.exit(f"HTTP {ex.code} from Yahoo {ex.url.split('?')[0]} {hint}")
    except urllib.error.URLError as ex:
        sys.exit(f"Network error: {ex.reason}")
