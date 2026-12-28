# Measured roofs for all of Slovenia: design and trial

Status: 28 December 2026. The plan was agreed in conversation. Items marked **(my call)** were settled while writing.

## Why

Sightline checks from where the sun, moon or a subject can be seen, so it needs real building heights and roof shapes. It has them
for Ljubljana. Nobody offers finished models of the whole country for download, so we would make them from the state's laser scan.
GURS is having its own made; if they are published, they can replace steps 2 and 3 below.

## The pipeline

The country is about 21,400 squares of 1 km². Each square is worked on alone, so a run can stop and go on.

1. **Outlines** of buildings, one national file.
2. **Scan**: only the parts of the scan around buildings, from Flai's open copy.
3. **Roofs**: Roofer v1.1.0-beta.2, LoD 2.2.
4. **Check** each model against the scan and the recorded height: measured, uncertain or failed.
5. **Pack**: Sightline's roof files, and CityJSON for others.
6. **Clean up**: delete the scan, keep the models.

A building belongs to the square its middle lies in, so none is made twice.

## Approaches

| | Trade-off |
|---|---|
| At home | Free, but about 2.4 TB at 1.1 MB/s is weeks |
| **Rented server near the data** (agreed for the national run) | Costs money, takes days |
| GitHub's free machines | Free, but heavy use can get an account restricted |

The trial runs at home.

## The trial

17 squares: 4 in Kranj (town), 4 around Piran (dense old town, coast), 4 in Bovec (mountains), 4 around Cirkulane in Haloze (scattered
houses, old records), and 1 in the centre of Ljubljana that we already have, as a control.

It answers:

1. **Download**: how much per square, and how much is saved by fetching only parts?
2. **Time**: how long per square and per building?
3. **Quality**: how many buildings get a model, and how far are models from the scan?
4. **Outlines**: how well do they lie on the scan, above all in the countryside? How many buildings in the scan have no outline?
5. **Size** of the finished files.
6. **Control**: does fetching only parts give the same Ljubljana models as the full scan did?

It is good enough to go on if **(my call)**: at least 90% of buildings with an outline on the scan get a model, at least 85% of those are
typically within 0.5 m of the scan (root mean square), and the control matches the earlier models within 0.2 m for 95% of buildings.

## Limits

- Outlines come from EUBUCCO v0.2, because GURS refuses scripts and its file has to be downloaded by hand. EUBUCCO copies GURS's
  outlines, but its licence (ODbL) has a share-alike rule. **Nothing made with it is published.** The national run uses the GURS file.
- These outlines may include underground garages. The GURS file with above-ground outlines should not.
- Nothing is uploaded, and no server is rented.

## Sources

Scan: Geodetska uprava Republike Slovenije, CLSS 2023-2025, CC BY 4.0, copy by Flai (`open-lidar-data`).
Outlines and recorded heights: EUBUCCO v0.2, ODbL 1.0, from GURS and others.
