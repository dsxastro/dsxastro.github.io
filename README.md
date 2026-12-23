# DSX — Dipping Stars Catalogue

A public catalogue of **aperiodic deep occulters**: stars whose light drops by at least
0.50 magnitude, for more than one day, without repeating on a period.

**Site:** https://dsxastro.github.io · **Contact:** dsx.catalogue@gmail.com

**DOI (all versions):** [`10.5281/zenodo.25583472`](https://doi.org/10.5281/zenodo.25583472) · **DOI (v1.4):** [`10.5281/zenodo.25583473`](https://doi.org/10.5281/zenodo.25583473)
Archived on Zenodo (CERN), registered with DataCite. Data licence: CC BY 4.0.

Every record is a **screened candidate, not a confirmed discovery**. Records are selected by a
fixed, published filter, then accepted by a human. Nothing is published automatically.

---

## The filter

Ten criteria on public ZTF photometry. Three of them are vetoes: failing one drops the candidate
whatever its score. A candidate reaches the human review page only if all three vetoes pass **and**
the score is at or above **7 of 10**.

| # | Criterion | Threshold | Role |
|---|---|---|---|
| 1 | Dip depth | ≥ 0.50 mag | veto |
| 2 | Event duration | > 1.00 day | veto |
| 3 | Non-periodic | false-alarm probability ≥ 0.01 in both bands | veto |
| 4 | Repeated events | ≥ 2 events total, ≥ 1 in each band | point |
| 5 | Usable cadence | ≥ 10 valid points in both bands | point |
| 6 | Achromatic pair | ≥ 1 contemporaneous pair within 0.10 mag | point |
| 7 | Photometric precision | median magnitude error ≤ 0.10 mag, both bands | point |
| 8 | Unsaturated | neither band flagged saturated | point |
| 9 | Complete retrieval | no survey band retrieval error | point |
| 10 | Period-search coverage | ≥ 20 valid points in both bands | point |

The **internal quality score** is the number of criteria satisfied, out of 10. It is **not a
probability**. A duplicate position — already catalogued within 10 arcseconds — is refused at
acceptance, before anything is written.

---

## `catalogue.csv` — 20 columns

| Column | Meaning |
|---|---|
| `seq` | Permanent record number, `DSX-YYYY-NNNN`. Never reused, never renumbered. |
| `id` | Position designation, `DSX JHHMMSS±DDMMSS`. |
| `ra`, `dec` | Position in decimal degrees (J2000). |
| `dip_depth` | Maximum dip depth, magnitudes. |
| `dip_duration` | Maximum event duration, days. |
| `depth_err` | 1σ photometric error of the survey points at dip minimum. Not a formal fit error. |
| `n_events` | Number of independent fading events detected. |
| `class` | Type: `unclassified`, `Young-star dust dip`, `VY Scl low state`, `RCB blue decline`, `Planetesimal debris`, `Other aperiodic dip`. |
| `class_by` | Person credited for the classification proposal. |
| `class_date` | Date the type was written. |
| `tier` | `1` = discovery-tier, `2` = previously published (cross-match). |
| `score` | Internal quality score, out of 10. |
| `verified_by` | Named independent confirmation (spectrum, published study). Empty means not verified. |
| `source` | Where the record came from: `Public submission`, `Literature`, or a catalogue name. |
| `wise_excess` | Reserved. |
| `submitted_by` | Person who submitted the position. |
| `literature_discoverer` | Discoverer credited **inside** the published source, for Tier 2 records. |
| `date` | Date accepted into the catalogue. |
| `status` | `accepted` or `withdrawn`. A withdrawn record stays in the file, with its reason logged. |

---

## Credit policy

- A **submitted** position credits the person who submitted it.
- A record found in a **published catalogue** credits **the person named inside that catalogue**,
  never the catalogue itself and never DSX. The source is stated on the record page.
- A Tier 2 record carries the line *"previously published by X, per source Y — DSX claims no
  discovery for this object."*
- Type attribution is credited separately (`class_by`), and the accepting maintainer is recorded in
  the classification log.

---

## Types are human, and provisional

The type is an **interpretation** written by the maintainer, with a written justification. A record
can stay `unclassified` indefinitely — that is an honest state, not a defect. Anyone may propose a
type through the pre-filled email on the record page; if the proposal holds, the proposer is named
on the record.

---

## Corrections

Records are never silently deleted. An error becomes `status: withdrawn`, with the reason, the date
and (if given) the name of the person who reported it. See `report.html`.

---

## Data and licence

Photometry: public ZTF light curves via the NASA/IPAC Infrared Science Archive, standard artefact
mask. Astrometry: public Gaia catalogues. Literature cross-match: VSX.
DSX is independent and unaffiliated with ZTF, Gaia, IRSA or VSX.

Data licence: **CC BY 4.0** (`LICENSE-DATA`). Code licence: **MIT** (`LICENSE`).
Cite using `CITATION.cff`.

---

## Limits of this catalogue

- **Magnitude window.** ZTF saturates above **G ≈ 14.5**; brighter dippers produce no usable data and
  cannot enter the catalogue. Records cluster between magnitude 14 and 17. This is a selection effect,
  not a claim that bright dippers do not exist.
- **Cadence.** ZTF samples roughly every three days; events shorter than one day are excluded by design,
  and dips falling inside observing gaps are invisible.
- **Periodicity.** The veto means *no periodicity detected within the available baseline (~900 days)*.
  A period longer than the baseline can pass. It is a statement about the data, not a proof of aperiodicity.
- **Photometry only.** No spectra. A type is an interpretation of a light curve, never a spectral class.
- **Single pipeline.** One reduction, one filter, one score. The internal quality score is **not calibrated
  against a labelled sample**, so no false-positive rate is claimed; the 7/10 threshold is a working choice.
- **Blending.** Survey pixels are ~1″ wide; in crowded fields two stars can share a light curve.

## Privacy

Collected: position, measurements, and — with the consent box on the form — the submitter's name and email.
Published: the record, its measurements, the submitter's name only with consent, the type proposer, and the
discoverer credited by a source catalogue for Tier 2 records.
**Email addresses are never published** and stay in the private queue.
To have a name removed or replaced, write to dsx.catalogue@gmail.com; handled within 30 days, without
justification. The record stays, the name goes. Records are published under CC BY 4.0.
