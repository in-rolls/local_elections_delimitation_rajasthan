from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
PARQUET_2025 = REPO_ROOT / "data" / "processed" / "gp_2025_delim_processed.parquet"
CSV_2025 = REPO_ROOT / "data" / "processed" / "gp_2025_delim_processed.csv"


def test_2025_gazette_coverage_and_invariants() -> None:
    assert PARQUET_2025.exists()
    assert CSV_2025.exists()

    df = pd.read_parquet(PARQUET_2025)
    assert len(df) == 9574
    assert df["district_hi"].nunique() == 41
    assert (df["district_hi"].fillna("").str.strip() == "").sum() == 0
    assert (df["panchayat_samiti_hi"].fillna("").str.strip() == "").sum() == 0
    assert df["panchayat_samiti_hi"].nunique() >= 330

    old_ok = df["old_gp_name_hi"].fillna("").str.strip() != ""
    new_ok = df["new_gp_name_hi"].fillna("").str.strip() != ""
    assert old_ok.sum() >= 6100
    assert new_ok.sum() >= 9400
    assert (new_ok.sum() - old_ok.sum()) >= 3300

    # Verify Udaipur page 2 (Gogunda PS) has all 7 rows including sl_no 2 (newly created GP).
    ud_p2 = df[(df["district_hi"] == "उदयपुर") & (df["page"] == 2)]
    assert list(ud_p2["sl_no"]) == ["1", "2", "3", "4", "5", "6", "7"]
    row2 = ud_p2[ud_p2["sl_no"] == "2"].iloc[0]
    assert row2["old_gp_name_hi"] == ""
    assert row2["new_gp_name_hi"] == "मादडी"
    assert int(row2["n_new_villages"]) == 4
