import json

import pandas as pd
import pytest

from scripts import tally_with_lgd as tally


@pytest.mark.parametrize("reverse", [False, True])
def test_namesakes_keep_their_own_village_lists(tmp_path, monkeypatch, reverse):
    gazette = pd.read_parquet("data/processed/gp_2025_delim_processed.parquet")
    rows = gazette[
        (gazette.district_hi == "उदयपुर") & (gazette.new_gp_name_hi == "मादडी")
    ]
    assert sorted(rows.n_new_villages) == [2, 4]
    if reverse:
        rows = rows.iloc[::-1]
    code = "42"
    lgd = pd.DataFrame(
        {
            "state_code": [8],
            "lgd_gp_code": [code],
            "district_name": ["Udaipur"],
            "gp_name": ["मादडी"],
            "n_boundary_events_2013_2017": [0],
            "n_boundary_events_2018_2022": [0],
            "n_boundary_events_2023_2026": [0],
            "is_boundary_unchanged_2013_2026": [True],
            "is_ever_created_post_2012": [False],
            "is_ever_split_parent": [False],
        }
    )
    lgd[["state_code", "lgd_gp_code", "district_name", "gp_name"]].to_parquet(
        tmp_path / "lgd_gram_panchayats.parquet"
    )
    lgd.to_parquet(tmp_path / "lgd_gp_lifecycle.parquet")
    villages = rows.loc[rows.n_new_villages == 4, "new_gp_villages"].item().split(";")
    pd.DataFrame(
        {"state_code": 8, "lgd_gp_code": code, "village_name": villages}
    ).to_parquet(tmp_path / "lgd_village_gp_crosswalk.parquet")
    data = tmp_path / "data" / "processed"
    data.mkdir(parents=True)
    rows = rows.assign(old_gp_name_hi="")
    extra = rows.assign(old_gp_name_hi="Existing")
    pd.concat([rows, extra]).to_parquet(data / "gp_2025_delim_processed.parquet")
    pd.DataFrame(
        {
            "district": ["udaipur"],
            "current_gp_name": ["मादडी"],
            "gp_goog_translate": ["Madadi"],
            "old_gp_village_fixed": [villages[0]],
        }
    ).to_csv(data / "gp_2014_delim_processed.csv", index=False)
    monkeypatch.setattr(tally, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(tally, "OUT_DIR", tmp_path)
    monkeypatch.setattr("sys.argv", ["tally", "--lgd-dir", str(tmp_path)])
    tally.main()

    summary = json.loads((tmp_path / "tally_summary.json").read_text())["wave_2025"]
    overlap = summary["village_overlap_vs_current_lgd"]
    assert overlap["n_gps_compared"] == 2
    assert overlap["share_same_village_count_if_unchanged_18_26"] == 0.5
    assert summary["created_2025_lgd_created_post_2012_rate"] is None
    matches = pd.read_parquet(tmp_path / "match_2025_new_to_lgd.parquet")
    assert matches["shared_lgd_code"].all()
    assert matches["repeated_gazette_key"].all()
