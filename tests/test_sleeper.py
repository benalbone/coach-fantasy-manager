import unittest
import sleeper_data as sd


class Sleeper(unittest.TestCase):
    def test_proj_points(self):
        st = {"pts_ppr": 20.0, "pts_half_ppr": 17.0, "pts_std": 14.0, "rec": 6, "rec_yd": 80, "rec_td": 0}
        self.assertEqual(sd.proj_points(st, "half"), 17.0)
        self.assertEqual(sd.proj_points(st, "ppr", {"rec": 1.0, "rec_yd": 0.1, "bonus_rec_te": 0.5}), 14.0)

    def test_scoring_label(self):
        self.assertEqual(sd.scoring_label({"rec": 0.5}), "half PPR")
        self.assertEqual(sd.scoring_label({"rec": 1.0, "bonus_rec_te": 0.5, "pass_td": 6}), "PPR (TE premium +0.5, pass TD 6)")


if __name__ == "__main__":
    unittest.main()
