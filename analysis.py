"""Does replacing the leader of a struggling team work?

Compares each in-season Bundesliga coach dismissal with the most similar
slumps in which the club kept its coach. Standard library only, runs offline.

Main design, fixed before looking at results:
  * event    = coach sacked or left by mutual consent (interim coaches excluded)
  * before   = last 6 league matches, after = next 8 league matches
  * outcome  = points per match, adjusted for venue and opponent strength
  * controls = 5 nearest "kept the coach" moments on recent form, season form
               and stage of the season. A control club may still dismiss its
               coach later: excluding those would use knowledge of the future.
"""
import csv
import json
import random
import statistics as st
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent
BEFORE, AFTER, NEIGHBOURS = 6, 8, 5
DISMISSED = ("sacked", "mutual consent")


def read(name):
    with open(ROOT / "data" / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build_team_seasons(matches):
    """{(season, team): [match dict in date order]} with points and adjusted points."""
    teams = defaultdict(list)
    for m in matches:
        hg, ag = int(m["home_goals"]), int(m["away_goals"])
        hp = 3 if hg > ag else 1 if hg == ag else 0
        ap = 3 if ag > hg else 1 if hg == ag else 0
        for team, opp, pts, home in ((m["home"], m["away"], hp, 1), (m["away"], m["home"], ap, 0)):
            teams[(m["season"], team)].append(
                {"date": m["date"], "opp": opp, "points": pts, "home": home})
    total = {k: sum(g["points"] for g in v) for k, v in teams.items()}
    against = defaultdict(int)
    for (season, team), games in teams.items():
        for g in games:
            against[(season, team, g["opp"])] += g["points"]
    x, y = [], []
    for (season, team), games in teams.items():
        games.sort(key=lambda g: g["date"])
        for g in games:
            # opponent's points per match in all games except those against this team
            opp = (season, g["opp"])
            g["strength"] = (total[opp] - against[(season, g["opp"], team)]) / (len(teams[opp]) - 2)
            x.append((g["home"], g["strength"]))
            y.append(g["points"])
    a, b, c = ols2(x, y)
    for games in teams.values():
        for g in games:
            g["adj"] = g["points"] - (a + b * g["home"] + c * g["strength"]) + st.fmean(y)
    return dict(teams)


def ols2(x, y):
    """Least squares with intercept and two regressors."""
    m1, m2, my = st.fmean(r[0] for r in x), st.fmean(r[1] for r in x), st.fmean(y)
    s11 = sum((r[0] - m1) ** 2 for r in x)
    s22 = sum((r[1] - m2) ** 2 for r in x)
    s12 = sum((r[0] - m1) * (r[1] - m2) for r in x)
    s1y = sum((r[0] - m1) * (v - my) for r, v in zip(x, y))
    s2y = sum((r[1] - m2) * (v - my) for r, v in zip(x, y))
    det = s11 * s22 - s12 ** 2
    b, c = (s1y * s22 - s2y * s12) / det, (s2y * s11 - s1y * s12) / det
    return my - b * m1 - c * m2, b, c


def change_points(teams, changes):
    """All changes, and the dismissals, as {(season, team): {matches played: row}}."""
    everything, dismissals = defaultdict(dict), defaultdict(dict)
    for c in changes:
        key = (c["season"], c["team"])
        if key not in teams:
            continue
        dates = [g["date"] for g in teams[key]]
        n = bisect_right(dates, c["departed"])  # matches played when the coach left
        if not 0 < n < len(dates):
            continue
        everything[key][n] = c
        interim = any(w in c["outgoing"].lower() for w in ("interim", "caretaker"))
        dismissals[key].setdefault(n, None)
        if interim or not c["manner"].lower().startswith(DISMISSED):
            if dismissals[key][n] is None:
                del dismissals[key][n]
        else:
            dismissals[key][n] = c
    return everything, dismissals


def window(games, n, before, after):
    pre, post = games[n - before:n], games[n:n + after]
    return {"form": st.fmean(g["adj"] for g in pre),
            "season": st.fmean(g["adj"] for g in games[:n]),
            "stage": n / len(games),
            "raw_pre": st.fmean(g["points"] for g in pre),
            "raw_post": st.fmean(g["points"] for g in post),
            "post": st.fmean(g["adj"] for g in post)}


def study(teams, everything, dismissals, before=BEFORE, after=AFTER, k=NEIGHBOURS,
          exclude_future=False):
    treated, pool = [], []
    for key, games in teams.items():
        for n in range(before, len(games) - after + 1):
            if n in dismissals.get(key, {}):
                treated.append((key, n, window(games, n, before, after)))
                continue
            last = n + after - 1 if exclude_future else n
            if not any(n - before < c <= last for c in everything.get(key, {})):
                pool.append((key, n, window(games, n, before, after)))
    feats = ("form", "season", "stage")
    sd = {f: st.pstdev(w[f] for _, _, w in pool) for f in feats}
    events = []
    for key, n, w in treated:
        ranked = sorted((sum(((w[f] - c[f]) / sd[f]) ** 2 for f in feats), ck, cn)
                        for ck, cn, c in pool if ck != key)
        chosen, seen, closest = [], set(), None
        for _, ck, cn in ranked:  # at most one control per club-season
            if ck not in seen:
                seen.add(ck)
                chosen.append(window(teams[ck], cn, before, after))
                closest = closest if len(chosen) > 1 else (ck, cn)
            if len(chosen) == k:
                break
        events.append({"season": key[0], "team": key[1], "matches_played": n,
                       "coach": dismissals[key][n]["outgoing"] if dismissals[key][n] else "",
                       "closest": closest, "form_before": w["form"], "after": w["post"],
                       "raw_before": w["raw_pre"], "raw_after": w["raw_post"],
                       "control_before": st.fmean(c["form"] for c in chosen),
                       "control_after": st.fmean(c["post"] for c in chosen),
                       "effect": w["post"] - st.fmean(c["post"] for c in chosen)})
    return events


def bootstrap_ci(values, reps=5000, seed=7):
    rng = random.Random(seed)
    means = sorted(st.fmean(rng.choices(values, k=len(values))) for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps)]


def summarise(events):
    effects = [e["effect"] for e in events]
    low, high = bootstrap_ci(effects)
    mean = lambda f: st.fmean(e[f] for e in events)
    return {"events": len(events),
            "before": mean("form_before"), "after": mean("after"),
            "raw_before": mean("raw_before"), "raw_after": mean("raw_after"),
            "naive_gain": mean("after") - mean("form_before"),
            "control_before": mean("control_before"), "control_after": mean("control_after"),
            "control_gain": mean("control_after") - mean("control_before"),
            "effect": st.fmean(effects), "ci_low": low, "ci_high": high,
            "share_beating_controls": st.fmean(e > 0 for e in effects)}


def placebo(teams, everything, dismissals):
    """Treat each event's closest lookalike, whose coach stayed, as if it had
    been the dismissal. Nothing changed at those clubs, so expect about zero."""
    fake = defaultdict(dict)
    for e in study(teams, everything, dismissals):
        key, n = e["closest"]
        fake[key][n] = None
    return summarise(study(teams, everything, fake))


def figure(s, path):
    """Slope chart: dismissed vs. kept coach, before and after."""
    y = lambda v: 330 - (v - 0.5) / 1.0 * 250
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 400" '
             'font-family="Helvetica, Arial, sans-serif">',
             '<rect width="720" height="400" fill="#fff"/>',
             '<text x="40" y="34" font-size="18" font-weight="bold" fill="#1B365D">'
             'Struggling teams recover with or without a new coach</text>',
             '<text x="40" y="56" font-size="12.5" fill="#4A5568">Points per match, adjusted '
             f'for venue and opponent. {s["events"]} Bundesliga dismissals, 2009/10 to 2025/26</text>']
    for v in (0.5, 0.75, 1.0, 1.25, 1.5):
        parts.append(f'<line x1="80" x2="520" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#E2E8F0"/>'
                     f'<text x="70" y="{y(v) + 4:.1f}" font-size="12" text-anchor="end" '
                     f'fill="#4A5568">{v:.2f}</text>')
    a, b = y(s["after"]), y(s["control_after"])
    if abs(a - b) < 18:  # keep the two end labels apart
        mid, sign = (a + b) / 2, 1 if a >= b else -1
        a, b = mid + 9 * sign, mid - 9 * sign
    for name, k0, k1, colour, ly in (("Coach dismissed", "before", "after", "#C2410C", a),
                                     ("Coach kept", "control_before", "control_after", "#1B365D", b)):
        parts.append(f'<line x1="150" x2="450" y1="{y(s[k0]):.1f}" y2="{y(s[k1]):.1f}" '
                     f'stroke="{colour}" stroke-width="3"/>')
        for x, k in ((150, k0), (450, k1)):
            parts.append(f'<circle cx="{x}" cy="{y(s[k]):.1f}" r="5" fill="{colour}"/>')
        parts.append(f'<text x="535" y="{ly + 4:.1f}" font-size="13" font-weight="bold" '
                     f'fill="{colour}">{name}: {s[k1]:.2f}</text>')
    parts += [f'<text x="150" y="365" font-size="13" text-anchor="middle" fill="#1F2933">'
              f'Previous {BEFORE} matches</text>',
              f'<text x="450" y="365" font-size="13" text-anchor="middle" fill="#1F2933">'
              f'Next {AFTER} matches</text>', '</svg>']
    path.write_text("\n".join(parts), encoding="utf-8")


def main():
    teams = build_team_seasons(read("matches.csv"))
    changes = read("coach_changes.csv")
    everything, dismissals = change_points(teams, changes)
    events = study(teams, everything, dismissals)
    main_result = summarise(events)

    sacked = change_points(teams, [c for c in changes if c["manner"].lower().startswith("sacked")])[1]
    checks = {"next 5 matches": dict(after=5), "next 10 matches": dict(after=10),
              "previous 4 matches": dict(before=4), "3 controls": dict(k=3), "10 controls": dict(k=10),
              "controls never dismissed in window": dict(exclude_future=True)}
    robust = {name: summarise(study(teams, everything, dismissals, **kw)) for name, kw in checks.items()}
    robust["sackings only"] = summarise(study(teams, everything, sacked))
    out = {"main": main_result, "robustness": robust,
           "placebo": placebo(teams, everything, dismissals)}
    for label, group in (("first half of season", [e for e in events if e["matches_played"] <= 17]),
                         ("second half of season", [e for e in events if e["matches_played"] > 17])):
        out.setdefault("exploratory", {})[label] = summarise(group)

    res = ROOT / "results"
    res.mkdir(exist_ok=True)
    rounded = json.loads(json.dumps(out), parse_float=lambda v: round(float(v), 3))
    (res / "summary.json").write_text(json.dumps(rounded, indent=2) + "\n", encoding="utf-8")
    with open(res / "events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, [k for k in events[0] if k != "closest"], extrasaction="ignore")
        w.writeheader()
        w.writerows({k: round(v, 3) if isinstance(v, float) else v for k, v in e.items()} for e in events)
    figure(main_result, res / "recovery.svg")

    show = lambda n, s: print(f"{n:38s} n={s['events']:3d}  naive {s['naive_gain']:+.2f}  "
                              f"effect {s['effect']:+.2f}  95% CI [{s['ci_low']:+.2f}, {s['ci_high']:+.2f}]")
    show("MAIN", main_result)
    for n, s in {**robust, **out["exploratory"], "placebo": out["placebo"]}.items():
        show(n, s)


if __name__ == "__main__":
    main()
