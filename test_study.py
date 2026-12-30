import copy
import random
import statistics as st
import unittest
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import analysis as a
import fetch_data as f


def fake_league(seasons=16, clubs=18, seed=3):
    """Clubs differ in quality, results are noisy, coaches have no effect at all."""
    rng, rows = random.Random(seed), []
    for s in range(seasons):
        skill = [rng.gauss(0, 0.5) for _ in range(clubs)]
        order = list(range(clubs))
        rounds = []
        for _ in range(clubs - 1):
            rounds.append([(order[i], order[-1 - i]) for i in range(clubs // 2)])
            order = [order[0], order[-1]] + order[1:-1]
        rounds += [[(b, x) for x, b in r] for r in rounds]
        for day, games in enumerate(rounds):
            for h, w in games:
                d = skill[h] - skill[w] + 0.25 + rng.gauss(0, 1.3)
                hg, ag = (1, 0) if d > 0.4 else (0, 1) if d < -0.4 else (0, 0)
                rows.append(dict(season=str(s), date=f"{day:03d}", home=f"T{h}", away=f"T{w}",
                                 home_goals=hg, away_goals=ag))
    return rows


def sack_after_slumps(teams, seed, chance=0.25):
    """After a poor run some clubs, not all, dismiss the coach (once a season)."""
    rng, out = random.Random(seed), defaultdict(dict)
    for key, g in teams.items():
        for n in range(6, 27):
            if sum(x["points"] for x in g[n - 6:n]) <= 4 and rng.random() < chance:
                out[key][n] = {"outgoing": "X"}
                break
    return out


def null_run(seed):
    teams = a.build_team_seasons(fake_league(seed=seed))
    sacks = sack_after_slumps(teams, seed)
    return a.summarise(a.study(teams, sacks, sacks))


def planted_gain(seed, size=0.4):
    teams = a.build_team_seasons(fake_league(seed=seed))
    sacks = sack_after_slumps(teams, seed)
    boosted = copy.deepcopy(teams)
    for key, d in sacks.items():
        for n in d:
            for g in boosted[key][n:n + a.AFTER]:
                g["adj"] += size
    before, after = (a.summarise(a.study(t, sacks, sacks, exclude_future=True))["effect"]
                     for t in (teams, boosted))
    return after - before


class Method(unittest.TestCase):
    """Calibration on simulated leagues in which the truth is known."""

    @classmethod
    def setUpClass(cls):
        with ProcessPoolExecutor(4) as pool:
            null, planted = pool.map(null_run, range(24)), pool.map(planted_gain, range(8))
            cls.null, cls.planted = list(null), list(planted)

    def test_no_effect_is_reported_as_no_effect(self):
        self.assertGreater(st.fmean(r["naive_gain"] for r in self.null), 0.3)  # naive is fooled
        self.assertLess(abs(st.fmean(r["effect"] for r in self.null)), 0.05)   # matching is not

    def test_false_alarms_are_rare(self):
        wrong = sum(r["ci_low"] > 0 or r["ci_high"] < 0 for r in self.null)
        self.assertLessEqual(wrong, 4)  # about 1 in 24 expected at 95% confidence

    def test_planted_effect_is_recovered(self):
        self.assertAlmostEqual(st.fmean(self.planted), 0.4, delta=0.06)

    def test_ols_recovers_exact_line(self):
        x = [(i % 2, i / 7) for i in range(30)]
        got = a.ols2(x, [1 + 2 * p - 3 * q for p, q in x])
        for g, want in zip(got, (1, 2, -3)):
            self.assertAlmostEqual(g, want)


class Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.teams = a.build_team_seasons(a.read("matches.csv"))

    def test_every_club_plays_34_matches(self):
        self.assertEqual(len(self.teams), 17 * 18)
        self.assertEqual({len(g) for g in self.teams.values()}, {34})

    def test_known_table(self):  # Leverkusen won the 2023/24 title with 90 points
        self.assertEqual(sum(g["points"] for g in self.teams[("2023", "Bayer 04 Leverkusen")]), 90)

    def test_match_day_dismissal_counts_match_as_before(self):
        change = {"season": "2020", "team": "SV Werder Bremen", "outgoing": "Florian Kohfeldt",
                  "manner": "Sacked", "departed": "2021-05-16"}
        _, d = a.change_points(self.teams, [change])
        self.assertEqual(list(d[("2020", "SV Werder Bremen")]), [33])

    def test_interim_and_resignations_are_not_dismissals(self):
        rows = [dict(season="2020", team="FC Schalke 04", departed="2020-12-22", outgoing=o, manner=m)
                for o, m in (("Huub Stevens (interim)", "Sacked"), ("Someone", "Resigned"))]
        self.assertFalse(any(a.change_points(self.teams, rows)[1].values()))


class Parser(unittest.TestCase):
    def test_rowspan_and_colspan(self):
        grid = f.table_grid('{| class="x"\n|-\n! A\n! B\n! C\n|-\n| rowspan=2| x\n| [[Q|y]]\n| z\n'
                            '|-\n| colspan="2"| w\n|}')
        self.assertEqual(grid, [["A", "B", "C"], ["x", "y", "z"], ["x", "w", "w"]])


if __name__ == "__main__":
    unittest.main()
