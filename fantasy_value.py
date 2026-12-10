#!/usr/bin/env python3
"""Value engine for the fantasy football manager skill: rest-of-season trade value chart, trade evaluation
(both sides, roster fit and replacement level), keeper value, dynasty values and rookie-pick values.
Public data only (Sleeper projections, FantasyPros ECR); no login, read-only.

Usage:
  fantasy_value.py tradevalue [--pos RB] [--top 40]                      ROS trade value chart
  fantasy_value.py tradevalue --give "A|B" --get "C" [--mine "my roster"] [--theirs "their roster"]
                              [--sleeper-league ID --my-roster N --their-roster M]
                                                                         evaluate a trade for both teams
  fantasy_value.py keeper "Name:cost_round|Name:cost_round" [--keepers 2] [--adp-source sleeper|ecr|dynasty]
  fantasy_value.py dynasty ["Name|Name"] [--pos WR] [--top 40] [--window win-now|balanced|rebuild]
  fantasy_value.py pickvalue "2027 1.03|2027 2.10|2028 1st"               rookie pick values on the dynasty scale
Common options: --scoring ppr|half|std, --sleeper-league ID (exact league scoring and slots), --teams 12,
  --slots "QB:1,RB:2,WR:2,TE:1,FLEX:1,K:1,DST:1", --roster-size 16, --from-week N, --to-week 17, --json.
Flex slot names: FLEX (RB/WR/TE), WRRB (RB/WR), WRTE (WR/TE), SUPERFLEX (QB/RB/WR/TE).
"""
import argparse, json, math, os, re, sys, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

POSITIONS = ("QB", "RB", "WR", "TE", "K", "DST")
FLEX_ELIGIBLE = {"FLEX": ("RB", "WR", "TE"), "WRRB": ("RB", "WR"), "WRTE": ("WR", "TE"), "SUPERFLEX": ("QB", "RB", "WR", "TE")}
DEFAULT_SLOTS = "QB:1,RB:2,WR:2,TE:1,FLEX:1,K:1,DST:1"
SLEEPER_SLOT_MAP = {"QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE", "K": "K", "DEF": "DST", "FLEX": "FLEX",
                    "WRRB_FLEX": "WRRB", "REC_FLEX": "WRTE", "SUPER_FLEX": "SUPERFLEX"}
BENCH_WEIGHT = 0.15      # share of a bench player's value over replacement that counts (bye/injury insurance)
FAIR_BAND = 0.15         # trade points within 15% of each other look fair to a reasonable manager
STUD_EXP = 1.25          # trade points = value^1.25 (scaled): one star is worth more than two half-stars
PLAYOFF_WEIGHT = 1.0     # optional extra weight on fantasy-playoff weeks (set with --playoff-weight)


# ---- names ------------------------------------------------------------------------------------
def norm(n):
    n = re.sub(r"[^a-z ]", "", (n or "").lower().replace("-", " ").replace(".", ""))
    return " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv", "v"))


def key_for(name, pos=None):
    n = norm((name or "").replace("D/ST", " dst").replace("DST", " dst"))
    if pos in ("DST", "D/ST", "DEF") or n.endswith(" dst"):
        return n.replace(" dst", "").split()[-1] + " dst" if n.replace(" dst", "").split() else n
    return n


def find(pool, name):
    """Exact key, then unique-ish partial match. Returns the player dict or None."""
    k = key_for(name)
    if k in pool:
        return pool[k]
    hits = [v for kk, v in pool.items() if k and k in kk]
    return max(hits, key=lambda v: v["pts"]) if hits else None


# ---- league shape -----------------------------------------------------------------------------
def parse_slots(s):
    out = {}
    for part in (s or DEFAULT_SLOTS).split(","):
        if not part.strip():
            continue
        pos, _, n = part.partition(":")
        pos = pos.strip().upper().replace("D/ST", "DST").replace("DEF", "DST").replace("SFLEX", "SUPERFLEX").replace("SUPER_FLEX", "SUPERFLEX")
        out[pos] = out.get(pos, 0) + int(n or 1)
    return out


def sleeper_shape(league):
    """(slots dict, teams, roster size, scoring settings) from a Sleeper league payload."""
    slots, bench = {}, 0
    for p in league.get("roster_positions", []):
        if p == "BN":
            bench += 1
        elif p in SLEEPER_SLOT_MAP:
            k = SLEEPER_SLOT_MAP[p]
            slots[k] = slots.get(k, 0) + 1
    return slots, league.get("total_rosters", 12), sum(slots.values()) + bench, league.get("scoring_settings")


def starters_per_position(slots, teams, pool_by_pos):
    """League-wide number of starters at each position, allocating flex slots greedily to the best remaining
    eligible players (so flex demand lands where the points are). pool_by_pos: {pos: [pts sorted desc]}."""
    n = {p: slots.get(p, 0) * teams for p in POSITIONS}
    for flex, elig in FLEX_ELIGIBLE.items():
        for _ in range(slots.get(flex, 0) * teams):
            best = max(elig, key=lambda p: (pool_by_pos.get(p) or [0] * (n[p] + 1) + [0])[n[p]] if n[p] < len(pool_by_pos.get(p) or []) else -1)
            n[best] += 1
    return n


def replacement_levels(pool, slots, teams):
    """Replacement points per position = average of the 3 players just below the last league starter."""
    by = {p: sorted((v["pts"] for v in pool.values() if v["pos"] == p), reverse=True) for p in POSITIONS}
    n = starters_per_position(slots, teams, by)
    rep = {}
    for p in POSITIONS:
        xs = by.get(p) or []
        window = xs[n[p]:n[p] + 3]
        rep[p] = sum(window) / len(window) if window else (xs[-1] if xs else 0.0)
    return rep, n


def value_chart(pool, slots, teams):
    """Adds vorp, value (0-100, top player = 100) and pos_rank to every pool entry; returns sorted list."""
    rep, _ = replacement_levels(pool, slots, teams)
    rows = list(pool.values())
    for r in rows:
        r["vorp"] = round(r["pts"] - rep.get(r["pos"], 0.0), 2)
    top = max((r["vorp"] for r in rows), default=1.0) or 1.0
    for p in POSITIONS:
        for i, r in enumerate(sorted((r for r in rows if r["pos"] == p), key=lambda r: -r["pts"]), 1):
            r["pos_rank"] = f"{p}{i}"
    for r in rows:
        r["value"] = round(max(r["vorp"], 0.0) / top * 100, 1)
    return sorted(rows, key=lambda r: -r["vorp"]), rep


# ---- lineup / roster fit ---------------------------------------------------------------------
def best_lineup(players, slots):
    """Greedy optimal lineup on ROS points: dedicated slots first, then the most restrictive flex first."""
    left = sorted(players, key=lambda r: -r["pts"])
    starters = []
    for pos in POSITIONS:
        for _ in range(slots.get(pos, 0)):
            pick = next((r for r in left if r["pos"] == pos), None)
            if pick:
                starters.append((pos, pick)); left.remove(pick)
            else:
                starters.append((pos, None))
    for flex in sorted((f for f in FLEX_ELIGIBLE if slots.get(f)), key=lambda f: len(FLEX_ELIGIBLE[f])):
        for _ in range(slots[flex]):
            pick = next((r for r in left if r["pos"] in FLEX_ELIGIBLE[flex]), None)
            if pick:
                starters.append((flex, pick)); left.remove(pick)
            else:
                starters.append((flex, None))
    return starters, left


def slot_replacement(slot, rep):
    elig = FLEX_ELIGIBLE.get(slot, (slot,))
    return max(rep.get(p, 0.0) for p in elig)


def team_strength(players, slots, rep, roster_size=None):
    """Starter points (empty slots filled at replacement level from waivers) + BENCH_WEIGHT x bench value over
    replacement. If the roster is over the limit, the lowest-value bench players are cut first."""
    starters, bench = best_lineup(players, slots)
    cut = []
    if roster_size:
        bench = sorted(bench, key=lambda r: -(r["pts"] - rep.get(r["pos"], 0)))
        filled = sum(1 for _, r in starters if r)
        while filled + len(bench) > roster_size and bench:
            cut.append(bench.pop())
    pts = sum((r["pts"] if r else slot_replacement(s, rep)) for s, r in starters)
    depth = sum(max(r["pts"] - rep.get(r["pos"], 0), 0) for r in bench) * BENCH_WEIGHT
    return {"total": round(pts + depth, 1), "starters_pts": round(pts, 1), "depth": round(depth, 1),
            "lineup": [(s, r["name"] if r else "(waiver replacement)") for s, r in starters],
            "bench": [r["name"] for r in bench], "cut": [r["name"] for r in cut]}


def resolve(pool, names):
    found, missing = [], []
    for n in names:
        p = find(pool, n)
        (found if p else missing).append(p or n)
    return found, missing


def evaluate_trade(pool, slots, teams, give, get, mine=None, theirs=None, roster_size=None):
    """Both sides of a trade. give/get/mine/theirs are name lists. Without rosters, only chart values are compared."""
    chart, rep = value_chart(pool, slots, teams)
    g, miss_g = resolve(pool, give)
    r_, miss_r = resolve(pool, get)
    out = {"give": [_brief(p) for p in g], "get": [_brief(p) for p in r_], "missing": miss_g + miss_r,
           "replacement": {k: round(v, 1) for k, v in rep.items()}}
    out["chart_give"] = round(sum(trade_points(p["value"]) for p in g), 1)
    out["chart_get"] = round(sum(trade_points(p["value"]) for p in r_), 1)
    hi = max(out["chart_give"], out["chart_get"], 1e-9)
    out["chart_gap_pct"] = round(abs(out["chart_give"] - out["chart_get"]) / hi * 100, 1)
    out["looks_fair"] = out["chart_gap_pct"] <= FAIR_BAND * 100
    for side, roster, minus, plus in (("us", mine, g, r_), ("them", theirs, r_, g)):
        if not roster:
            continue
        players, miss = resolve(pool, roster)
        absent = [p["name"] for p in minus if p not in players]
        if absent:
            out.setdefault("warnings", []).append(f"{', '.join(absent)} not on {'our' if side == 'us' else 'their'} roster")
        out["missing"] += [m for m in miss if m not in out["missing"]]
        keys = {id(p) for p in minus}
        before = team_strength(players, slots, rep, roster_size)
        after_players = [p for p in players if id(p) not in keys] + [p for p in plus if p not in players]
        after = team_strength(after_players, slots, rep, roster_size)
        out[side] = {"before": before["total"], "after": after["total"], "delta": round(after["total"] - before["total"], 1),
                     "lineup_after": after["lineup"], "cut_after": after["cut"], "starters_delta":
                     round(after["starters_pts"] - before["starters_pts"], 1)}
    out["verdict"] = ("CHECK ROSTERS FIRST (see warnings). " if out.get("warnings") else "") + verdict(out)
    return out


def trade_points(value):
    """Consolidation-aware trade points from a 0-100 chart value (100 stays 100, 50 -> 42, 25 -> 18)."""
    return 100.0 * (max(value, 0.0) / 100.0) ** STUD_EXP


def verdict(o):
    us, them = o.get("us"), o.get("them")
    if us:
        win = us["delta"] > 0
        msg = f"We {'gain' if win else 'lose'} {abs(us['delta']):.1f} ROS lineup points"
    else:
        win = o["chart_get"] > o["chart_give"]
        msg = f"Chart value {'favours' if win else 'does not favour'} us ({o['chart_get']} in vs {o['chart_give']} out)"
    if them:
        msg += f"; they {'gain' if them['delta'] > 0 else 'lose'} {abs(them['delta']):.1f}"
    msg += "; looks fair" if o["looks_fair"] else f"; lopsided by {o['chart_gap_pct']}% on the chart"
    accept = (them["delta"] > 0) if them else o["looks_fair"]
    if win and accept:
        msg += ". PROPOSE: helps us and plausibly them."
    elif win:
        msg += ". Helps us but they are unlikely to accept: sweeten or find a better fit."
    else:
        msg += ". DECLINE / don't send."
    return msg


def _brief(p):
    return {k: p.get(k) for k in ("name", "pos", "team", "pts", "vorp", "value", "pos_rank", "ecr_pos_rank", "age")}


# ---- data (public) ----------------------------------------------------------------------------
def http_json(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def fp_ecr(page):
    """FantasyPros rankings page -> ecrData players (public HTML with embedded JSON)."""
    req = urllib.request.Request(f"https://www.fantasypros.com/nfl/rankings/{page}", headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    i = html.find("ecrData = ")
    if i < 0:
        return []
    d, _ = json.JSONDecoder().raw_decode(html[i + len("ecrData = "):])
    return d.get("players", [])


FP_PREFIX = {"ppr": "ppr-", "half": "half-point-ppr-", "std": ""}


def fp_ros_page(pos, scoring):
    pos = pos.lower().replace("dst", "dst")
    return f"ros-{pos}.php" if pos in ("qb", "k", "dst") else f"ros-{FP_PREFIX[scoring]}{pos}.php"


def fp_draft_page(scoring):
    return {"ppr": "ppr-cheatsheets.php", "half": "half-point-ppr-cheatsheets.php", "std": "consensus-cheatsheets.php"}[scoring]


def sleeper_pts(stats, scoring, league_scoring):
    import sleeper_data as sd
    return sd.proj_points(stats or {}, scoring, league_scoring)


def ros_pool(scoring="ppr", from_week=None, to_week=17, league_scoring=None, season=None, playoff_weeks=(), playoff_weight=1.0,
             use_ecr=True):
    """Rest-of-season points per player: Sleeper weekly projections summed over [from_week, to_week]
    (playoff weeks optionally up-weighted), blended 50/50 with the points implied by FantasyPros ROS ECR
    (ECR rank k at a position -> the k-th best Sleeper ROS total there). Preseason (week<=1) uses season projections."""
    import sleeper_data as sd
    st = sd.state()
    season = season or st["league_season"]
    week = from_week or max(st.get("week") or 1, 1)
    pool = {}
    if week <= 1 and st.get("season_type") != "regular":
        rows = http_json(f"https://api.sleeper.com/projections/nfl/{season}?season_type=regular&" +
                         "&".join(f"position[]={p}" for p in ("QB", "RB", "WR", "TE", "K", "DEF")))
        _add_rows(pool, rows, scoring, league_scoring, 1.0)
    else:
        for w in range(week, to_week + 1):
            wt = playoff_weight if w in playoff_weeks else 1.0
            _add_rows(pool, sd.fetch_projections(w, season), scoring, league_scoring, wt)
    for v in pool.values():
        v["sleeper_pts"] = round(v["pts"], 1)
    if use_ecr:
        blend_ecr(pool, scoring, lambda pos: fp_ros_page(pos, scoring))
    return pool


def _add_rows(pool, rows, scoring, league_scoring, weight):
    for r in rows or []:
        p = r.get("player") or {}
        pos = "DST" if p.get("position") == "DEF" else p.get("position")
        if pos not in POSITIONS:
            continue
        pts = sleeper_pts(r.get("stats"), scoring, league_scoring) or 0.0
        name = (f"{p.get('last_name')} D/ST" if pos == "DST" else f"{p.get('first_name', '')} {p.get('last_name', '')}").strip()
        k = key_for(name, pos)
        e = pool.setdefault(k, {"name": name, "pos": pos, "team": r.get("team"), "pts": 0.0, "id": r.get("player_id"),
                                "adp": None, "weeks": 0})
        e["pts"] += pts * weight
        e["weeks"] += 1 if pts else 0
        st = r.get("stats") or {}
        adp_key = {"ppr": "adp_ppr", "half": "adp_half_ppr", "std": "adp_std"}[scoring]
        if st.get(adp_key) and st[adp_key] < 999:
            e["adp"] = st[adp_key]
        if st.get("adp_dynasty_ppr") and st["adp_dynasty_ppr"] < 999:
            e["adp_dynasty"] = st["adp_dynasty_ppr"]


def blend_ecr(pool, scoring, page_for):
    for pos in POSITIONS:
        try:
            ecr = fp_ecr(page_for(pos))
        except Exception as ex:
            print(f"(FantasyPros ECR unavailable for {pos}: {ex})", file=sys.stderr)
            continue
        curve = sorted((v["pts"] for v in pool.values() if v["pos"] == pos), reverse=True)
        for e in ecr:
            k = key_for(e["player_name"], pos)
            if k not in pool or not curve:
                continue
            rank = int(re.sub(r"\D", "", e.get("pos_rank") or "") or e["rank_ecr"])
            implied = curve[min(rank, len(curve)) - 1]
            v = pool[k]
            v["ecr_pos_rank"], v["ecr_std"] = e.get("pos_rank"), float(e.get("rank_std") or 0)
            v["ecr_pts"] = round(implied, 1)
            v["pts"] = round((v["sleeper_pts"] + implied) / 2, 1)
            if e.get("player_age"):
                v["age"] = int(e["player_age"])


# ---- keeper -----------------------------------------------------------------------------------
def rank_value(rank, scale=40.0):
    """Value of an overall rank / pick on a 0-100 scale (exponential decay; rank 1 = 100)."""
    return 100.0 * math.exp(-(max(rank, 1) - 1) / scale)


def keeper_value(adp, cost_round, teams):
    """Keeper surplus. adp = expected overall pick if not kept; cost_round = round you give up.
    Returns (adp_round, surplus_rounds, value_points). Positive = keeping beats re-drafting."""
    adp_round = math.ceil(adp / teams)
    cost_pick = (cost_round - 1) * teams + (teams + 1) / 2
    scale = 40.0 * teams / 12
    return adp_round, cost_round - adp_round, round(rank_value(adp, scale) - rank_value(cost_pick, scale), 1)


def parse_keepers(s):
    out = []
    for part in s.split("|"):
        bits = [b.strip() for b in part.split(":")]
        if len(bits) < 2 or not bits[0]:
            continue
        out.append({"name": bits[0], "cost_round": int(bits[1]), "adp": float(bits[2]) if len(bits) > 2 and bits[2] else None})
    return out


# ---- dynasty ----------------------------------------------------------------------------------
AGE_CURVE = {  # share of peak production expected at each age (heuristic; RBs fall off fastest)
    "RB": {21: .85, 22: .95, 23: 1, 24: 1, 25: .97, 26: .9, 27: .8, 28: .68, 29: .55, 30: .42, 31: .3, 32: .2},
    "WR": {21: .75, 22: .85, 23: .93, 24: .98, 25: 1, 26: 1, 27: 1, 28: .96, 29: .9, 30: .82, 31: .72, 32: .6, 33: .48, 34: .36},
    "TE": {21: .5, 22: .6, 23: .75, 24: .87, 25: .95, 26: 1, 27: 1, 28: 1, 29: .96, 30: .9, 31: .8, 32: .68, 33: .55, 34: .42},
    "QB": {21: .7, 22: .8, 23: .88, 24: .94, 25: .98, 26: 1, 27: 1, 28: 1, 29: 1, 30: 1, 31: 1, 32: 1, 33: .96, 34: .92,
           35: .86, 36: .78, 37: .68, 38: .58, 39: .5, 40: .4},
}
WINDOWS = {"win-now": (1, 0.6), "balanced": (3, 0.85), "rebuild": (5, 0.95)}  # (horizon years, yearly discount)


def age_factor(pos, age):
    c = AGE_CURVE.get(pos)
    if not c or age is None:
        return 1.0
    lo, hi = min(c), max(c)
    return c[min(max(age, lo), hi)] if age <= hi else max(c[hi] - 0.1 * (age - hi), 0.05)


def dynasty_multiplier(pos, age, window="balanced"):
    """Multi-year value multiplier vs. this season alone: sum_y discount^y * curve(age+y)/curve(age)."""
    years, disc = WINDOWS[window]
    base = age_factor(pos, age) or 1.0
    return round(sum((disc ** y) * age_factor(pos, None if age is None else age + y) / base for y in range(years)), 3)


def window_tilt(pos, age, window):
    """How much more (or less) a player is worth to a team in `window` than to a balanced team, relative to a
    peak-age player at the same position (peak-age players = 1.0). Win-now favours vets, rebuild favours youth."""
    c = AGE_CURVE.get(pos)
    if not c or age is None or window == "balanced":
        return 1.0
    peak = min(k for k, v in c.items() if v >= 1)
    w = dynasty_multiplier(pos, age, window) / dynasty_multiplier(pos, peak, window)
    b = dynasty_multiplier(pos, age, "balanced") / dynasty_multiplier(pos, peak, "balanced")
    return round(w / b, 3)


def rookie_pick_rank(rnd, slot, teams=12):
    """Equivalent dynasty overall rank of a rookie pick (heuristic: 1.01 ~ rank 15, each later pick ~4.5 ranks)."""
    p = (rnd - 1) * teams + slot
    return 15 + 4.5 * (p - 1) * 12 / teams


def pick_value(spec, teams=12, this_year=None, scale=40.0):
    """'2027 1.03' / '2027 1st' / '1.05' -> (label, value). Future picks with no slot assume mid-round;
    each year beyond the next rookie draft is discounted 10%."""
    m = re.match(r"\s*(?:(\d{4})\s+)?(\d+)(?:\.(\d+)|(?:st|nd|rd|th))\s*$", spec)
    if not m:
        raise ValueError(f"bad pick spec {spec!r} (use '2027 1.03' or '2027 2nd')")
    year, rnd, slot = m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else (teams + 1) / 2
    v = rank_value(rookie_pick_rank(rnd, slot, teams), scale)
    if year and this_year and int(year) > this_year:
        v *= 0.9 ** (int(year) - this_year)
    return spec.strip(), round(v, 1)


# ---- commands ---------------------------------------------------------------------------------
def shape(a):
    if getattr(a, "sleeper_league", None):
        import sleeper_data as sd
        lg = sd.get(f"{sd.API}/league/{a.sleeper_league}")
        slots, teams, size, sc = sleeper_shape(lg)
        return slots, a.teams or teams, a.roster_size or size, sc, lg
    return parse_slots(a.slots), a.teams or 12, a.roster_size, None, None


def sleeper_roster_names(league_id, roster_id):
    import sleeper_data as sd
    pl = sd.players_dict()
    for r in sd.get(f"{sd.API}/league/{league_id}/rosters"):
        if str(r["roster_id"]) == str(roster_id):
            out = []
            parked = set(r.get("reserve") or []) | set(r.get("taxi") or [])  # IR/taxi don't use active roster spots
            for pid in [x for x in (r.get("players") or []) if x not in parked]:
                p = pl.get(str(pid)) or {}
                out.append(f"{p.get('last_name')} D/ST" if p.get("position") == "DEF" else
                           f"{p.get('first_name', '')} {p.get('last_name', '')}".strip())
            return out
    sys.exit(f"roster {roster_id} not found in league {league_id}")


def c_tradevalue(a):
    slots, teams, size, sc, lg = shape(a)
    pw = tuple(range(lg["settings"]["playoff_week_start"], a.to_week + 1)) if lg and a.playoff_weight != 1.0 else \
        tuple(range(a.playoff_start, a.to_week + 1)) if a.playoff_start else ()
    pool = ros_pool(a.scoring, a.from_week, a.to_week, sc, playoff_weeks=pw, playoff_weight=a.playoff_weight)
    if a.give or a.get:
        mine = a.mine.split("|") if a.mine else (sleeper_roster_names(a.sleeper_league, a.my_roster) if a.my_roster else None)
        theirs = a.theirs.split("|") if a.theirs else (sleeper_roster_names(a.sleeper_league, a.their_roster) if a.their_roster else None)
        o = evaluate_trade(pool, slots, teams, (a.give or "").split("|") if a.give else [], (a.get or "").split("|") if a.get else [],
                           mine, theirs, size)
        if a.json:
            print(json.dumps(o, indent=1)); return
        print(f"Trade evaluation ({a.scoring}, {teams} teams, slots {slots}, ROS weeks {a.from_week or 'now'}-{a.to_week})")
        for lbl, side in (("We give", o["give"]), ("We get", o["get"])):
            print(f"  {lbl}: " + "; ".join(f"{p['name']} {p['pos_rank']} ROS {p['pts']:.0f} VORP {p['vorp']:+.0f} val {p['value']}" for p in side))
        print(f"  Trade points (value^{STUD_EXP}): give {o['chart_give']} vs get {o['chart_get']} (gap {o['chart_gap_pct']}%)")
        for side in ("us", "them"):
            if side in o:
                s = o[side]
                print(f"  {side.upper():4} lineup strength {s['before']} -> {s['after']} ({s['delta']:+}); starters {s['starters_delta']:+}"
                      + (f"; would cut {', '.join(s['cut_after'])}" if s["cut_after"] else ""))
        for w in o.get("warnings", []):
            print(f"  WARNING: {w}")
        if o["missing"]:
            print(f"  NOT FOUND (check spelling / no projection): {', '.join(map(str, o['missing']))}")
        print("  " + o["verdict"]); return
    chart, rep = value_chart(pool, slots, teams)
    if a.pos:
        chart = [r for r in chart if r["pos"] == a.pos.upper().replace("D/ST", "DST")]
    chart = chart[:a.top]
    if a.json:
        print(json.dumps({"replacement": rep, "chart": chart}, indent=1)); return
    print(f"ROS trade value chart ({a.scoring}, {teams} teams, slots {slots}); replacement: "
          + ", ".join(f"{k} {v:.0f}" for k, v in rep.items()))
    print(f"{'Player':24}{'Pos':5}{'Team':5}{'ROS':>6}{'Sleeper':>8}{'ECRpts':>7}{'VORP':>7}{'Value':>7}  ECR")
    for r in chart:
        f = lambda v: f"{v:.0f}" if isinstance(v, (int, float)) else "-"
        print(f"{r['name'][:23]:24}{r['pos']:5}{(r['team'] or 'FA'):5}{f(r['pts']):>6}{f(r.get('sleeper_pts')):>8}{f(r.get('ecr_pts')):>7}"
              f"{r['vorp']:>7.0f}{r['value']:>7.1f}  {r.get('ecr_pos_rank') or '-'}")


def c_keeper(a):
    import sleeper_data as sd
    teams = a.teams or 12
    ks = parse_keepers(a.players)
    adp_map = {}
    if any(k["adp"] is None for k in ks):
        if a.adp_source == "sleeper":
            season = a.season or sd.state()["league_season"]
            rows = http_json(f"https://api.sleeper.com/projections/nfl/{season}?season_type=regular&" +
                             "&".join(f"position[]={p}" for p in ("QB", "RB", "WR", "TE", "K", "DEF")))
            fld = {"ppr": "adp_ppr", "half": "adp_half_ppr", "std": "adp_std"}[a.scoring]
            for r in rows:
                p, st = r.get("player") or {}, r.get("stats") or {}
                if st.get(fld) and st[fld] < 999:
                    adp_map[key_for(f"{p.get('first_name', '')} {p.get('last_name', '')}")] = st[fld]
        else:
            page = "dynasty-overall.php" if a.adp_source == "dynasty" else fp_draft_page(a.scoring)
            for e in fp_ecr(page):
                adp_map[key_for(e["player_name"])] = float(e["rank_ecr"])
    rows = []
    for k in ks:
        adp = k["adp"] or adp_map.get(key_for(k["name"])) or next((v for kk, v in adp_map.items() if key_for(k["name"]) in kk), None)
        if adp is None:
            rows.append({**k, "error": "no ADP found; pass Name:round:adp"}); continue
        r, surplus, val = keeper_value(adp, k["cost_round"], teams)
        rows.append({**k, "adp": adp, "adp_round": r, "surplus_rounds": surplus, "keeper_value": val})
    rows.sort(key=lambda r: -(r.get("keeper_value") or -999))
    for i, r in enumerate(rows):
        r["keep"] = "error" not in r and i < a.keepers and r["keeper_value"] > 0
    if a.json:
        print(json.dumps(rows, indent=1)); return
    print(f"Keeper values ({teams} teams, ADP source {a.adp_source}; value = pick-value at ADP minus pick-value of the round you pay)")
    for r in rows:
        if "error" in r:
            print(f"  {r['name']:24} {r['error']}"); continue
        print(f"  {'KEEP ' if r['keep'] else '     '}{r['name']:24} cost R{r['cost_round']:<3} ADP {r['adp']:>6.1f} (R{r['adp_round']})  "
              f"surplus {r['surplus_rounds']:+d} rounds  value {r['keeper_value']:+.1f}")


def c_dynasty(a):
    rows = []
    scale = 40.0
    for i, e in enumerate(fp_ecr("dynasty-overall.php"), 1):
        pos = e["player_position_id"].replace("DST", "DST")
        age = int(e["player_age"]) if e.get("player_age") else None
        base = rank_value(e["rank_ecr"], scale)
        rows.append({"name": e["player_name"], "pos": pos, "team": e.get("player_team_id"), "age": age, "ecr": e["rank_ecr"],
                     "pos_rank": e.get("pos_rank"), "tier": e.get("tier"), "value": round(base, 1),
                     "years_mult": dynasty_multiplier(pos, age, a.window), "peak_share_now": age_factor(pos, age)})
    if a.names:
        want = [key_for(n) for n in a.names.split("|")]
        rows = [r for r in rows if any(w in key_for(r["name"]) for w in want)]
    elif a.pos:
        rows = [r for r in rows if r["pos"] == a.pos.upper()]
    rows = rows[:a.top] if not a.names else rows
    if a.json:
        print(json.dumps(rows, indent=1)); return
    print(f"Dynasty values: Value = FantasyPros dynasty ECR on a 0-100 scale (already age-aware); Mult = discounted years of "
          f"production left for window '{a.window}' {WINDOWS[a.window]}; Adj = Value tilted for your window vs a balanced team")
    print(f"{'Player':24}{'Pos':5}{'Team':5}{'Age':>4}{'ECR':>5}{'Value':>7}{'Mult':>6}{'Adj':>7}  note")
    for r in rows:
        adj = r["value"] * window_tilt(r["pos"], r["age"], a.window)
        note = "past peak: sell window" if r["age"] and r["peak_share_now"] < 0.85 and r["years_mult"] < WINDOWS[a.window][0] * 0.8 else ""
        print(f"{r['name'][:23]:24}{r['pos']:5}{(r['team'] or ''):5}{r['age'] or '-':>4}{r['ecr']:>5}{r['value']:>7.1f}{r['years_mult']:>6.2f}{adj:>7.1f}  {note}")


def c_pickvalue(a):
    import sleeper_data as sd
    try:
        this_year = int(sd.state()["league_create_season"])
    except Exception:
        this_year = None
    out = [dict(zip(("pick", "value"), pick_value(s, a.teams or 12, this_year))) for s in a.picks.split("|") if s.strip()]
    if a.json:
        print(json.dumps(out, indent=1)); return
    print(f"Rookie pick values on the dynasty 0-100 scale ({a.teams or 12} teams; next rookie draft {this_year}; later years -10%/yr)")
    for r in out:
        print(f"  {r['pick']:12} {r['value']:5.1f}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--scoring", choices=["ppr", "half", "std"], default="ppr")
    common.add_argument("--teams", type=int); common.add_argument("--json", action="store_true")
    t = sub.add_parser("tradevalue", parents=[common])
    t.add_argument("--sleeper-league"); t.add_argument("--slots", default=DEFAULT_SLOTS); t.add_argument("--roster-size", type=int)
    t.add_argument("--from-week", type=int); t.add_argument("--to-week", type=int, default=17)
    t.add_argument("--playoff-start", type=int, help="first fantasy playoff week (for --playoff-weight)")
    t.add_argument("--playoff-weight", type=float, default=1.0, help="e.g. 1.5 to value playoff weeks more")
    t.add_argument("--pos"); t.add_argument("--top", type=int, default=40)
    t.add_argument("--give"); t.add_argument("--get"); t.add_argument("--mine"); t.add_argument("--theirs")
    t.add_argument("--my-roster", help="Sleeper roster_id (with --sleeper-league)"); t.add_argument("--their-roster")
    k = sub.add_parser("keeper", parents=[common]); k.add_argument("players", help='"Name:cost_round[:adp]|..."')
    k.add_argument("--keepers", type=int, default=2); k.add_argument("--season")
    k.add_argument("--adp-source", choices=["sleeper", "ecr", "dynasty"], default="sleeper")
    d = sub.add_parser("dynasty", parents=[common]); d.add_argument("names", nargs="?"); d.add_argument("--pos")
    d.add_argument("--top", type=int, default=40); d.add_argument("--window", choices=list(WINDOWS), default="balanced")
    p = sub.add_parser("pickvalue", parents=[common]); p.add_argument("picks")
    a = ap.parse_args(argv)
    {"tradevalue": c_tradevalue, "keeper": c_keeper, "dynasty": c_dynasty, "pickvalue": c_pickvalue}[a.cmd](a)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as ex:
        sys.exit(f"HTTP {ex.code} from {ex.url.split('?')[0]} (not found, private, or rate limited)")
    except urllib.error.URLError as ex:
        sys.exit(f"Network error: {ex.reason}")
