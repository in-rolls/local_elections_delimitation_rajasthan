# Rajasthan Delimitation vs. LGD: Plain-English Summary & Analysis Guide

This note summarizes how Rajasthan's official Gazette Gram Panchayat (GP)
delimitation tables (`2014` and `2025`) compare against the
December 2026 Local Government Directory (LGD) snapshot in [in-rolls/lgd](https://github.com/in-rolls/lgd/tree/7a8ae86fb4a55f3f8ac570508c7cf2bbd3d4d542/data/release)
(`14,461` active Rajasthan GPs across `41` districts).

Reproducible code: [`scripts/tally_with_lgd.py`](../scripts/tally_with_lgd.py)
writes match tables and a summary to `build/lgd_tally/`. After installing
`requirements.txt`, run `python scripts/tally_with_lgd.py --lgd-dir ../lgd/data/release`
with the linked release files. The script skips the 2019 extraction.

---

## TL;DR

1. **Village counts agree more often for the recent Gazette.** Among the
   6,884 November 2025 entries with candidate LGD links, **5,442 (79.1%)**
   have the same number of distinct normalized village names as their match.
2. **The 2014 comparison gives a different picture.** Just **90 of 1,113
   matched entries (8.1%)** have equal counts. On average, **30.3%** of
   each matched entry's village names have a counterpart in its LGD list.
   Boundary changes, OCR and linkage errors can all affect these figures.
3. **LGD flags more changes among linked codes.** Of the 1,096 LGD codes
   linked to 2014 entries, **87.2%** had a recorded 2013–2017 boundary
   event, against **15.0%** of the other codes. Across 2013–2026, roughly
   **40%** of active Rajasthan GPs had no recorded boundary change.

---

## What the 2025 lists show

Across 41 districts, the [9,574 extracted rows](../data/processed/gp_2025_delim_processed.parquet)
include 6,147 old GP names and 9,472 new GP names, a difference of 3,325
before deduplication. Four rows lack both names. Of the 6,049 rows with both
names, 5,282 (87.3%) list fewer villages, 394 (6.5%) the same number and
373 (6.2%) more. For example, `कुकडाखेडा` in Gogunda, Udaipur goes from
4 to 5. Equal counts alone cannot tell us whether villages were exchanged.

Of the 98 rows with only an old GP name, 83 have at least one village name
that appears in a new list in the same district and Panchayat Samiti (exact
text after trimming spaces). The remaining 15 have no such match. Confirming
a merger or urbanization requires checking the notifications.

---

## Detailed Tally vs. December 2026 LGD

Devanagari names are matched to LGD English names within district using
`indic_transliteration` (Devanagari → ITRANS) collapsed to a consonant-skeleton
phonetic key (handling Hindi schwa deletion and vowel-length/aspiration
variants) plus `rapidfuzz` (`fuzz.ratio >= 84`). For 2014, the 8 districts
created in 2023 are mapped back to their 2014 parent districts.

| Metric (vs. Dec 2026 LGD, `14,461` Rajasthan GPs) | 2014 Gazette (`old_gp`, pre-2015) | 2025 Gazette (`new_gp`, post-Nov 2025) |
| --- | ---: | ---: |
| Gazette keys with candidate links | 1,113 / 1,481 (**75.2%**) | 6,884 / 9,454 (**72.8%**) |
| Unique `lgd_gp_code`s matched | 1,096 | 6,583 |
| LGD codes with boundary events, linked vs. other | **87.2%** vs. 15.0% (2013–17) | **43.5%** vs. 20.2% (2023–26) |
| Mean village recall vs. Dec 2026 LGD crosswalk | **30.3%** | **76.45%** |
| Equal counts of distinct normalized names | **8.1%** | **79.1%** |

In 2025, count agreement was **2,253/2,788 (80.8%)** without a recorded
2018–26 boundary event and **3,189/4,096 (77.9%)** with one. The event
window includes years before the Gazette.

The 2014 key combines district and GP name, so it can pool namesakes in
different blocks. In 2025 the key also includes Panchayat Samiti (block).
For 17 repeated 2025 keys, the tally uses the first row and flags the key
(`repeated_gazette_key`). The creation comparison requires a blank old name
on every row for that key. Neither wave uses block to select the LGD code.
Name ties can depend on LGD row order. In 2025, 577 linked entries share
a code with another entry (`shared_lgd_code`). Check block and village IDs
before treating these links as council histories.

Recall is the share of distinct normalized Gazette village names with an
exact or fuzzy match (score at least 85) in the linked LGD list. Multiple
names may match the same LGD name. Each linked entry with two nonempty
lists gets equal weight, regardless of village count. These comparisons
exclude 368 unmatched 2014 entries and 2,570 unmatched 2025 entries.
They measure name agreement, so they cannot establish statewide village
retention or validate individual links.

---

## When Does Delimitation Matter for Empirical Analysis?

| Analysis type | Example | Risk from using current LGD alone | Recommended safeguard |
| --- | --- | --- | --- |
| **Same-term GP-level spending/governance** | 2015 election → 2015–19 MNREGA total spending | **Low** (same boundaries during term), *except* attrition if abolished GPs fail to match 2026 LGD | Match election $t$ directly to outcome $t$ (don't drop GPs absent from 2026 LGD) |
| **Per-capita outcomes & covariate balance** | 2015 MNREGA per capita; 2011 Census/SECC balance | **Medium–High**: shrinking a split GP's village list inflates per-capita spending and understates baseline size | Use total/log spending as primary; check unchanged GPs (`is_boundary_unchanged_2013_2026`) and Gazette village lists |
| **Long-term village outcomes** | 2010 or 2015 quota → 2020 Antyodaya facilities | **High**: drops carved-out treated villages and mixes treated/control villages after reassignments | Stratify by unchanged vs. split GPs; reconstruct historical GP→village map from Gazettes |
| **Next-election panels ($t \to t+1$)** | `quota_representation` (2015 → 2020 incumbency) | **High**: a 2019 delimitation sits *between* $t$ and $t+1$, moving voters and incumbents across GPs | Report unchanged GPs separately as the cleanest estimate; check that quota $t$ does not predict delimitation |
