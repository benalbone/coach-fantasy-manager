import unittest
from _util import captured
import fantasy_value as fv


WORDS = ["Able", "Baker", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"]


def mk_pool():
    """Small synthetic league universe: 2-team league so replacement levels are easy to reason about."""
    pts = {"QB": [100, 90, 80, 70, 60, 50], "RB": [120, 100, 90, 80, 70, 60, 50, 40], "WR": [110, 95, 85, 75, 65, 55, 45, 35],
           "TE": [80, 60, 40, 30, 20], "K": [40, 35, 30, 28], "DST": [45, 40, 30, 25]}
    pool = {}
    for pos, xs in pts.items():
        for i, p in enumerate(xs, 1):
            name = f"{pos} {WORDS[i - 1]}" if pos != "DST" else f"{WORDS[i - 1]} D/ST"
            pool[fv.key_for(name, pos)] = {"name": name, "pos": pos, "team": "XX", "pts": float(p)}
    return pool


SLOTS = fv.parse_slots("QB:1,RB:2,WR:2,TE:1,FLEX:1,K:1,DST:1")


class Shape(unittest.TestCase):
    def test_parse_slots_aliases(self):
        self.assertEqual(fv.parse_slots("QB:1,SFLEX:1,DEF:1,D/ST:1"), {"QB": 1, "SUPERFLEX": 1, "DST": 2})
        self.assertEqual(fv.parse_slots(None)["FLEX"], 1)

    def test_sleeper_shape(self):
        lg = {"roster_positions": ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "SUPER_FLEX", "K", "DEF", "BN", "BN", "BN"],
              "total_rosters": 10, "scoring_settings": {"rec": 0.5}}
        slots, teams, size, sc = fv.sleeper_shape(lg)
        self.assertEqual(slots, {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "SUPERFLEX": 1, "K": 1, "DST": 1})
        self.assertEqual((teams, size, sc["rec"]), (10, 13, 0.5))

    def test_flex_allocation_exact(self):
        by = {"RB": [10, 9, 8, 7, 1], "WR": [10, 9, 8, 7, 6], "TE": [10, 2]}
        n = fv.starters_per_position({"RB": 2, "WR": 2, "TE": 1, "FLEX": 1}, 2, by)
        # dedicated: RB 4, WR 4, TE 2. Flex 1: RB next=1, WR next=6, TE none -> WR. Flex 2: RB 1 vs WR none(5 used) -> RB.
        self.assertEqual((n["RB"], n["WR"], n["TE"]), (5, 5, 2))


class Chart(unittest.TestCase):
    def test_replacement_and_vorp(self):
        pool = mk_pool()
        rep, n = fv.replacement_levels(pool, SLOTS, 2)
        self.assertEqual(n["QB"], 2); self.assertAlmostEqual(rep["QB"], (80 + 70 + 60) / 3)
        chart, _ = fv.value_chart(pool, SLOTS, 2)
        self.assertEqual(chart[0]["value"], 100.0)
        self.assertEqual(chart[0]["name"], "RB Able")
        self.assertTrue(all(0 <= r["value"] <= 100 for r in chart))
        self.assertEqual(next(r for r in chart if r["name"] == "TE Able")["pos_rank"], "TE1")

    def test_scarcity_beats_raw_points(self):
        chart, _ = fv.value_chart(mk_pool(), SLOTS, 2)
        qb1 = next(r for r in chart if r["name"] == "QB Able")
        te1 = next(r for r in chart if r["name"] == "TE Able")
        # QB1 scores more raw points than TE1 but its edge over a replacement QB is smaller
        self.assertGreater(qb1["pts"], te1["pts"])
        self.assertGreater(te1["vorp"], qb1["vorp"])


class Lineups(unittest.TestCase):
    def setUp(self):
        self.pool = mk_pool()
        self.rep, _ = fv.replacement_levels(self.pool, SLOTS, 2)
        self.P = lambda n: self.pool[fv.key_for(n)]

    def test_best_lineup_uses_flex(self):
        roster = [self.P(n) for n in ("QB Able", "RB Able", "RB Baker", "RB Charlie", "WR Able", "WR Baker",
                                      "TE Able", "K Able", "Able D/ST", "WR Hotel")]
        starters, bench = fv.best_lineup(roster, SLOTS)
        self.assertIn(("FLEX", self.P("RB Charlie")), starters)
        self.assertEqual([b["name"] for b in bench], ["WR Hotel"])

    def test_empty_slot_filled_at_replacement(self):
        roster = [self.P("QB Able")]
        s = fv.team_strength(roster, SLOTS, self.rep)
        self.assertGreater(s["starters_pts"], 100)
        self.assertIn(("RB", "(waiver replacement)"), s["lineup"])

    def test_over_roster_limit_cuts_lowest_value(self):
        roster = [self.P(n) for n in ("QB Able", "QB Foxtrot", "RB Able", "RB Hotel")]
        s = fv.team_strength(roster, SLOTS, self.rep, roster_size=len(SLOTS) - 1 + 2)
        self.assertEqual(s["cut"], [])
        s = fv.team_strength(roster, {"QB": 1, "RB": 1}, self.rep, roster_size=3)
        self.assertEqual(s["cut"], ["QB Foxtrot"])


class Trades(unittest.TestCase):
    def setUp(self):
        self.pool = mk_pool()
        self.mine = ["QB Able", "RB Able", "RB Echo", "WR Able", "WR Baker", "WR Charlie", "WR Delta",
                     "TE Delta", "K Able", "Able D/ST"]
        self.theirs = ["QB Baker", "RB Baker", "RB Charlie", "RB Delta", "WR Golf", "WR Hotel", "TE Able",
                       "K Baker", "Baker D/ST"]

    def test_mutually_beneficial_trade(self):
        o = fv.evaluate_trade(self.pool, SLOTS, 2, ["WR Charlie", "WR Delta"], ["RB Charlie"], self.mine, self.theirs, 14)
        self.assertGreater(o["us"]["delta"], 0)
        self.assertGreater(o["them"]["delta"], 0)
        self.assertIn("PROPOSE", o["verdict"])

    def test_bad_trade_declined(self):
        o = fv.evaluate_trade(self.pool, SLOTS, 2, ["RB Able"], ["RB Delta"], self.mine, self.theirs, 14)
        self.assertLess(o["us"]["delta"], 0); self.assertIn("DECLINE", o["verdict"]); self.assertFalse(o["looks_fair"])

    def test_chart_only_without_rosters(self):
        o = fv.evaluate_trade(self.pool, SLOTS, 2, ["WR Baker"], ["WR Baker"])
        self.assertEqual(o["chart_gap_pct"], 0.0); self.assertTrue(o["looks_fair"]); self.assertNotIn("us", o)

    def test_warns_when_player_not_on_roster(self):
        o = fv.evaluate_trade(self.pool, SLOTS, 2, ["QB Echo"], ["RB Baker"], self.mine, self.theirs, 14)
        self.assertTrue(o["warnings"]); self.assertTrue(o["verdict"].startswith("CHECK ROSTERS"))

    def test_missing_names_reported(self):
        o = fv.evaluate_trade(self.pool, SLOTS, 2, ["Nobody Atall"], ["RB Baker"])
        self.assertEqual(o["missing"], ["Nobody Atall"])

    def test_two_for_one_consolidation(self):
        self.assertEqual(fv.trade_points(100), 100.0)
        self.assertLess(fv.trade_points(50) * 2, 100.0)  # two halves are worth less than one star


class Keeper(unittest.TestCase):
    def test_keeper_value(self):
        r, surplus, val = fv.keeper_value(adp=14, cost_round=5, teams=12)
        self.assertEqual((r, surplus), (2, 3)); self.assertGreater(val, 0)
        r, surplus, val = fv.keeper_value(adp=60, cost_round=3, teams=12)
        self.assertEqual((r, surplus), (5, -2)); self.assertLess(val, 0)

    def test_parse_keepers(self):
        self.assertEqual(fv.parse_keepers("A B:3|C D:7:41.5|bad"),
                         [{"name": "A B", "cost_round": 3, "adp": None}, {"name": "C D", "cost_round": 7, "adp": 41.5}])

    def test_keeper_cli_manual_adp_offline(self):
        with captured() as out:
            fv.main(["keeper", "Star Back:6:10|Old Receiver:2:40|Mid Guy:9:95", "--keepers", "1", "--json"])
        import json
        rows = json.loads(out.getvalue())
        self.assertEqual(rows[0]["name"], "Star Back"); self.assertTrue(rows[0]["keep"])
        self.assertFalse(any(r["keep"] for r in rows[1:]))


class Dynasty(unittest.TestCase):
    def test_age_curve_shapes(self):
        self.assertEqual(fv.age_factor("RB", 24), 1)
        self.assertLess(fv.age_factor("RB", 29), fv.age_factor("WR", 29))
        self.assertLess(fv.age_factor("RB", 45), 0.1)
        self.assertEqual(fv.age_factor("K", 40), 1.0)

    def test_multiplier_and_tilt(self):
        self.assertEqual(fv.dynasty_multiplier("WR", 26, "win-now"), 1.0)
        self.assertGreater(fv.dynasty_multiplier("WR", 23, "rebuild"), fv.dynasty_multiplier("WR", 31, "rebuild"))
        self.assertGreater(fv.window_tilt("RB", 28, "win-now"), 1.0)   # contenders value vets more
        self.assertLess(fv.window_tilt("RB", 21, "win-now"), 1.0)
        self.assertGreater(fv.window_tilt("RB", 21, "rebuild"), 1.0)   # rebuilders value youth more
        self.assertEqual(fv.window_tilt("WR", 26, "balanced"), 1.0)

    def test_pick_values(self):
        _, v101 = fv.pick_value("2027 1.01", 12, 2027)
        _, v112 = fv.pick_value("2027 1.12", 12, 2027)
        _, v1st = fv.pick_value("2027 1st", 12, 2027)
        _, v1st_next = fv.pick_value("2028 1st", 12, 2027)
        self.assertGreater(v101, v1st); self.assertGreater(v1st, v112)
        self.assertAlmostEqual(v1st_next, round(v1st * 0.9, 1), places=0)
        with self.assertRaises(ValueError):
            fv.pick_value("first round please")

    def test_rank_value(self):
        self.assertEqual(fv.rank_value(1), 100.0); self.assertLess(fv.rank_value(100), fv.rank_value(50))


if __name__ == "__main__":
    unittest.main()
