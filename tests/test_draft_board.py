import unittest
import draft_board as db
import fantasy_value as fv
from test_value import mk_pool


class Snake(unittest.TestCase):
    def test_my_picks(self):
        self.assertEqual(db.my_picks(1, 12, 4), [1, 24, 25, 48])
        self.assertEqual(db.my_picks(12, 12, 3), [12, 13, 36])
        self.assertEqual(db.my_picks(5, 10, 3, snake=False), [5, 15, 25])

    def test_third_round_reversal(self):
        # Sleeper 3RR: rounds 1 and 2 normal, round 3 repeats round 2's direction, then alternates.
        self.assertEqual(db.my_picks(1, 10, 4, True, reversal_round=3), [1, 20, 30, 31])

    def test_picks_until_turn(self):
        mine = db.my_picks(5, 12, 3)
        self.assertEqual(db.picks_until_turn(1, mine), (4, 5))
        self.assertEqual(db.picks_until_turn(5, mine), (0, 5))
        self.assertEqual(db.picks_until_turn(6, mine), (14, 20))
        self.assertEqual(db.picks_until_turn(999, mine), (None, None))


class Helpers(unittest.TestCase):
    def test_p_available(self):
        self.assertGreater(db.p_available(30, 5, 20), 0.95)
        self.assertLess(db.p_available(10, 3, 20), 0.01)
        self.assertAlmostEqual(db.p_available(20, 5, 20), 0.5, places=2)
        self.assertEqual(db.p_available(None, 5, 20), 1.0)

    def test_runs(self):
        self.assertEqual(db.runs(["WR", "RB", "TE", "TE", "QB", "TE", "WR", "RB"]), {"TE": 3})
        self.assertEqual(db.runs(["RB", "RB", "RB", "WR"] + ["QB"] * 0), {"RB": 3})
        self.assertEqual(db.runs(["RB", "WR", "QB"]), {})

    def test_needs(self):
        slots = fv.parse_slots("QB:1,RB:2,WR:2,TE:1,FLEX:1,K:1,DST:1")
        n = db.needs([{"pos": "RB"}, {"pos": "RB"}, {"pos": "RB"}, {"pos": "WR"}], slots)
        self.assertEqual((n["RB"], n["WR"], n["FLEX"], n["QB"]), (0, 1, 0, 1))


class Board(unittest.TestCase):
    def test_board_dataset(self):
        pool = mk_pool()
        for i, v in enumerate(sorted(pool.values(), key=lambda v: -v["pts"]), 1):
            v.update({"ecr": i, "adp": i + (5 if v["name"] == "TE Able" else 0), "ecr_sd": 1.0, "tier": 1 + i // 6})
        slots = fv.parse_slots("QB:1,RB:2,WR:2,TE:1,FLEX:1,K:1,DST:1")
        b = db.board(pool, 2, 1, 8, slots, taken=["RB Baker"], mine=["RB Able"], current_pick=3,
                     recent_positions=["RB", "RB", "RB"])
        self.assertEqual(b["my_picks"][:3], [1, 4, 5]); self.assertEqual(b["next_pick"], 4); self.assertEqual(b["picks_until_turn"], 1)
        names = [r["name"] for r in b["available"]]
        self.assertNotIn("RB Able", names); self.assertNotIn("RB Baker", names)
        self.assertEqual(b["runs"], {"RB": 3})
        te = next(r for r in b["available"] if r["name"] == "TE Able")
        self.assertEqual(te["adp_vs_ecr"], 5.0)
        self.assertEqual(len(b["recommendations"]), 5)
        self.assertNotIn(b["recommendations"][0]["pos"], ("K", "DST"))
        self.assertEqual(b["my_team"][0]["name"], "RB Able")


if __name__ == "__main__":
    unittest.main()
