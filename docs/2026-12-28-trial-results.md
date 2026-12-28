# Results of the trial

28 December 2026. 17 squares, 6,533 outlines. Plan and pass limits: [trial design](2026-12-28-trial-design.md).
Repeat with the code of the git tag `trial`: `python -m roofs.trial` and `python -m roofs.report ../ljubljana-driver`.

## Against the limits set beforehand

| Limit | Result | |
|---|---|---|
| 90% of buildings with an outline on the scan get a model | 5,908 of 5,945 (99.4%) | passed |
| 85% of models within 0.5 m of the scan, by Roofer's root mean square | 45% | **failed** |
| Control within 0.2 m of the earlier models for 95% of buildings | top 97.4%, middle 96.5%, ground 98.1% | passed |

The second limit was set without checking it on models known to be good. The earlier Ljubljana models, which Sightline uses, fail it
too (32 to 65% per square in the nine squares looked at). The square weighs chimneys, dormers and stray points heavily.

A direct measure was therefore added *after* seeing that result: the difference in height between model and scan on cells of half a
metre, without the outer metre of the roof. By it, 99.6% of 5,737 buildings are typically (median) within 0.5 m. The earlier
Ljubljana models score the same as the new ones on the control square (0.09 m, 99.8% and 99.7%). It uses the scan the models were made from, so it
shows how well Roofer follows the scan, not how right the scan is. 207 outlines on the scan were too small to measure or had too few points.

## By place

| | Kranj | Piran | Bovec | Cirkulane | Ljubljana |
|---|---|---|---|---|---|
| Squares | 4 | 4 | 4 | 4 | 1 |
| Outlines | 2,262 | 1,802 | 1,005 | 548 | 916 |
| On the scan | 2,039 | 1,634 | 938 | 479 | 855 |
| Modelled, of those | 2,018 | 1,625 | 935 | 477 | 853 |
| Typical difference in height, middle building | 0.09 m | 0.07 m | 0.14 m | 0.11 m | 0.09 m |
| Within 0.5 m by Roofer's root mean square | 57% | 26% | 52% | 70% | 33% |
| Recorded height within 2 m of the model | 88% | 73% | 87% | 73% | 80% |
| Fetched, of the size of the scan files | 534 of 637 MB | 336 of 406 MB | 836 of 1,734 MB | 587 of 1,113 MB | 144 of 154 MB |
| Roofer | 212 s | 34 s | 31 s | 18 s | 106 s |

## What it says

- **Outlines.** 588 (9%) have building points on less than half of them: underground, demolished, or not seen as a building in the scan.
  66 of these have a model all the same, which needs the mark "uncertain". 283 groups of building points have no outline.
  The national file of above-ground outlines should help with the first; it has not been tried.
- **Recorded heights** are over 3 m too low for 8.5% of the buildings compared, and over 3 m too high for 2.3%.
- **Download.** Fetching parts saves little in towns (6 to 17%) and about half in the countryside. Squares with under 25 buildings needed
  2 to 23% of the file. Applied to the number of outlines in each square of the country: 1.2 to 1.8 TB. The tenth of the
  squares missing from the open copy come on top, whole, at 0.7 to 0.9 TB. So 1.9 to 2.7 TB, which fits the earlier estimate of 2.4 TB.
- **Time.** 61 ms per building in Roofer, so about 20 hours for 1.19 million buildings on this laptop. The download decides: at the
  1.6 MB/s or so seen here, 2 to 3 weeks.
- **Size.** Sightline's files: 0.75 MB here, so about 140 MB for the country. CityJSON: 26 MB here, so about 4.7 GB before compression.

## Found on the way

- One outline with a spike 8 mm wide made Roofer drop all 1,148 buildings of a square and still report success. Outlines are now
  rounded to whole centimetres, and a run stops if any building is missing. A national run should instead set such a square aside and go on.
- Roofer also calls skipped buildings a success; the report does not.
- Corrected afterwards: the report at first counted 74 models without any roof surface, 36 of them on the scan, as models.

## Before a national run

1. The GURS file of above-ground outlines, downloaded by hand, tried on these same squares.
2. Marks for measured, uncertain and failed models.
3. A way to fetch the squares missing from the open copy.
4. A decision on the rented server.
