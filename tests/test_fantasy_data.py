import json, unittest
from _util import fixture
import fantasy_data as fd


class Odds(unittest.TestCase):
    def setUp(self):
        self.rows = fd.implied_totals(json.loads(fixture("scoreboard_odds.json")))

    def test_favourite_flags(self):
        sf, lac = self.rows["SF"], self.rows["LAC"]
        self.assertTrue(sf["favourite"]); self.assertFalse(lac["favourite"])
        self.assertAlmostEqual(sf["implied"], 30.0); self.assertAlmostEqual(lac["implied"], 16.5)
        self.assertEqual(sf["spread"], -13.5); self.assertEqual(lac["opp"], "SF"); self.assertTrue(lac["home"])

    def test_details_fallback_and_signed_spread(self):
        self.assertAlmostEqual(self.rows["WSH"]["implied"], 23.5)
        self.assertAlmostEqual(self.rows["PHI"]["implied"], 20.5)

    def test_games_without_odds_skipped(self):
        self.assertNotIn("ATL", self.rows); self.assertNotIn("BUF", self.rows)

    def test_implied_totals_sum_to_total(self):
        self.assertAlmostEqual(self.rows["SF"]["implied"] + self.rows["LAC"]["implied"], 46.5)

    def test_team_aliases(self):
        self.assertEqual(fd.team_abbr("was"), "WSH"); self.assertEqual(fd.team_abbr("JAC"), "JAX"); self.assertEqual(fd.team_abbr("DET"), "DET")


class Practice(unittest.TestCase):
    CASES = [
        ("Smith (ankle) didn't practice Wednesday.", ("DNP", "Wed")),
        ("Smith (ankle) did not participate in Thursday's practice.", ("DNP", "Thu")),
        ("Head coach said Smith won't practice Wednesday.", ("DNP", "Wed")),
        ("Smith isn't participating in Wednesday's practice, reports say.", ("DNP", "Wed")),
        ("Smith was listed as a limited participant on Wednesday's injury report.", ("LP", "Wed")),
        ("Smith was a full participant in practice Friday.", ("FP", "Fri")),
        ("Smith is practicing Thursday, per the beat writer.", ("IN", "Thu")),
        ("Smith\u2019s practice window won't be opened this week.", (None, None)),
        ("Smith caught 8 passes for 120 yards on Sunday.", (None, None)),
        ("", (None, None)),
    ]

    def test_cases(self):
        for text, want in self.CASES:
            with self.subTest(text=text):
                self.assertEqual(fd.practice_from_text(text), want)


class Injuries(unittest.TestCase):
    def test_parse(self):
        rows = fd.parse_injuries(json.loads(fixture("injuries.json")))
        self.assertEqual(len(rows), 3)
        smith = rows[0]
        self.assertEqual((smith["name"], smith["espn_id"], smith["team"], smith["status"], smith["practice"]),
                         ("Runner Smith", "4429795", "DET", "Questionable", "DNP"))
        self.assertEqual(rows[1]["espn_id"], "12345"); self.assertEqual(rows[1]["practice"], "FP")
        self.assertEqual(rows[2]["team"], "WSH"); self.assertIsNone(rows[2]["practice"])


class Flags(unittest.TestCase):
    base = {"spread": 0.5, "avg": 12.0, "ecr": {"std": 1.0}, "proj_rank": 1, "ecr_rank": 1, "inj": None, "pos": "WR"}

    def test_clean_row_has_no_flags(self):
        self.assertEqual(fd.consensus_flags(dict(self.base)), [])

    def test_projection_and_rank_flags(self):
        r = dict(self.base, spread=4.0, ecr={"std": 6.0}, proj_rank=1, ecr_rank=4)
        self.assertEqual(fd.consensus_flags(r), ["PROJ-DISAGREE", "ECR-DISAGREE", "RANK-MISMATCH"])

    def test_injury_feed_beats_kona_status(self):
        r = dict(self.base, inj="QUESTIONABLE", injury={"status": "Out", "practice": "DNP", "practice_day": "Fri"})
        self.assertEqual(fd.consensus_flags(r), ["INJ:O", "PRAC:DNP(Fri)"])
        r = dict(self.base, inj="QUESTIONABLE", injury=None)
        self.assertEqual(fd.consensus_flags(r), ["INJ:Q"])
        self.assertEqual(fd.consensus_flags(dict(self.base, inj="INJURY_RESERVE")), ["INJ:IR"])

    def test_vegas_flags(self):
        lo = {"implied": 16.5, "spread": 13.5}
        hi = {"implied": 30.0, "spread": -13.5}
        self.assertEqual(fd.consensus_flags(dict(self.base, vegas=lo)), ["LOW-TOTAL:16.5", "BLOWOUT-RISK"])
        self.assertEqual(fd.consensus_flags(dict(self.base, vegas=hi)), ["HIGH-TOTAL:30.0", "BIG-FAV"])

    def test_defence_uses_opponent_total(self):
        r = dict(self.base, pos="D/ST", vegas={"implied": 30.0, "spread": -13.5}, opp_vegas={"implied": 16.5, "spread": 13.5})
        self.assertEqual(fd.consensus_flags(r), ["OPP-LOW-TOTAL:16.5"])


if __name__ == "__main__":
    unittest.main()
