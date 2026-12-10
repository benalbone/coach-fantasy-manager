#!/usr/bin/env python3
"""Public (no-login) ESPN data helper for the fantasy football manager skill.

Usage:
  fantasy_data.py consensus "Name|Name" [--week N] [--scoring ppr|half|std] [--sleeper-league ID]
                   or --pos WR --top 24     per-source projections + FantasyPros ECR, average, spread, flags
  fantasy_data.py kickoffs [--week N] [--tz Europe/London]   NFL games with kickoff in the user's zone
  fantasy_data.py byes     [--year Y] [--week N]             teams on bye (all weeks, or one week)
  fantasy_data.py players  "Name|Name" [--year Y] [--week N] season/weekly/projection stats
  fantasy_data.py top      POS [--year Y] [--week N] [--n 20]  top rostered players at a position
  fantasy_data.py odds     [--week N] [--tz Zone] [--json]     Vegas spread, total and implied team totals (ESPN odds)
  fantasy_data.py injuries ["Name|Name"] [--team DET] [--pos WR] [--all] [--json]
                                                             injury designations + practice participation (ESPN feed)
No credentials are used or printed. Private league endpoints are NOT touched here.
"""
import argparse, json, os, re, sys, urllib.error, urllib.request, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datetime import datetime
from zoneinfo import ZoneInfo

SITE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
KONA = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{y}/segments/0/leaguedefaults/3"
POS = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "D/ST"}
# Lineup slot ids used by the player filter (differ from position ids)
SLOT_ID = {"QB": 0, "RB": 2, "WR": 4, "TE": 6, "K": 17, "D/ST": 16, "DST": 16, "FLEX": 23}

def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def current_year():
    return get(SITE + "/scoreboard")["season"]["year"]

def current_week():
    return get(SITE + "/scoreboard")["week"]["number"]

def kickoffs(a):
    q = f"?week={a.week}" if a.week else ""
    d = get(SITE + "/scoreboard" + q)
    tz = ZoneInfo(a.tz)
    print(f"Week {d['week']['number']} kickoffs in {a.tz}")
    rows = []
    for e in d["events"]:
        t = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(tz)
        rows.append((t, e["shortName"], e["status"]["type"]["description"], e["id"]))
    for t, n, s, i in sorted(rows):
        print(f"{t:%a %d %b %H:%M}  {n:12} {s:12} event={i}")

def byes(a):
    y = a.year or current_year()
    j = get(f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{y}?view=proTeamSchedules_wl")
    teams = j["settings"]["proTeams"]
    by = {}
    for t in teams:
        if t["id"] == 0:
            continue
        for wk in t.get("byeWeek", []) if isinstance(t.get("byeWeek"), list) else [t.get("byeWeek")]:
            if wk:
                by.setdefault(wk, []).append(t["abbrev"])
    for wk in sorted(by):
        if a.week and wk != a.week:
            continue
        print(f"Week {wk}: {', '.join(sorted(by[wk]))}")

def stats_filter(a, extra):
    w = a.week or current_week()
    y = a.year or current_year()
    f = {"players": {"limit": a.n if hasattr(a, "n") else 50,
                     "filterStatsForTopScoringPeriodIds": {"value": w, "additionalValue": [f"00{y}", f"10{y}", f"11{y}{w}"]},
                     **extra}}
    return y, w, f

def query(y, w, f):
    url = KONA.format(y=y) + f"?view=kona_player_info&scoringPeriodId={w}"
    j = get(url, {"X-Fantasy-Filter": json.dumps(f)})
    return j["players"] if isinstance(j, dict) else j

def show(players, y, w):
    for x in players:
        p = x["player"]
        wk, proj, seas, seas_proj = {}, {}, None, None
        for s in p.get("stats", []):
            if s["seasonId"] != y:
                continue
            tot = round(s.get("appliedTotal", 0), 1)
            if s["statSourceId"] == 0 and s["statSplitTypeId"] == 1: wk[s["scoringPeriodId"]] = tot
            if s["statSourceId"] == 1 and s["statSplitTypeId"] == 1: proj[s["scoringPeriodId"]] = tot
            if s["statSourceId"] == 0 and s["statSplitTypeId"] == 0: seas = (tot, round(s.get("appliedAverage", 0), 2))
            if s["statSourceId"] == 1 and s["statSplitTypeId"] == 0: seas_proj = tot
        l4 = [wk[k] for k in sorted(wk)][-4:]
        l4a = sum(l4) / len(l4) if l4 else 0
        print(f"{p['fullName']:22} {POS.get(p['defaultPositionId'], '?'):4} inj={p.get('injuryStatus')} "
              f"own={p.get('ownership', {}).get('percentOwned', 0):.0f}% season(total,avg)={seas} "
              f"last4avg={l4a:.1f} proj_wk{w}={proj.get(w, 'n/a')} proj_ros={seas_proj}")
        print(f"   weekly actual: { {k: wk[k] for k in sorted(wk)} }")

def players(a):
    """The API has no reliable name filter, so pull the ~1500 most-owned players and match locally."""
    names = [n.strip() for n in a.names.split("|") if n.strip()]
    y, w, f = stats_filter(a, {"sortPercOwned": {"sortPriority": 1, "sortAsc": False}})
    f["players"]["limit"] = 1500
    pool = query(y, w, f)
    out = []
    for n in names:
        exact = [h for h in pool if h["player"]["fullName"].lower() == n.lower()]
        part = [h for h in pool if n.lower() in h["player"]["fullName"].lower()]
        hit = exact or part[:3]
        if not hit:
            print("NOT FOUND:", n); continue
        out.extend(hit)
    show(out, y, w)

def top(a):
    pid = SLOT_ID[a.pos.upper()]
    y, w, f = stats_filter(a, {"filterSlotIds": {"value": [pid]},
                               "sortPercOwned": {"sortPriority": 1, "sortAsc": False}})
    show(query(y, w, f), y, w)


# ---- Vegas lines and injuries (public ESPN, no key) ------------------------------
TEAM_ALIASES = {"WAS": "WSH", "JAC": "JAX", "LA": "LAR", "OAK": "LV", "SD": "LAC", "STL": "LAR"}
LOW_ITT, HIGH_ITT = 19.0, 26.5   # implied team total thresholds for the consensus flags

def team_abbr(t):
    t = (t or "").upper()
    return TEAM_ALIASES.get(t, t)

def implied_totals(scoreboard):
    """Per-team Vegas data from an ESPN scoreboard payload: {abbr: {...}}. Implied total =
    (over/under -/+ spread)/2 for the favourite/underdog. Games without odds are skipped."""
    out = {}
    for e in scoreboard.get("events", []):
        c = (e.get("competitions") or [{}])[0]
        odds = (c.get("odds") or [None])[0]
        teams = {x["homeAway"]: x["team"] for x in c.get("competitors", [])}
        if not odds or odds.get("overUnder") is None or len(teams) < 2:
            continue
        total, spread = float(odds["overUnder"]), abs(float(odds.get("spread") or 0))
        fav_side = None
        for side in ("home", "away"):
            if (odds.get(f"{side}TeamOdds") or {}).get("favorite"):
                fav_side = side
        if fav_side is None and odds.get("details", "").split(" ")[0]:  # e.g. "SF -13.5"
            fav = team_abbr(odds["details"].split(" ")[0])
            fav_side = next((s for s, t in teams.items() if team_abbr(t["abbreviation"]) == fav), None)
        for side, t in teams.items():
            other = teams["away" if side == "home" else "home"]
            is_fav = side == fav_side
            itt = (total + spread) / 2 if is_fav else (total - spread) / 2
            if fav_side is None:
                itt = total / 2
            out[team_abbr(t["abbreviation"])] = {
                "team": team_abbr(t["abbreviation"]), "team_id": str(t.get("id")), "opp": team_abbr(other["abbreviation"]),
                "home": side == "home", "favourite": is_fav, "spread": -spread if is_fav else spread,
                "total": total, "implied": round(itt, 2), "kickoff": e.get("date"), "event": e.get("id"),
                "provider": (odds.get("provider") or {}).get("name")}
    return out

def fetch_odds(week=None):
    return implied_totals(get(SITE + "/scoreboard" + (f"?week={week}" if week else "")))

def odds(a):
    rows = fetch_odds(a.week)
    if a.json:
        print(json.dumps(rows, indent=1)); return
    if not rows:
        print("No odds posted yet for this week (lines usually appear by Sunday night/Monday for the next week)."); return
    tz = ZoneInfo(a.tz)
    print(f"{'Team':5}{'Opp':6}{'Spread':>7}{'O/U':>6}{'Implied':>8}  Kickoff ({a.tz})")
    for r in sorted(rows.values(), key=lambda r: -r["implied"]):
        k = datetime.fromisoformat(r["kickoff"].replace("Z", "+00:00")).astimezone(tz) if r["kickoff"] else None
        flag = " LOW" if r["implied"] < LOW_ITT else (" HIGH" if r["implied"] >= HIGH_ITT else "")
        when = f"{k:%a %d %b %H:%M}" if k else "?"
        print(f"{r['team']:5}{('vs ' if r['home'] else '@ ') + r['opp']:6}{r['spread']:>+7.1f}{r['total']:>6.1f}{r['implied']:>8.2f}  {when}{flag}")

PRACTICE_PATTERNS = [  # order matters: most specific first
    (r"(?:did ?n[o']t|didn't|won't|will not|could not|couldn't|unable to) (?:practice|participate)|\bDNP\b|sat out (?:of )?practice"
     r"|missed practice|held out of practice|absent from practice|non-participant"
     r"|(?:isn't|is not|not|wasn't|won't be|didn't appear to be) (?:participating|practicing)|(?:isn't|not) expected to practice"
     r"|working off to the side|on the side during", "DNP"),
    (r"limited|\bLP\b|partial", "LP"),
    (r"full(?:y)? (?:participant|participation|practice|go)|practiced fully|full practice|\bFP\b|without limitations"
     r"|practiced in full|full session", "FP"),
    (r"(?:is|was) practicing|back at practice|returned to practice|return to practice|on the field (?:for|during)", "IN"),  # present, level unknown
]
PRACTICE_CONTEXT = re.compile(r"practic|injury report|participant|participate|session|\bDNP\b", re.I)
DAYS_RE = r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"

def practice_from_text(text):
    """('DNP'|'LP'|'FP'|None, day or None) from a practice-report blurb."""
    t = (text or "").replace("\u2019", "'")
    if re.search(r"practice window", t, re.I) and not re.search(r"(?:limited|full|did not|didn't|not) (?:practice|participa)", t, re.I):
        return None, None  # IR practice-window news, not a participation report
    if not PRACTICE_CONTEXT.search(t):
        return None, None
    for pat, tag in PRACTICE_PATTERNS:
        if re.search(pat, t, re.I):
            d = re.search(DAYS_RE, t)
            return tag, (d.group(1)[:3] if d else None)
    return None, None

def athlete_id(ath):
    for l in [ath.get("headshot") or {}] + (ath.get("links") or []):
        m = re.search(r"/(?:id/|players/full/)(\d+)", l.get("href", ""))
        if m:
            return m.group(1)
    return None

def parse_injuries(feed):
    """Flatten ESPN's league-wide injuries payload into rows keyed for joining."""
    rows = []
    for team in feed.get("injuries", []):
        for i in team.get("injuries", []):
            ath = i.get("athlete") or {}
            det = i.get("details") or {}
            prac, day = practice_from_text(i.get("shortComment"))
            rows.append({"name": ath.get("displayName"), "espn_id": athlete_id(ath),
                         "pos": (ath.get("position") or {}).get("abbreviation"),
                         "team": team_abbr((ath.get("team") or {}).get("abbreviation")),
                         "status": i.get("status"), "fantasy_status": (det.get("fantasyStatus") or {}).get("abbreviation"),
                         "body": det.get("type"), "return": det.get("returnDate"), "date": i.get("date"),
                         "practice": prac, "practice_day": day, "note": i.get("shortComment")})
    return rows

def fetch_injuries():
    return parse_injuries(get(SITE + "/injuries"))

FANTASY_POS = {"QB", "RB", "WR", "TE", "PK", "K", "FB"}

def injuries(a):
    rows = fetch_injuries()
    names = [norm(n) for n in (a.names or "").split("|") if n.strip()]
    if names:
        rows = [r for r in rows if any(n in norm(r["name"] or "") for n in names)]
    else:
        rows = [r for r in rows if r["pos"] in FANTASY_POS and (a.all or r["status"] != "Active")]
    if a.team:
        rows = [r for r in rows if r["team"] == team_abbr(a.team)]
    if a.pos:
        rows = [r for r in rows if r["pos"] == a.pos.upper().replace("K", "PK") or r["pos"] == a.pos.upper()]
    if a.json:
        print(json.dumps(rows, indent=1)); return
    print(f"{'Player':24}{'Pos':4}{'Team':5}{'Status':16}{'Practice':10}{'Body':12}Note")
    for r in sorted(rows, key=lambda r: (r["team"] or "", r["name"] or "")):
        pr = f"{r['practice']}({r['practice_day']})" if r["practice"] and r["practice_day"] else (r["practice"] or "-")
        print(f"{(r['name'] or '')[:23]:24}{r['pos'] or '':4}{r['team'] or '':5}{r['status'] or '':16}{pr:10}{(r['body'] or '')[:11]:12}"
              f"{(r['note'] or '')[:90]}")

# ---- consensus -----------------------------------------------------------------
import re, statistics

FP_PAGE = {"QB": "qb.php", "K": "k.php", "D/ST": "dst.php", "DST": "dst.php"}
FP_PREFIX = {"ppr": "ppr-", "half": "half-point-ppr-", "std": ""}
ESPN_REC_PTS = 1.0  # leaguedefaults projections are full PPR
REC_PTS = {"ppr": 1.0, "half": 0.5, "std": 0.0}

def norm(n):
    n = re.sub(r"[^a-z ]", "", n.lower().replace("-", " "))
    return " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv", "v"))

def key_for(name, pos=None):
    """Join key across sources. Defences differ ('Vikings D/ST' / 'Minnesota Vikings'), so key them by nickname."""
    n = norm(name.replace("D/ST", " dst"))
    if pos in ("D/ST", "DEF") or n.endswith(" dst"):
        return n.replace(" dst", "").split()[-1] + " dst"
    return n

def espn_week_pool(y, w):
    """ESPN projected points for week w. The projection only comes back when the week is requested via
    filterStatsForTopScoringPeriodIds.additionalValue '11<year><week>' (or filterStatsForCurrentSeasonScoringPeriodId)."""
    f = {"players": {"limit": 1500, "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
                     "filterStatsForCurrentSeasonScoringPeriodId": {"value": [w]}}}
    out = {}
    for x in query(y, w, f):
        p = x["player"]
        for s in p.get("stats", []):
            if s["statSourceId"] == 1 and s["statSplitTypeId"] == 1 and s["scoringPeriodId"] == w and s["seasonId"] == y:
                out[key_for(p["fullName"], POS.get(p["defaultPositionId"]))] = {"name": p["fullName"], "pos": POS.get(p["defaultPositionId"], "?"),
                                            "ppr": s["appliedTotal"], "rec": (s.get("stats") or {}).get("53", 0.0),
                                            "inj": p.get("injuryStatus"), "espn_id": str(p.get("id")),
                                            "team_id": str(p.get("proTeamId"))}
    return out

def sleeper_week_pool(y, w, scoring, league_scoring):
    import sleeper_data as sd
    out = {}
    for r in sd.fetch_projections(w, y):
        p = r.get("player") or {}
        pts = sd.proj_points(r.get("stats") or {}, scoring, league_scoring)
        if pts is None:
            continue
        pos = p.get("position")
        name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        out[key_for(name, pos)] = {"name": name, "pos": "D/ST" if pos == "DEF" else pos, "pts": pts, "team": r.get("team")}
    return out

def fp_ecr(pos, scoring, w):
    page = FP_PAGE.get(pos) or f"{FP_PREFIX[scoring]}{pos.lower()}.php"
    url = f"https://www.fantasypros.com/nfl/rankings/{page}?week={w}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    i = html.find("ecrData = ")
    if i < 0:
        return {}
    d, _ = json.JSONDecoder().raw_decode(html[i + len("ecrData = "):])
    return {key_for(p["player_name"], pos): {"rank": p["rank_ecr"], "ave": float(p["rank_ave"]), "std": float(p["rank_std"]),
                                     "pos_rank": p.get("pos_rank"), "experts": d.get("total_experts")}
            for p in d["players"]}

def consensus_flags(r):
    """Risk flags for one consensus row (pure; unit-tested)."""
    fl = []
    if r.get("spread") is not None and r.get("avg") and r["spread"] >= max(3.0, 0.25 * r["avg"]):
        fl.append("PROJ-DISAGREE")
    if r.get("ecr") and r["ecr"]["std"] >= 5:
        fl.append("ECR-DISAGREE")
    if r.get("proj_rank") and r.get("ecr_rank") and abs(r["proj_rank"] - r["ecr_rank"]) >= 2:
        fl.append("RANK-MISMATCH")
    i = r.get("injury") or {}
    status = i.get("status") if i.get("status") not in (None, "Active") else None
    if status:
        fl.append("INJ:" + {"Questionable": "Q", "Doubtful": "D", "Out": "O", "Injured Reserve": "IR"}.get(status, status))
    elif r.get("inj") not in (None, "ACTIVE", "NORMAL"):
        short = {"QUESTIONABLE": "Q", "DOUBTFUL": "D", "OUT": "O", "INJURY_RESERVE": "IR", "SUSPENSION": "SSPD"}
        fl.append("INJ:" + short.get(r["inj"], r["inj"]))
    if i.get("practice") in ("DNP", "LP"):
        fl.append(f"PRAC:{i['practice']}" + (f"({i['practice_day']})" if i.get("practice_day") else ""))
    v, ov = r.get("vegas"), r.get("opp_vegas")
    if r.get("pos") == "D/ST" and ov:  # a defence wants the OPPONENT's total to be low
        if ov["implied"] < LOW_ITT:
            fl.append(f"OPP-LOW-TOTAL:{ov['implied']:.1f}")
        elif ov["implied"] >= HIGH_ITT:
            fl.append(f"OPP-HIGH-TOTAL:{ov['implied']:.1f}")
    elif v:
        if v["implied"] < LOW_ITT:
            fl.append(f"LOW-TOTAL:{v['implied']:.1f}")
        elif v["implied"] >= HIGH_ITT:
            fl.append(f"HIGH-TOTAL:{v['implied']:.1f}")
        if abs(v["spread"]) >= 10:
            fl.append("BLOWOUT-RISK" if v["spread"] > 0 else "BIG-FAV")
    return fl

def consensus(a):
    y, w = (a.year or current_year()), (a.week or current_week())
    league_scoring = None
    if a.sleeper_league:
        import sleeper_data as sd
        league_scoring = sd.get(f"{sd.API}/league/{a.sleeper_league}")["scoring_settings"]
    rec_pts = league_scoring.get("rec", 0.0) if league_scoring else REC_PTS[a.scoring]
    espn = espn_week_pool(y, w)
    slp = sleeper_week_pool(y, w, a.scoring, league_scoring)
    if a.names:
        wanted = [n.strip() for n in a.names.split("|") if n.strip()]
    else:
        top = sorted((v for v in slp.values() if v["pos"] == a.pos.upper()), key=lambda v: -v["pts"])[:a.top]
        wanted = [v["name"] for v in top]
    rows = []
    for n in wanted:
        k = key_for(n)
        if k not in espn and k not in slp:  # fall back to a unique partial match
            cand = [x for x in list(espn) + list(slp) if k in x]
            k = cand[0] if cand else k
        e, s = espn.get(k), slp.get(k)
        if not e and not s:
            print("NOT FOUND:", n); continue
        pos = (e or s)["pos"]
        ep = None
        if e:
            ep = e["ppr"] - e["rec"] * (ESPN_REC_PTS - rec_pts)
        rows.append({"name": (e or s)["name"], "pos": pos, "k": k, "espn": ep, "sleeper": s["pts"] if s else None,
                     "inj": e["inj"] if e else None, "espn_id": e["espn_id"] if e else None,
                     "team_id": e["team_id"] if e else None, "team": team_abbr(s["team"]) if s and s.get("team") else None})
    ecr = {}
    for pos in {r["pos"] for r in rows}:
        try:
            ecr[pos] = fp_ecr(pos, a.scoring, w)
        except Exception as ex:
            print(f"(FantasyPros ECR unavailable for {pos}: {ex}; use web search for expert consensus)", file=sys.stderr)
            ecr[pos] = {}
    for r in rows:
        vals = [v for v in (r["espn"], r["sleeper"]) if v is not None]
        r["avg"] = sum(vals) / len(vals) if vals else None
        r["spread"] = (max(vals) - min(vals)) if len(vals) > 1 else None
        r["ecr"] = ecr.get(r["pos"], {}).get(r["k"])
    for pos in {r["pos"] for r in rows}:  # ranks are within position, so FLEX comparisons use the Avg column
        grp = [r for r in rows if r["pos"] == pos]
        for i, r in enumerate(sorted([r for r in grp if r["avg"] is not None], key=lambda r: -r["avg"]), 1): r["proj_rank"] = i
        for i, r in enumerate(sorted([r for r in grp if r["ecr"]], key=lambda r: r["ecr"]["ave"]), 1): r["ecr_rank"] = i
    vegas, inj = {}, {}
    try:
        vegas = fetch_odds(w)
    except Exception as ex:
        print(f"(Vegas lines unavailable: {ex})", file=sys.stderr)
    try:
        for i in fetch_injuries():
            inj[i["espn_id"]] = inj[key_for(i["name"] or "")] = i
    except Exception as ex:
        print(f"(ESPN injury feed unavailable: {ex})", file=sys.stderr)
    by_team_id = {v["team_id"]: v for v in vegas.values()}
    for r in rows:
        r["vegas"] = vegas.get(r["team"]) or by_team_id.get(r["team_id"])
        r["opp_vegas"] = vegas.get(r["vegas"]["opp"]) if r["vegas"] else None
        r["injury"] = inj.get(r["espn_id"]) or inj.get(r["k"])
        r["flags"] = consensus_flags(r)
    if a.json:
        print(json.dumps(rows, default=str, indent=1)); return
    fmt = {"ppr": "PPR", "half": "half PPR", "std": "standard"}[a.scoring]
    src = f"Sleeper league {a.sleeper_league} scoring (ESPN column adjusted for reception points only)" if league_scoring else fmt
    print(f"Consensus, {y} week {w}, {src}  (projections in points; ECR = FantasyPros expert consensus rank at position)")
    print(f"{'Player':22}{'Pos':5}{'ESPN':>6}{'Sleeper':>8}{'Avg':>6}{'Spread':>7}{'ITT':>6}  {'ECR (avg±sd)':<17}{'Rk(proj/ecr)':<13}Flags")
    for r in sorted(rows, key=lambda r: (-(r["avg"] or 0))):
        f1 = lambda v: f"{v:.1f}" if v is not None else "n/a"
        e = r["ecr"]
        ecr_s = f"{e['pos_rank']} ({e['ave']:.1f}±{e['std']:.1f})" if e else "n/a"
        itt = f1(r["vegas"]["implied"]) if r.get("vegas") else "n/a"
        print(f"{r['name']:22}{r['pos']:5}{f1(r['espn']):>6}{f1(r['sleeper']):>8}{f1(r['avg']):>6}{f1(r['spread']):>7}{itt:>6}  "
              f"{ecr_s:<17}{str(r.get('proj_rank', '-')) + '/' + str(r.get('ecr_rank', '-')):<13}{' '.join(r['flags'])}")
    print("Flags: PROJ-DISAGREE = sources differ by >=3 pts or >=25%; ECR-DISAGREE = experts' rank sd >=5; "
          "RANK-MISMATCH = projection order and ECR order differ by >=2 places within the same position in this list; "
          f"INJ = ESPN designation; PRAC = latest practice report (DNP/LP); LOW/HIGH-TOTAL = Vegas implied team total "
          f"<{LOW_ITT:g} or >={HIGH_ITT:g} (for D/ST: OPP-LOW/HIGH-TOTAL, the opponent's total); BLOWOUT-RISK/BIG-FAV = spread >=10 (game script). ITT = implied team total.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("consensus")
    c.add_argument("names", nargs="?"); c.add_argument("--year", type=int); c.add_argument("--week", type=int)
    c.add_argument("--scoring", choices=["ppr", "half", "std"], default="ppr")
    c.add_argument("--sleeper-league"); c.add_argument("--pos"); c.add_argument("--top", type=int, default=20)
    c.add_argument("--json", action="store_true")
    o = sub.add_parser("odds"); o.add_argument("--week", type=int); o.add_argument("--tz", default="Europe/London"); o.add_argument("--json", action="store_true")
    i = sub.add_parser("injuries"); i.add_argument("names", nargs="?"); i.add_argument("--team"); i.add_argument("--pos")
    i.add_argument("--all", action="store_true", help="include Active (cleared) entries"); i.add_argument("--json", action="store_true")
    for name in ("kickoffs", "byes", "players", "top"):
        s = sub.add_parser(name)
        s.add_argument("--year", type=int); s.add_argument("--week", type=int)
        if name == "kickoffs": s.add_argument("--tz", default="Europe/London")
        if name == "players": s.add_argument("names")
        if name == "top": s.add_argument("pos"); s.add_argument("--n", type=int, default=20)
    a = ap.parse_args()
    try:
        {"kickoffs": kickoffs, "byes": byes, "players": players, "top": top, "consensus": consensus,
         "odds": odds, "injuries": injuries}[a.cmd](a)
    except urllib.error.HTTPError as ex:
        sys.exit(f"HTTP {ex.code} from {ex.url.split('?')[0]} (not found, private, or rate limited)")
    except urllib.error.URLError as ex:
        sys.exit(f"Network error: {ex.reason}")
