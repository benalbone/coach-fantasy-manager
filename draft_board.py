#!/usr/bin/env python3
"""Draft-day board dataset for the fantasy football manager skill (snake drafts; auction notes in SKILL.md).

Builds, from public data: FantasyPros draft ECR (rank, tier, spread), Sleeper season projections and ADP,
value over replacement for the league's slots, ADP-vs-consensus value, positional runs, your pick numbers,
picks until your turn, and each player's chance of lasting to your next pick. Output is a JSON dataset a Page
can render, plus a short text summary. Read-only; no login.

Usage:
  draft_board.py --teams 12 --slot 5 [--rounds 15] [--scoring ppr|half|std] [--slots "QB:1,RB:2,..."]
                 [--taken "Name|Name"] [--mine "Name|Name"] [--current-pick N] [--season 2027]
                 [--sleeper-draft DRAFT_ID [--sleeper-user USERNAME]]   live/mock Sleeper draft: picks read automatically
                 [--out board.json] [--json] [--top 12]
"""
import argparse, json, math, os, sys, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fantasy_value as fv

RUN_WINDOW, RUN_MIN = 8, 3   # a "run" = at least 3 of the last 8 picks at one position


def my_picks(slot, teams, rounds, snake=True, reversal_round=0):
    """Overall pick numbers for a draft slot. Snake: odd rounds 1..T, even rounds T..1.
    reversal_round (Sleeper '3rd round reversal'): from that round on, the direction flips once more."""
    out = []
    for r in range(1, rounds + 1):
        forward = (r % 2 == 1) or not snake
        if snake and reversal_round and r >= reversal_round:
            forward = not forward
        pos = slot if forward else teams - slot + 1
        out.append((r - 1) * teams + pos)
    return out


def picks_until_turn(current_pick, mine):
    """How many picks happen before ours (0 = we are on the clock), and our next pick number."""
    nxt = next((p for p in mine if p >= current_pick), None)
    return (None, None) if nxt is None else (nxt - current_pick, nxt)


def p_available(adp, sd, pick):
    """Chance a player with this ADP is still there at `pick` (normal approximation to ADP spread)."""
    if adp is None:
        return 1.0
    z = (pick - adp) / max(sd, 1.0)
    return round(1 - 0.5 * (1 + math.erf(z / math.sqrt(2))), 2)


def runs(recent_positions):
    win = recent_positions[-RUN_WINDOW:]
    return {p: win.count(p) for p in set(win) if win.count(p) >= RUN_MIN}


def needs(mine_rows, slots):
    """Starting slots still unfilled by our picks (flex counted after dedicated slots)."""
    have = {}
    for r in mine_rows:
        have[r["pos"]] = have.get(r["pos"], 0) + 1
    need = {}
    for p in fv.POSITIONS:
        need[p] = max(slots.get(p, 0) - have.get(p, 0), 0)
    extra = sum(max(have.get(p, 0) - slots.get(p, 0), 0) for p in ("RB", "WR", "TE"))
    flex = sum(slots.get(f, 0) for f in ("FLEX", "WRRB", "WRTE"))
    need["FLEX"] = max(flex - extra, 0)
    if slots.get("SUPERFLEX"):
        need["SUPERFLEX"] = max(slots["SUPERFLEX"] - max(have.get("QB", 0) - slots.get("QB", 0), 0), 0)
    return need


def build_pool(scoring, season=None):
    """Season-long pool: Sleeper season projections (points + ADP) joined to FantasyPros draft ECR (rank, tier, sd)."""
    import sleeper_data as sd
    season = season or sd.state()["league_season"]
    rows = fv.http_json(f"https://api.sleeper.com/projections/nfl/{season}?season_type=regular&" +
                        "&".join(f"position[]={p}" for p in ("QB", "RB", "WR", "TE", "K", "DEF")))
    pool = {}
    fv._add_rows(pool, rows, scoring, None, 1.0)
    try:
        ecr = fv.fp_ecr(fv.fp_draft_page(scoring))
    except Exception as ex:
        print(f"(FantasyPros draft ECR unavailable: {ex})", file=sys.stderr)
        ecr = []
    for e in ecr:
        pos = e["player_position_id"].replace("DST", "DST")
        k = fv.key_for(e["player_name"], pos)
        v = pool.get(k)
        if v is None:
            v = pool[k] = {"name": e["player_name"], "pos": pos, "team": e.get("player_team_id"), "pts": 0.0, "adp": None}
        v.update({"ecr": e["rank_ecr"], "ecr_sd": float(e.get("rank_std") or 0), "tier": e.get("tier"),
                  "ecr_pos_rank": e.get("pos_rank"), "bye": e.get("player_bye_week")})
    return {k: v for k, v in pool.items() if v.get("ecr") or (v.get("adp") and v["pts"] > 0)}, season


def board(pool, teams, slot, rounds, slots, taken=(), mine=(), current_pick=None, recent_positions=(), reversal_round=0, top=12):
    chart, rep = fv.value_chart(pool, slots, teams)
    taken_k = {fv.key_for(n) for n in taken} | {fv.key_for(n) for n in mine}
    mine_rows = [r for r in chart if fv.key_for(r["name"]) in {fv.key_for(n) for n in mine}]
    picks = my_picks(slot, teams, rounds, True, reversal_round)
    current = current_pick or (len(taken_k) + 1)
    wait, nxt = picks_until_turn(current, picks)
    after = next((p for p in picks if nxt and p > nxt), None)
    avail = [r for r in chart if fv.key_for(r["name"]) not in taken_k]
    for r in avail:
        r["adp_vs_ecr"] = round(r["adp"] - r["ecr"], 1) if r.get("adp") and r.get("ecr") else None  # + = market lets him fall
        sd = max(r.get("ecr_sd") or 0, 0.12 * (r.get("adp") or r.get("ecr") or 50), 2.0)
        mkt = r.get("adp") or r.get("ecr")
        r["p_at_next"] = p_available(mkt, sd, nxt) if nxt else None
        r["p_at_after"] = p_available(mkt, sd, after) if after else None
    tiers = {}
    for r in avail:
        if r.get("tier"):
            tiers.setdefault((r["pos"], r["tier"]), []).append(r["name"])
    for r in avail:
        left = len(tiers.get((r["pos"], r.get("tier")), []))
        r["tier_left_at_pos"] = left
        r["tier_cliff"] = left <= 2   # last one or two of a tier at the position
    need = needs(mine_rows, slots)
    elig = {p for p, n in need.items() if n > 0 and p in fv.POSITIONS}
    if need.get("FLEX"):
        elig |= {"RB", "WR", "TE"}
    if need.get("SUPERFLEX"):
        elig |= {"QB", "RB", "WR", "TE"}
    def score(r):  # value now, nudged up when the player won't last and fills a need
        s = r["vorp"]
        if r.get("p_at_next") is not None:
            s *= 1 + 0.25 * (1 - r["p_at_next"])
        if r["pos"] in elig:
            s *= 1.1
        if r.get("tier_cliff"):
            s *= 1.05
        if r["pos"] in ("K", "DST") and len(mine) < rounds - 2:
            s *= 0.2  # kickers/defences last
        return s
    recs = sorted(avail, key=score, reverse=True)[:5]
    recent = list(recent_positions)
    return {
        "teams": teams, "slot": slot, "rounds": rounds, "slots": slots, "current_pick": current,
        "my_picks": picks, "next_pick": nxt, "picks_until_turn": wait, "pick_after_next": after,
        "replacement": {k: round(v, 1) for k, v in rep.items()}, "runs": runs(recent), "recent_positions": recent[-RUN_WINDOW:],
        "needs": need, "my_team": [fv._brief(r) for r in mine_rows],
        "recommendations": [{**fv._brief(r), "why": why(r, elig)} for r in recs],
        "available": [{k: r.get(k) for k in ("name", "pos", "team", "bye", "pts", "vorp", "value", "ecr", "ecr_sd", "adp",
                                              "adp_vs_ecr", "tier", "ecr_pos_rank", "tier_left_at_pos", "tier_cliff",
                                              "p_at_next", "p_at_after")} for r in avail[:max(top * 25, 150)]],
    }


def why(r, elig):
    bits = [f"VORP {r['vorp']:.0f}"]
    if r.get("p_at_next") is not None:
        bits.append(f"{int(r['p_at_next'] * 100)}% to last to our next pick")
    if r.get("tier_cliff"):
        bits.append(f"last {r['tier_left_at_pos']} of tier {r.get('tier')} at {r['pos']}")
    if r.get("adp_vs_ecr") and r["adp_vs_ecr"] >= 6:
        bits.append(f"value: ADP {r['adp']:.0f} vs ECR {r['ecr']}")
    if r["pos"] in elig:
        bits.append("fills a need")
    return "; ".join(bits)


def sleeper_draft_state(draft_id, username=None):
    import sleeper_data as sd
    d = sd.get(f"{sd.API}/draft/{draft_id}")
    picks = sd.get(f"{sd.API}/draft/{draft_id}/picks") or []
    st = d.get("settings") or {}
    slot = None
    if username:
        uid = sd.resolve_user(username)
        slot = (d.get("draft_order") or {}).get(uid)
    names = []
    for p in sorted(picks, key=lambda p: p["pick_no"]):
        m = p.get("metadata") or {}
        names.append((f"{m.get('last_name')} D/ST" if m.get("position") == "DEF" else f"{m.get('first_name', '')} {m.get('last_name', '')}".strip(),
                      "DST" if m.get("position") == "DEF" else m.get("position"), p.get("draft_slot")))
    return {"type": d.get("type"), "status": d.get("status"), "teams": st.get("teams"), "rounds": st.get("rounds"),
            "reversal_round": st.get("reversal_round") or 0, "slot": slot, "picks": names,
            "slots": {"QB": st.get("slots_qb", 0), "RB": st.get("slots_rb", 0), "WR": st.get("slots_wr", 0), "TE": st.get("slots_te", 0),
                      "K": st.get("slots_k", 0), "DST": st.get("slots_def", 0), "FLEX": st.get("slots_flex", 0),
                      "WRRB": st.get("slots_wrrb_flex", 0), "WRTE": st.get("slots_rec_flex", 0), "SUPERFLEX": st.get("slots_super_flex", 0)}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--teams", type=int, default=12); ap.add_argument("--slot", type=int)
    ap.add_argument("--rounds", type=int, default=15); ap.add_argument("--scoring", choices=["ppr", "half", "std"], default="ppr")
    ap.add_argument("--slots", default=fv.DEFAULT_SLOTS); ap.add_argument("--season")
    ap.add_argument("--taken", default=""); ap.add_argument("--mine", default=""); ap.add_argument("--current-pick", type=int)
    ap.add_argument("--sleeper-draft"); ap.add_argument("--sleeper-user")
    ap.add_argument("--out"); ap.add_argument("--json", action="store_true"); ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args(argv)
    taken = [n for n in a.taken.split("|") if n.strip()]
    mine = [n for n in a.mine.split("|") if n.strip()]
    teams, slot, rounds, slots, recent, rev = a.teams, a.slot, a.rounds, fv.parse_slots(a.slots), [], 0
    if a.sleeper_draft:
        s = sleeper_draft_state(a.sleeper_draft, a.sleeper_user)
        teams, rounds, rev = s["teams"] or teams, s["rounds"] or rounds, s["reversal_round"]
        slot = slot or s["slot"]
        if any(s["slots"].values()):
            slots = {k: v for k, v in s["slots"].items() if v}
        taken += [n for n, _, ds in s["picks"] if ds != slot]
        mine += [n for n, _, ds in s["picks"] if ds == slot]
        recent = [p for _, p, _ in s["picks"]]
        if s["type"] == "auction":
            print("(Auction draft: picks-until-turn does not apply; use VORP and the auction guidance in SKILL.md.)", file=sys.stderr)
    if not slot:
        sys.exit("Need --slot (your draft position) or --sleeper-draft with --sleeper-user.")
    pool, season = build_pool(a.scoring, a.season)
    b = board(pool, teams, slot, rounds, slots, taken, mine, a.current_pick or (len(taken) + len(mine) + 1), recent, rev, a.top)
    b.update({"season": season, "scoring": a.scoring, "sources": ["FantasyPros draft ECR", "Sleeper season projections + ADP"]})
    if a.out:
        json.dump(b, open(a.out, "w"), indent=1)
    if a.json:
        print(json.dumps(b, indent=1)); return
    print(f"Draft board {season} ({a.scoring}, {teams} teams, slot {slot}, {rounds} rounds) - on pick {b['current_pick']}")
    print(f"Our picks: {', '.join(map(str, b['my_picks']))}")
    print(f"Next pick: {b['next_pick']} ({b['picks_until_turn']} picks away); then {b['pick_after_next']}")
    if b["runs"]:
        print("RUN ALERT: " + ", ".join(f"{p} x{n} in last {RUN_WINDOW}" for p, n in b["runs"].items()))
    print("Needs: " + ", ".join(f"{k} {v}" for k, v in b["needs"].items() if v))
    print("Recommendations:")
    for r in b["recommendations"]:
        print(f"  {r['name']:24}{r['pos']:4}{r['pos_rank'] or '':6} - {r['why']}")
    print(f"{'Best available':24}{'Pos':4}{'ECR':>5}{'ADP':>7}{'ADPvECR':>8}{'Tier':>5}{'VORP':>6}{'P(next)':>8}")
    for r in b["available"][:a.top]:
        f = lambda v, fmt: format(v, fmt) if isinstance(v, (int, float)) else "-"
        print(f"{r['name'][:23]:24}{r['pos']:4}{f(r['ecr'], 'd') if r['ecr'] else '-':>5}{f(r['adp'], '.1f'):>7}{f(r['adp_vs_ecr'], '+.1f'):>8}"
              f"{str(r['tier'] or '-'):>5}{r['vorp']:>6.0f}{f(r['p_at_next'], '.0%'):>8}")
    if a.out:
        print(f"Dataset written to {a.out}")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as ex:
        sys.exit(f"HTTP {ex.code} from {ex.url.split('?')[0]} (not found, private, or rate limited)")
    except urllib.error.URLError as ex:
        sys.exit(f"Network error: {ex.reason}")
