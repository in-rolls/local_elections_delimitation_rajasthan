#!/usr/bin/env python3
"""Tally Rajasthan 2014 and 2025 Gazette delimitation tables against
the canonical LGD snapshot (in-rolls/lgd).

Measures:
1. Phonetic Devanagari->Latin linkage rates (indic_transliteration + rapidfuzz)
   from each Gazette wave to active LGD Gram Panchayats.
2. Agreement between Gazette-listed delimitations and LGD's PRI transaction log
   (n_boundary_events_2013_2017, 2018_2022, 2023_2026).
3. Village-level membership overlap between 2014/2025 Gazette village lists and
   current LGD village-to-GP crosswalk (split by whether LGD logs later changes).
"""

import argparse
import json
import re
from pathlib import Path

import pandas as pd
from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate
from rapidfuzz import fuzz, process

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LGD_DIR = REPO_ROOT.parent / "lgd" / "data" / "release"
OUT_DIR = REPO_ROOT / "build" / "lgd_tally"

# Map 2023-split Rajasthan districts & spelling variants to 2014 parent districts.
PARENT_DIST_2014 = {
    "balotra": "barmer",
    "beawar": "ajmer",
    "deeg": "bharatpur",
    "didwanakuchaman": "nagaur",
    "kotputlibehror": "jaipur",
    "khairthaltijara": "alwar",
    "phalodi": "jodhpur",
    "salumbar": "udaipur",
    "chittorgarh": "chittorgarh",
    "chittaurgarh": "chittorgarh",
    "dhaulpur": "dholpur",
    "jalor": "jalore",
    "jhunjhunun": "jhunjhunu",
    "ganganagar": "ganganagar",
    "sriganganagar": "ganganagar",
}

# Explicit Hindi -> English district mapping for all 41 2025 Rajasthan districts.
DIST_HI_TO_EN = {
    "अजमेर": "ajmer",
    "अलवर": "alwar",
    "उदयपुर": "udaipur",
    "करौली": "karauli",
    "कोटा": "kota",
    "कोटपूतली-बहरोड़": "kotputlibehror",
    "खैरथल-तिजारा": "khairthaltijara",
    "चूरू": "churu",
    "चित्तौड़गढ़": "chittorgarh",
    "जयपुर": "jaipur",
    "जालोर": "jalore",
    "जैसलमेर": "jaisalmer",
    "जोधपुर": "jodhpur",
    "झालावाड़": "jhalawar",
    "झुझुनूँ": "jhunjhunu",
    "टोंक": "tonk",
    "डीग": "deeg",
    "डीडवाना-कुचामन": "didwanakuchaman",
    "डूंगरपुर": "dungarpur",
    "दौसा": "dausa",
    "धोल्पुर": "dholpur",
    "नागौर": "nagaur",
    "प्रतापगढ": "pratapgarh",
    "पाली": "pali",
    "फलौदी": "phalodi",
    "बांरा": "baran",
    "बाँसवाड़ा": "banswara",
    "बाड़मेर": "barmer",
    "बालोतरा": "balotra",
    "बीकानेर": "bikaner",
    "बूंदी": "bundi",
    "ब्यावर": "beawar",
    "भरतपुर": "bharatpur",
    "भीलवाड़ा": "bhilwara",
    "राजसमन्द": "rajsamand",
    "श्रीगंगानगर": "ganganagar",
    "सवाईमाधोपुर": "sawaimadhopur",
    "सलूम्बर": "salumbar",
    "सिरोही": "sirohi",
    "सीकर": "sikar",
    "हनुमानगढ़": "hanumangarh",
}


def norm_en(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def phonetic_key(text: str) -> str:
    """Convert Devanagari or Latin name into a coarse Indian phonetic ASCII key.

    Uses ITRANS for Devanagari, collapses aspiration/vowel-length variants, and
    strips short schwa 'a' between consonants (preserving long 'aa'/'A') so
    Devanagari transliterations match LGD English spellings.
    """
    s = str(text or "").strip()
    if not s:
        return ""
    is_dev = bool(re.search(r"[\u0900-\u097F]", s))
    if is_dev:
        s = transliterate(s, sanscript.DEVANAGARI, sanscript.ITRANS)
        # Preserve long A (आ) as placeholder before dropping inherent schwa 'a'.
        s = s.replace("A", "AA")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "", s)
    replacements = [
        ("aa", "a"),
        ("ee", "i"),
        ("ii", "i"),
        ("oo", "u"),
        ("uu", "u"),
        ("sh", "s"),
        ("kh", "k"),
        ("gh", "g"),
        ("chh", "ch"),
        ("jh", "j"),
        ("th", "t"),
        ("dh", "d"),
        ("ph", "f"),
        ("bh", "b"),
        ("w", "v"),
        ("y", "i"),
        ("z", "j"),
        ("q", "k"),
        ("c", "k"),
    ]
    for old, new in replacements:
        s = s.replace(old, new)
    s = re.sub(r"(.)\1+", r"\1", s)
    if len(s) > 3 and s.endswith("a"):
        s = s[:-1]
    return s


def consonant_skeleton(text: str) -> str:
    """Drop internal 'a' vowels from phonetic_key to handle Hindi schwa deletion."""
    k = phonetic_key(text)
    if len(k) <= 3:
        return k
    return k[0] + k[1:].replace("a", "")


def match_names_to_lgd(
    query_df: pd.DataFrame,
    lgd_df: pd.DataFrame,
    dist_col: str,
    hi_col: str,
    en_col: str | None = None,
    threshold: float = 86.0,
) -> pd.DataFrame:
    """Find candidate LGD links within district by name."""
    lgd_by_dist: dict[
        str, tuple[list[str], list[int], dict[str, int], dict[str, int]]
    ] = {}
    for d, grp in lgd_df.groupby(dist_col):
        pkeys = grp["gp_phon"].tolist()
        codes = grp["lgd_gp_code"].tolist()
        exact_phon = dict(zip(pkeys, codes))
        exact_en = dict(zip(grp["gp_en_norm"].tolist(), codes))
        lgd_by_dist[d] = (pkeys, codes, exact_phon, exact_en)

    matched_codes: list[str | None] = []
    match_methods: list[str] = []
    match_scores: list[float] = []

    for row in query_df.itertuples(index=False):
        d = getattr(row, dist_col)
        hi_val = getattr(row, hi_col) or ""
        en_val = getattr(row, en_col) if en_col else ""
        q_phon = consonant_skeleton(hi_val)
        q_en = norm_en(en_val) if en_val else ""
        q_en_phon = consonant_skeleton(en_val) if en_val else ""

        bucket = lgd_by_dist.get(d)
        if not bucket or (not q_phon and not q_en):
            matched_codes.append(None)
            match_methods.append("unmatched")
            match_scores.append(0.0)
            continue

        pkeys, codes, exact_phon, exact_en = bucket
        if q_phon and q_phon in exact_phon:
            matched_codes.append(str(exact_phon[q_phon]))
            match_methods.append("exact_phonetic")
            match_scores.append(100.0)
            continue
        if q_en and q_en in exact_en:
            matched_codes.append(str(exact_en[q_en]))
            match_methods.append("exact_en")
            match_scores.append(100.0)
            continue
        if q_en_phon and q_en_phon in exact_phon:
            matched_codes.append(str(exact_phon[q_en_phon]))
            match_methods.append("exact_en_phon")
            match_scores.append(100.0)
            continue

        best_code = None
        best_score = 0.0
        for q in (q_phon, q_en_phon):
            if not q:
                continue
            hit = process.extractOne(q, pkeys, scorer=fuzz.ratio)
            if hit and hit[1] > best_score:
                best_score = float(hit[1])
                best_code = str(codes[hit[2]])

        if best_code is not None and best_score >= threshold:
            matched_codes.append(best_code)
            match_methods.append("fuzzy_phon")
            match_scores.append(round(best_score, 1))
        else:
            matched_codes.append(None)
            match_methods.append("unmatched")
            match_scores.append(round(best_score, 1))

    out = query_df.copy().reset_index(drop=True)
    out["lgd_gp_code"] = matched_codes
    out["shared_lgd_code"] = out["lgd_gp_code"].notna() & out["lgd_gp_code"].duplicated(
        keep=False
    )
    out["match_method"] = match_methods
    out["match_score"] = match_scores
    return out


def village_overlap_for_matched(
    matched_gps: pd.DataFrame,
    gazette_villages: dict[tuple[str, ...], set[str]],
    lgd_villages_by_gp: dict[str, set[str]],
    key_columns: list[str],
    lgd_lifecycle: pd.DataFrame,
) -> dict:
    """Compare Gazette village sets against current LGD village sets."""
    lc_map = lgd_lifecycle.set_index("lgd_gp_code")[
        [
            "is_boundary_unchanged_2013_2026",
            "n_boundary_events_2018_2022",
            "n_boundary_events_2023_2026",
        ]
    ].to_dict("index")

    rows = []
    for r in matched_gps.dropna(subset=["lgd_gp_code"]).itertuples(index=False):
        code = str(r.lgd_gp_code)
        g_v = gazette_villages.get(tuple(getattr(r, col) for col in key_columns), set())
        l_v = lgd_villages_by_gp.get(code, set())
        if not g_v or not l_v:
            continue
        # Count Gazette names with exact or fuzzy (>= 85) LGD matches.
        l_list = list(l_v)
        n_hit = 0
        for v in g_v:
            if v in l_v:
                n_hit += 1
            else:
                hit = process.extractOne(v, l_list, scorer=fuzz.ratio)
                if hit and hit[1] >= 85:
                    n_hit += 1
        lc = lc_map.get(code, {})
        changed_later = (lc.get("n_boundary_events_2018_2022", 0) > 0) or (
            lc.get("n_boundary_events_2023_2026", 0) > 0
        )
        rows.append(
            {
                "lgd_gp_code": code,
                "n_gaz_villages": len(g_v),
                "n_lgd_villages": len(l_v),
                "n_matched": n_hit,
                "recall": n_hit / len(g_v),
                "exact_count_match": len(g_v) == len(l_v),
                "changed_2018_2026": changed_later,
            }
        )
    vdf = pd.DataFrame(rows)
    if vdf.empty:
        return {}
    return {
        "n_gps_compared": int(len(vdf)),
        "n_same_village_count": int(vdf["exact_count_match"].sum()),
        "n_changed_18_26": int(vdf["changed_2018_2026"].sum()),
        "n_same_village_count_if_changed_18_26": int(
            (vdf["changed_2018_2026"] & vdf["exact_count_match"]).sum()
        ),
        "mean_village_recall_all": round(float(vdf["recall"].mean()), 4),
        "mean_village_recall_if_unchanged_18_26": (
            round(float(vdf.loc[~vdf["changed_2018_2026"], "recall"].mean()), 4)
            if (~vdf["changed_2018_2026"]).any()
            else None
        ),
        "mean_village_recall_if_changed_18_26": (
            round(float(vdf.loc[vdf["changed_2018_2026"], "recall"].mean()), 4)
            if vdf["changed_2018_2026"].any()
            else None
        ),
        "share_same_village_count_if_unchanged_18_26": (
            round(
                float(vdf.loc[~vdf["changed_2018_2026"], "exact_count_match"].mean()), 4
            )
            if (~vdf["changed_2018_2026"]).any()
            else None
        ),
        "share_same_village_count_if_changed_18_26": (
            round(
                float(vdf.loc[vdf["changed_2018_2026"], "exact_count_match"].mean()), 4
            )
            if vdf["changed_2018_2026"].any()
            else None
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lgd-dir", type=Path, default=DEFAULT_LGD_DIR)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lgd_gp = pd.read_parquet(args.lgd_dir / "lgd_gram_panchayats.parquet")
    lgd_lc = pd.read_parquet(args.lgd_dir / "lgd_gp_lifecycle.parquet")
    lgd_vg = pd.read_parquet(args.lgd_dir / "lgd_village_gp_crosswalk.parquet")

    raj_gp = lgd_gp[lgd_gp["state_code"].astype(str) == "8"].copy()
    raj_lc = lgd_lc[lgd_lc["state_code"].astype(str) == "8"].copy()
    raj_vg = lgd_vg[lgd_vg["state_code"].astype(str) == "8"].copy()
    raj_gp["lgd_gp_code"] = raj_gp["lgd_gp_code"].astype(str)
    raj_lc["lgd_gp_code"] = raj_lc["lgd_gp_code"].astype(str)
    raj_vg["lgd_gp_code"] = raj_vg["lgd_gp_code"].astype(str)

    raj_gp["dist_2025"] = raj_gp["district_name"].fillna("").map(norm_en)
    # Normalize LGD district names to match DIST_HI_TO_EN values.
    dist_2025_fix = {
        "chittaurgarh": "chittorgarh",
        "dhaulpur": "dholpur",
        "jalor": "jalore",
        "jhunjhunun": "jhunjhunu",
        "sriganganagar": "ganganagar",
    }
    raj_gp["dist_2025"] = raj_gp["dist_2025"].replace(dist_2025_fix)
    raj_gp["dist_2014"] = raj_gp["dist_2025"].map(lambda d: PARENT_DIST_2014.get(d, d))
    raj_gp["gp_en_norm"] = raj_gp["gp_name"].fillna("").map(norm_en)
    raj_gp["gp_phon"] = raj_gp["gp_name"].fillna("").map(consonant_skeleton)

    raj_full = raj_gp.merge(
        raj_lc[
            [
                "lgd_gp_code",
                "n_boundary_events_2013_2017",
                "n_boundary_events_2018_2022",
                "n_boundary_events_2023_2026",
                "is_boundary_unchanged_2013_2026",
                "is_ever_created_post_2012",
                "is_ever_split_parent",
            ]
        ],
        on="lgd_gp_code",
        how="left",
    )

    # Build LGD village phonetic sets per GP.
    raj_vg["v_phon"] = raj_vg["village_name"].fillna("").map(consonant_skeleton)
    lgd_v_by_gp = (
        raj_vg[raj_vg["v_phon"] != ""]
        .groupby("lgd_gp_code")["v_phon"]
        .apply(set)
        .to_dict()
    )

    summary: dict = {"lgd_active_rajasthan_gps": int(len(raj_full))}

    # ---------------- WAVE 1: 2014 GAZETTE ----------------
    d14 = pd.read_csv(REPO_ROOT / "data" / "processed" / "gp_2014_delim_processed.csv")
    d14_clean = d14.dropna(subset=["district", "current_gp_name"]).copy()
    d14_clean["dist_2014"] = (
        d14_clean["district"].map(norm_en).map(lambda d: PARENT_DIST_2014.get(d, d))
    )
    d14_clean["gp_hi"] = d14_clean["current_gp_name"].str.strip()
    d14_clean["gp_en"] = d14_clean["gp_goog_translate"].fillna("").str.strip()
    key14 = ["dist_2014", "gp_hi"]
    d14_uniq = d14_clean.drop_duplicates(key14).copy()

    m14 = match_names_to_lgd(
        d14_uniq, raj_full, "dist_2014", "gp_hi", "gp_en", threshold=84.0
    )
    m14.to_parquet(OUT_DIR / "match_2014_to_lgd.parquet", index=False)

    d14_v_map = (
        d14_clean.assign(
            v_phon=d14_clean["old_gp_village_fixed"].fillna("").map(consonant_skeleton)
        )
        .query("v_phon != ''")
        .groupby(key14)["v_phon"]
        .apply(set)
        .to_dict()
    )

    set14 = set(m14["lgd_gp_code"].dropna().astype(str))
    in14 = raj_full["lgd_gp_code"].isin(set14)
    ch1317 = raj_full["n_boundary_events_2013_2017"] > 0

    summary["wave_2014"] = {
        "n_gazette_unique_gps": int(len(m14)),
        "match_methods": m14["match_method"].value_counts().to_dict(),
        "matched_rate": round(float((m14["match_method"] != "unmatched").mean()), 4),
        "unique_lgd_matched": int(len(set14)),
        "lgd_2013_2017_flag_rate_if_in_2014_gazette": round(
            float(ch1317[in14].mean()), 4
        ),
        "lgd_2013_2017_flag_rate_if_not_in_2014_gazette": round(
            float(ch1317[~in14].mean()), 4
        ),
        "confusion_2014_vs_lgd_13_17": {
            "in_gaz_lgd_true": int((in14 & ch1317).sum()),
            "in_gaz_lgd_false": int((in14 & ~ch1317).sum()),
            "not_gaz_lgd_true": int((~in14 & ch1317).sum()),
            "not_gaz_lgd_false": int((~in14 & ~ch1317).sum()),
        },
        "village_overlap_vs_current_lgd": village_overlap_for_matched(
            m14, d14_v_map, lgd_v_by_gp, key14, raj_full
        ),
    }

    # ---------------- WAVE 3: 2025 GAZETTE ----------------
    d25 = pd.read_parquet(
        REPO_ROOT / "data" / "processed" / "gp_2025_delim_processed.parquet"
    )
    d25["dist_2025"] = d25["district_hi"].map(DIST_HI_TO_EN).fillna("")
    key25 = ["dist_2025", "panchayat_samiti_hi", "new_gp_name_hi"]
    named = d25[d25["new_gp_name_hi"].fillna("").str.strip() != ""].copy()
    named["repeated_gazette_key"] = named.duplicated(key25, keep=False)
    # Some repeated keys have both blank and populated old names.
    named["all_old_names_blank"] = named["old_gp_name_hi"].fillna("").str.strip().eq("")
    named["all_old_names_blank"] = named.groupby(key25)[
        "all_old_names_blank"
    ].transform("all")
    d25_new = named.drop_duplicates(key25)
    m25_new = match_names_to_lgd(
        d25_new, raj_full, "dist_2025", "new_gp_name_hi", None, threshold=84.0
    )
    m25_new.to_parquet(OUT_DIR / "match_2025_new_to_lgd.parquet", index=False)

    d25_v_map = {}
    for r in d25_new.itertuples(index=False):
        vs = {
            consonant_skeleton(v)
            for v in str(r.new_gp_villages or "").split(";")
            if v.strip()
        }
        vs.discard("")
        if vs:
            d25_v_map[tuple(getattr(r, col) for col in key25)] = vs

    set25 = set(m25_new["lgd_gp_code"].dropna().astype(str))
    in25 = raj_full["lgd_gp_code"].isin(set25)
    ch2326 = raj_full["n_boundary_events_2023_2026"] > 0

    created25 = m25_new[m25_new["all_old_names_blank"]]
    set25_created = set(created25["lgd_gp_code"].dropna().astype(str))
    in25_created = raj_full["lgd_gp_code"].isin(set25_created)

    summary["wave_2025"] = {
        "n_gazette_new_gps": int(len(m25_new)),
        "match_methods": m25_new["match_method"].value_counts().to_dict(),
        "matched_rate": round(
            float((m25_new["match_method"] != "unmatched").mean()), 4
        ),
        "unique_lgd_matched": int(len(set25)),
        "lgd_2023_2026_flag_rate_if_in_2025_gazette": round(
            float(ch2326[in25].mean()), 4
        ),
        "lgd_2023_2026_flag_rate_if_not_in_2025_gazette": round(
            float(ch2326[~in25].mean()), 4
        ),
        "created_2025_lgd_created_post_2012_rate": (
            round(
                float(raj_full.loc[in25_created, "is_ever_created_post_2012"].mean()), 4
            )
            if in25_created.any()
            else None
        ),
        "confusion_2025_vs_lgd_23_26": {
            "in_gaz_lgd_true": int((in25 & ch2326).sum()),
            "in_gaz_lgd_false": int((in25 & ~ch2326).sum()),
            "not_gaz_lgd_true": int((~in25 & ch2326).sum()),
            "not_gaz_lgd_false": int((~in25 & ~ch2326).sum()),
        },
        "village_overlap_vs_current_lgd": village_overlap_for_matched(
            m25_new, d25_v_map, lgd_v_by_gp, key25, raj_full
        ),
    }

    (OUT_DIR / "tally_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
