#!/usr/bin/env python3
"""Extract all 41 district Gram Panchayat delimitation (punargathan) tables
from the 2025-11-21 Rajasthan Extraordinary Gazette Part 6(C) PDFs.

Uses pdfplumber for exact vector table cell bounding boxes and local Tesseract
(hin) on 300-dpi digital renders, avoiding the broken Mangal /ToUnicode map.
Checkpoints one CSV per PDF under data/intermediate/gazette_2025/ for clean resume.
"""

import argparse
import csv
import glob
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import pdfplumber
from PIL import Image

REPO_ROOT = Path("/Users/soodoku/Documents/GitHub/in-rolls/local_elections_delimitation_rajasthan")
SRC_DIR = REPO_ROOT / "data" / "sources" / "gazette_2025"
INTERIM_DIR = REPO_ROOT / "data" / "intermediate" / "gazette_2025"
OUT_CSV = REPO_ROOT / "data" / "processed" / "gp_2025_delim_processed.csv"
OUT_PARQUET = REPO_ROOT / "data" / "processed" / "gp_2025_delim_processed.parquet"

FIELDNAMES = [
    "source_pdf",
    "page",
    "district_hi",
    "panchayat_samiti_hi",
    "sl_no",
    "old_gp_name_hi",
    "old_gp_villages_raw",
    "old_gp_villages",
    "n_old_villages",
    "new_gp_name_hi",
    "new_gp_villages_raw",
    "new_gp_villages",
    "n_new_villages",
]

LIST_MARKER_RE = re.compile(r"^\s*(?:[0-9]{1,2}|[|I\\l!]{1,2})\s*[.,)]\s*(.+)$")
PS_HEADER_RE = re.compile(r"पंचायत\s+समिति\s*[-–—:]?\s*([^\n]+)")
DIST_RE_CLAUSE = re.compile(
    r"(?:^|\n)\s*[0-9०-९|I]+\.\s*([^\n,।]+?)\s+ज\u093c?[िी]ल[ेा]\s+क[ीा]\s+निम्नलिखित"
)
DIST_RE_FALLBACK = re.compile(
    r"पश्चात[्\u200c\u200d]*\s+([^\n,।]+?)\s+ज\u093c?[िी]ल[ेा]\s+क[ीा]\s+निम्नलिखित"
)


def extract_district_name(p1_text: str) -> str:
    for pat in (DIST_RE_CLAUSE, DIST_RE_FALLBACK):
        m = pat.search(p1_text)
        if m:
            return " ".join(m.group(1).strip(" .,-:").split())
    return ""


WHITE_COLORS = {(1, 1, 1), 1, (1,), (1.0, 1.0, 1.0), (1.0,)}


def is_visible_edge(obj: dict) -> bool:
    """Keep only visible table borders; drop Word/Excel invisible white cell rects."""
    if obj.get("object_type") != "rect":
        return True
    w = obj["x1"] - obj["x0"]
    h = obj["bottom"] - obj["top"]
    fill = obj.get("non_stroking_color")
    stroke = obj.get("stroking_color")
    if isinstance(fill, list):
        fill = tuple(fill)
    if isinstance(stroke, list):
        stroke = tuple(stroke)
    is_dark_stroke = bool(obj.get("stroke")) and stroke is not None and stroke not in WHITE_COLORS
    if is_dark_stroke:
        return True
    is_dark_fill = fill is not None and fill not in WHITE_COLORS
    return is_dark_fill and (w <= 3 or h <= 3)


def ocr_image(img: Image.Image, tmp_path: Path, lang: str = "hin", psm: str = "6") -> str:
    if img.width < 8 or img.height < 8:
        return ""
    img.save(tmp_path)
    out = subprocess.check_output(
        ["tesseract", str(tmp_path), "stdout", "-l", lang, "--psm", psm],
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return out.strip()


def parse_village_list(raw_text: str) -> list[str]:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    villages: list[str] = []
    for line in lines:
        m = LIST_MARKER_RE.match(line)
        if m:
            name = m.group(1).strip(" .,-|")
            if name:
                villages.append(name)
        elif villages:
            # Wrapped continuation line of the previous village name.
            villages[-1] = (villages[-1] + " " + line.strip(" .,-|")).strip()
        else:
            cleaned = line.strip(" .,-|")
            if cleaned:
                villages.append(cleaned)
    return villages


def is_header_row(col1_text: str, col2_text: str, col4_text: str) -> bool:
    c1 = col1_text.strip()
    if c1 == "1" and col2_text.strip() == "2":
        return True
    if (
        "क्र" in c1
        or "वर्तमान" in col2_text
        or "पुनर्गठित" in col4_text
        or "ग्राम पंचायत" in col2_text
    ):
        return True
    return False


def process_one_pdf(pdf_path_str: str) -> tuple[str, int, str]:
    pdf_path = Path(pdf_path_str)
    out_part = INTERIM_DIR / f"{pdf_path.stem}.csv"
    if out_part.exists() and out_part.stat().st_size > 0:
        with out_part.open(encoding="utf-8") as f:
            n_existing = sum(1 for _ in f) - 1
        return (pdf_path.name, max(0, n_existing), "cached")

    rows_out: list[dict] = []
    district_hi = ""
    current_ps = ""

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        cell_png = tmp / "cell.png"
        strip_png = tmp / "strip.png"

        # Render all pages of this PDF at 300 dpi in one pdftoppm call.
        subprocess.run(
            ["pdftoppm", "-r", "300", "-png", str(pdf_path), str(tmp / "page")],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        page_imgs = sorted(tmp.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[-1]))

        with pdfplumber.open(pdf_path) as pdf:
            for p_idx, page in enumerate(pdf.pages):
                if p_idx >= len(page_imgs):
                    break
                img = Image.open(page_imgs[p_idx])
                scale = img.width / page.width

                # On page 1, OCR full page to capture district and initial Panchayat Samiti.
                if p_idx == 0:
                    p1_text = ocr_image(img, strip_png, lang="hin", psm="6")
                    district_hi = extract_district_name(p1_text)
                    pm_all = PS_HEADER_RE.findall(p1_text)
                    if pm_all:
                        current_ps = pm_all[-1].strip()

                tables = page.filter(is_visible_edge).find_tables()
                if not tables:
                    if p_idx > 0:
                        txt = ocr_image(img, strip_png, lang="hin", psm="6")
                        pm_all = PS_HEADER_RE.findall(txt)
                        if pm_all:
                            current_ps = pm_all[-1].strip()
                    continue

                prev_bottom = 0.0
                for tbl in tables:
                    tb_top = tbl.bbox[1]
                    # Check strip above table for a new Panchayat Samiti heading.
                    if p_idx > 0 or tb_top > 120:
                        y0 = max(0, int(round(prev_bottom * scale)))
                        y1 = max(y0, int(round(tb_top * scale)))
                        if y1 - y0 > 40:
                            strip = img.crop((0, y0, img.width, min(img.height, y1)))
                            stxt = ocr_image(strip, strip_png, lang="hin", psm="6")
                            pm_all = PS_HEADER_RE.findall(stxt)
                            if pm_all:
                                current_ps = pm_all[-1].strip()
                    prev_bottom = tbl.bbox[3]

                    # Extract raw pdfplumber text for col 1 (ASCII Sl. No.) in parallel.
                    raw_tbl = tbl.extract()
                    for r_idx, row in enumerate(tbl.rows):
                        cells = row.cells
                        if len(cells) < 5:
                            continue
                        raw_row = raw_tbl[r_idx] if r_idx < len(raw_tbl) else [""] * len(cells)
                        c1_raw = (raw_row[0] or "").strip() if raw_row[0] else ""

                        # Skip obvious column-number header row ['1','2','3','4','5'].
                        if c1_raw == "1" and (raw_row[1] or "").strip() == "2":
                            continue

                        def crop_ocr(bbox, lang="hin"):
                            if bbox is None:
                                return ""
                            x0, t0, x1, b0 = [int(round(v * scale)) for v in bbox]
                            pad = 4
                            crop = img.crop(
                                (
                                    max(0, x0 + pad),
                                    max(0, t0 + pad),
                                    min(img.width, x1 - pad),
                                    min(img.height, b0 - pad),
                                )
                            )
                            return ocr_image(crop, cell_png, lang=lang, psm="6")

                        c2 = crop_ocr(cells[1])
                        c4 = crop_ocr(cells[3])
                        if is_header_row(c1_raw, c2, c4):
                            continue

                        c3 = crop_ocr(cells[2])
                        c5 = crop_ocr(cells[4])
                        if not (c2 or c3 or c4 or c5):
                            continue

                        old_v = parse_village_list(c3)
                        new_v = parse_village_list(c5)
                        sl_no = re.sub(r"[^0-9]", "", c1_raw)

                        rows_out.append(
                            {
                                "source_pdf": pdf_path.name,
                                "page": p_idx + 1,
                                "district_hi": district_hi,
                                "panchayat_samiti_hi": current_ps,
                                "sl_no": sl_no,
                                "old_gp_name_hi": " ".join(c2.split()),
                                "old_gp_villages_raw": " | ".join(
                                    line.strip() for line in c3.splitlines() if line.strip()
                                ),
                                "old_gp_villages": "; ".join(old_v),
                                "n_old_villages": len(old_v),
                                "new_gp_name_hi": " ".join(c4.split()),
                                "new_gp_villages_raw": " | ".join(
                                    line.strip() for line in c5.splitlines() if line.strip()
                                ),
                                "new_gp_villages": "; ".join(new_v),
                                "n_new_villages": len(new_v),
                            }
                        )

    out_part.parent.mkdir(parents=True, exist_ok=True)
    with out_part.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        w.writerows(rows_out)

    return (pdf_path.name, len(rows_out), district_hi or "unknown")


def backfill_district_for_pdf(pdf_path_str: str) -> tuple[str, str, int]:
    pdf_path = Path(pdf_path_str)
    part = INTERIM_DIR / f"{pdf_path.stem}.csv"
    with tempfile.TemporaryDirectory() as tmpdir:
        out_prefix = Path(tmpdir) / "p1"
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                "1",
                "-l",
                "1",
                "-r",
                "200",
                "-png",
                "-singlefile",
                str(pdf_path),
                str(out_prefix),
            ],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        p1_text = subprocess.check_output(
            ["tesseract", f"{out_prefix}.png", "stdout", "-l", "hin", "--psm", "6"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    dist = extract_district_name(p1_text)
    with part.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["district_hi"] = dist
    with part.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        w.writerows(rows)
    return (pdf_path.name, dist or "UNKNOWN", len(rows))


def _append_villages(base: str, extra: str) -> str:
    if not extra:
        return base
    if not base:
        return extra
    return f"{base}; {extra}"


def _append_raw(base: str, extra: str) -> str:
    if not extra:
        return base
    if not base:
        return extra
    return f"{base} | {extra}"


def _count_villages(v_str: str) -> int:
    if not v_str.strip():
        return 0
    return len([item for item in v_str.split(";") if item.strip()])


def fold_continuation_rows(rows: list[dict]) -> list[dict]:
    """Merge page-break overflow rows (blank sl_no, old_gp, new_gp) into their parent GP row."""
    merged: list[dict] = []
    for row in rows:
        is_cont = (
            not (row["sl_no"] or "").strip()
            and not (row["old_gp_name_hi"] or "").strip()
            and not (row["new_gp_name_hi"] or "").strip()
        )
        if (
            is_cont
            and merged
            and merged[-1]["source_pdf"] == row["source_pdf"]
            and merged[-1]["panchayat_samiti_hi"] == row["panchayat_samiti_hi"]
        ):
            parent = merged[-1]
            parent["old_gp_villages_raw"] = _append_raw(
                parent["old_gp_villages_raw"], row["old_gp_villages_raw"]
            )
            parent["old_gp_villages"] = _append_villages(
                parent["old_gp_villages"], row["old_gp_villages"]
            )
            parent["n_old_villages"] = str(_count_villages(parent["old_gp_villages"]))
            parent["new_gp_villages_raw"] = _append_raw(
                parent["new_gp_villages_raw"], row["new_gp_villages_raw"]
            )
            parent["new_gp_villages"] = _append_villages(
                parent["new_gp_villages"], row["new_gp_villages"]
            )
            parent["n_new_villages"] = str(_count_villages(parent["new_gp_villages"]))
            continue
        merged.append(dict(row))
    return merged


def combine_outputs(pdfs: list[str]) -> int:
    raw_rows: list[dict] = []
    for p in pdfs:
        part = INTERIM_DIR / f"{Path(p).stem}.csv"
        with part.open(encoding="utf-8") as in_f:
            raw_rows.extend(csv.DictReader(in_f))

    all_rows = fold_continuation_rows(raw_rows)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as out_f:
        w = csv.DictWriter(out_f, fieldnames=FIELDNAMES)
        w.writeheader()
        w.writerows(all_rows)

    df = pd.DataFrame(all_rows)
    for col in ("page", "n_old_villages", "n_new_villages"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    df.to_parquet(OUT_PARQUET, index=False)
    return len(all_rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--backfill-district",
        action="store_true",
        help="Re-read page 1 of each PDF to populate district_hi in cached CSVs.",
    )
    parser.add_argument(
        "--combine-only",
        action="store_true",
        help="Rebuild processed CSV/Parquet from cached district CSVs without OCR.",
    )
    args = parser.parse_args()

    t0 = time.time()
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)

    pdfs = sorted(glob.glob(str(SRC_DIR / "*2025-11-21*.pdf")))
    print(f"Found {len(pdfs)} Rajasthan 2025-11-21 district Gazette PDFs", flush=True)

    workers = min(8, os.cpu_count() or 4)
    if args.combine_only:
        pass
    elif args.backfill_district:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for name, dist, nrows in ex.map(backfill_district_for_pdf, pdfs):
                print(f"{name} | dist={dist} | rows={nrows}", flush=True)
    else:
        done = 0
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(process_one_pdf, p): p for p in pdfs}
            for fut in as_completed(futs):
                name, nrows, dist = fut.result()
                done += 1
                print(f"[{done:2d}/{len(pdfs)}] {name} | dist={dist} | rows={nrows}", flush=True)

    combined_rows = combine_outputs(pdfs)
    print(
        f"\nDone in {time.time() - t0:.1f}s: wrote {combined_rows:,} rows across "
        f"{len(pdfs)} districts to {OUT_CSV} and {OUT_PARQUET}",
        flush=True,
    )


if __name__ == "__main__":
    main()
