# Does replacing the leader work?

Evidence from 17 Bundesliga seasons (2009/10 to 2025/26): 5,202 matches and 94 coach dismissals.

When results slump, boards replace the person in charge. Football is a rare place to test that decision, because performance is measured every week and the date of every dismissal is public.

![Points per match before and after, dismissed vs. kept coach](results/recovery.svg)

## Findings

| | Previous 6 matches | Next 8 matches | Gain |
|---|---|---|---|
| Coach dismissed | 0.65 | 1.26 | **+0.61** |
| Coach kept, similar slump | 0.67 | 1.11 | **+0.44** |

*Points per match, adjusted for home advantage and opponent strength.*

- **Most of the recovery would have happened anyway.** Similar teams that kept their coach regained 0.44 of the 0.61 points, about 72%.
- **The dismissal adds a small amount:** +0.15 points per match (95% interval +0.05 to +0.25), or about 1.2 points over eight matches.
- **That estimate is fragile.** If comparison clubs that dismissed their coach during the next eight matches are left out, it falls to +0.07 and zero cannot be ruled out (-0.03 to +0.16). That check leans against dismissal, because it removes clubs whose slump continued.

[DECISION_MEMO.md](DECISION_MEMO.md) turns this into advice for a board.

## Method

1. Find every coach who was sacked or left by mutual consent mid-season. Interim coaches and resignations are excluded.
2. Adjust each result for venue and opponent strength (linear regression).
3. Match each dismissal to the five most similar moments, in other club-seasons, where the coach stayed. Similarity uses recent form, season form and stage of the season.
4. Compare points over the next eight matches. Intervals come from a 5,000-draw bootstrap over dismissals.

The windows, the number of matches and the definition of a dismissal were set before the results were seen.

**Is the method trustworthy?** The tests run it on 24 simulated leagues where coaches have no effect. A simple before/after comparison reports a gain of about +0.60; this method averages -0.01. It also recovers an effect planted on purpose. A placebo on the real data gives +0.03 (-0.06 to +0.13).

## Limits

- This is observational. Injuries, transfers and dressing-room conflict are not measured, so the estimate is not proof of cause.
- Dismissals in the first six or last eight matches are left out, because there is not enough data on one side.
- The interval does not reflect that some comparison moments are reused.
- The early/late season split in `summary.json` is exploratory.
- Football coaches are not chief executives. Carry the reasoning over to business, not the numbers.

## Run it

Python 3.9+, no packages needed.

```bash
python3 analysis.py              # about 4 seconds, writes results/
python3 -m unittest test_study   # calibration and data checks
python3 fetch_data.py            # optional: download the data again
```

## Data

- Match results: [OpenLigaDB](https://www.openligadb.de/) (ODbL)
- Coach changes: the "Managerial changes" tables in Wikipedia's Bundesliga season articles (CC BY-SA 4.0)

The code is MIT licensed. The files in `data/` keep their sources' licences.
