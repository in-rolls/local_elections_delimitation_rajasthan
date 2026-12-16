# Rajasthan Delimitation vs. LGD: Plain-English Summary & Analysis Guide

This note summarizes how Rajasthan's official Gazette Gram Panchayat (GP)
delimitation tables (`2014`, `2019`, and `2025`) compare against the live
December 2026 Local Government Directory (LGD) snapshot in `in-rolls/lgd`
(`14,461` active Rajasthan GPs across `41` districts).

Reproducible code: [`scripts/tally_with_lgd.py`](../scripts/tally_with_lgd.py)
(writes match tables to `build/lgd_tally/`).

---

## TL;DR

1. **LGD reflects today's map (2025–2026), not the map from 2010–2015.**
   Roughly **78%–81%** of GPs in the November 2025 Gazette already have the
   exact same village count in December 2026 LGD.
2. **Because Rajasthan repeatedly splits big GPs, today's LGD is a shrunken
   picture of historical GPs.** For parent GPs listed in the 2014 Gazette, only
   **30.3%** of their pre-2014 villages are still under that same GP code in
   December 2026 LGD (and only **8.2%** have the same village count).
3. **LGD's change log mostly flags which GPs changed.** Among 2014 Gazette GPs
   matched to LGD, **87.2%** are flagged as having a 2013–2017 boundary event
   in `lgd_gp_lifecycle.parquet` (vs. **15.1%** of non-Gazette GPs). Across
   2013–2026, roughly **40%** of Rajasthan GPs stayed untouched and **60%**
   were redrawn.
4. **Delimitation is not only splits — 2025 includes real consolidation and
   two-way reshuffling.**

---

## What Happened in 2025 (Splits, Growth, and Consolidation)

Across all **41 districts** (`9,574` GP rows in
[`gp_2025_delim_processed.parquet`](../data/processed/gp_2025_delim_processed.parquet)):

- **Net expansion:** `6,147` existing GPs touched → `9,472` reorganized or
  newly created GPs (**+3,325 net new GPs**).
- **Continuing GPs (`6,049` rows with both old and new GP names):**
  - **5,282 (87.3%) shrank** (lost villages to newly carved GPs)
  - **394 (6.5%) kept the same village count** (swapped villages with neighbors)
  - **373 (6.2%) grew** (absorbed villages from neighboring GPs, e.g.,
    `कुकडाखेडा` in Gogunda, Udaipur grew from 4 → 5 villages)
- **Eliminated GPs (`98` rows with an old GP name and no new GP):**
  - **83 of 98** had villages folded into **other rural GPs** in the same
    Panchayat Samiti — either pure rural mergers (e.g., `थाना` in Rajgarh,
    Alwar) or partial urbanization where the city edge became urban and the
    leftover rural hamlets were absorbed by neighboring GPs (e.g., `मटून` and
    `सीसारमा` in Girwa, Udaipur).
  - **15 of 98** vanished completely from rural GPs (fully urbanized, e.g.,
    `सापेटिया`/`सुखेर` and `बेदलाखुर्द` near Udaipur; `सबरामपुरा` near Jaipur).

---

## Detailed Tally vs. December 2026 LGD

Devanagari names are matched to LGD English names within district using
`indic_transliteration` (Devanagari → ITRANS) collapsed to a consonant-skeleton
phonetic key (handling Hindi schwa deletion and vowel-length/aspiration
variants) plus `rapidfuzz` (`fuzz.ratio >= 84`). For 2014, the 8 districts
created in 2023 are mapped back to their 2014 parent districts.

| Metric (vs. Dec 2026 LGD, `14,461` Rajasthan GPs) | 2014 Gazette (`old_gp`, pre-2015) | 2025 Gazette (`new_gp`, post-Nov 2025) |
| --- | ---: | ---: |
| Unique Gazette GPs matched to LGD | 1,113 / 1,481 (**75.2%**) | 6,884 / 9,454 (**72.8%**) |
| Unique `lgd_gp_code`s matched | 1,096 | 6,583 |
| Flagged in LGD PRI change log (same period) | **87.2%** (vs. 15.1% non-Gazette) | **43.5%** (vs. 20.2% non-Gazette) |
| Mean village recall vs. Dec 2026 LGD crosswalk | **30.3%** | **76.6%** |
| Exact same village count as Dec 2026 LGD | **8.2%** | **78.2%–81.1%** |

---

## When Does Delimitation Matter for Empirical Analysis?

| Analysis type | Example | Risk from using current LGD alone | Recommended safeguard |
| --- | --- | --- | --- |
| **Same-term GP-level spending/governance** | 2015 election → 2015–19 MNREGA total spending | **Low** (same boundaries during term), *except* attrition if abolished GPs fail to match 2026 LGD | Match election $t$ directly to outcome $t$ (don't drop GPs absent from 2026 LGD) |
| **Per-capita outcomes & covariate balance** | 2015 MNREGA per capita; 2011 Census/SECC balance | **Medium–High**: shrinking a split GP's village list inflates per-capita spending and understates baseline size | Use total/log spending as primary; check unchanged GPs (`is_boundary_unchanged_2013_2026`) and Gazette village lists |
| **Long-term village outcomes** | 2010 or 2015 quota → 2020 Antyodaya facilities | **High**: drops carved-out treated villages and mixes treated/control villages after reassignments | Stratify by unchanged vs. split GPs; reconstruct historical GP→village map from Gazettes |
| **Next-election panels ($t \to t+1$)** | `quota_representation` (2015 → 2020 incumbency) | **High**: a 2019 delimitation sits *between* $t$ and $t+1$, moving voters and incumbents across GPs | Report unchanged GPs separately as the cleanest estimate; check that quota $t$ does not predict delimitation |
