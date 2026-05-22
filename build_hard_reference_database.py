from __future__ import annotations

import argparse
import html
import re
import unicodedata
from collections import Counter
from pathlib import Path

import pandas as pd


SPACE_RE = re.compile(r"\s+")
NON_ALNUM_RE = re.compile(r"[^A-Z0-9]+")
BIG5_ENGINE_TYPES = {"DIESEL": "Diesel", "EV": "EV", "HEV": "HEV", "GASOLINE": "Gasoline", "PHEV": "PHEV"}
PROVINCE_MERGER_2025_SOURCE = (
    "Nghi quyet 202/2025/QH15; "
    "https://thuvienphapluat.vn/chinh-sach-phap-luat-moi/vn/ho-tro-phap-luat/chinh-sach-moi/87138/"
    "danh-sach-chinh-thuc-34-tinh-thanh-kem-ban-do-moi-tu-ngay-12-6-2025"
)


def clean_text(value: object) -> str:
    if pd.isna(value):
        return ""
    text = html.unescape(str(value))
    text = text.replace("\xa0", " ").replace("\u200b", " ")
    return SPACE_RE.sub(" ", text.strip())


def compact(value: object) -> str:
    text = clean_text(value).upper()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return NON_ALNUM_RE.sub("", text)


OLD_TO_NEW_PROVINCE_2025_NAMES = {
    "An Giang": "An Giang",
    "Bà Rịa Vũng Tàu": "Hồ Chí Minh",
    "Bà Rịa - Vũng Tàu": "Hồ Chí Minh",
    "Bạc Liêu": "Cà Mau",
    "Personal car Liêu": "Cà Mau",
    "Bắc Giang": "Bắc Ninh",
    "Bắc Kạn": "Thái Nguyên",
    "Bắc Ninh": "Bắc Ninh",
    "Bến Tre": "Vĩnh Long",
    "Bình Dương": "Hồ Chí Minh",
    "Bình Phước": "Đồng Nai",
    "Bình Thuận": "Lâm Đồng",
    "Bình Định": "Gia Lai",
    "Cao Bằng": "Cao Bằng",
    "Cà Mau": "Cà Mau",
    "Cần Thơ": "Cần Thơ",
    "Gia Lai": "Gia Lai",
    "Hà Giang": "Tuyên Quang",
    "Hà Nam": "Ninh Bình",
    "Hà Nội": "Hà Nội",
    "Hà Tĩnh": "Hà Tĩnh",
    "Hòa Bình": "Phú Thọ",
    "Hưng Yên": "Hưng Yên",
    "Hải Dương": "Hải Phòng",
    "Hải Phòng": "Hải Phòng",
    "Hậu Giang": "Cần Thơ",
    "Khánh Hòa": "Khánh Hòa",
    "Kiên Giang": "An Giang",
    "Kon Tum": "Quảng Ngãi",
    "Lai Châu": "Lai Châu",
    "Long An": "Tây Ninh",
    "Lào Cai": "Lào Cai",
    "Lâm Đồng": "Lâm Đồng",
    "Lạng Sơn": "Lạng Sơn",
    "Nam Định": "Ninh Bình",
    "Nghệ An": "Nghệ An",
    "Ninh Bình": "Ninh Bình",
    "Ninh Thuận": "Khánh Hòa",
    "Phú Thọ": "Phú Thọ",
    "Phú Yên": "Đắk Lắk",
    "Quảng Bình": "Quảng Trị",
    "Quảng Nam": "Đà Nẵng",
    "Quảng Ngãi": "Quảng Ngãi",
    "Quảng Ninh": "Quảng Ninh",
    "Quảng Trị": "Quảng Trị",
    "Sóc Trăng": "Cần Thơ",
    "Sơn La": "Sơn La",
    "Thanh Hóa": "Thanh Hóa",
    "Thành phố Hồ Chí Minh": "Hồ Chí Minh",
    "TP Hồ Chí Minh": "Hồ Chí Minh",
    "TP. Hồ Chí Minh": "Hồ Chí Minh",
    "TPHCM": "Hồ Chí Minh",
    "Thái Bình": "Hưng Yên",
    "Thái Nguyên": "Thái Nguyên",
    "Thừa Thiên Huế": "Huế",
    "Tiền Giang": "Đồng Tháp",
    "Trà Vinh": "Vĩnh Long",
    "Tuyên Quang": "Tuyên Quang",
    "Tây Ninh": "Tây Ninh",
    "Vĩnh Long": "Vĩnh Long",
    "Vĩnh Phúc": "Phú Thọ",
    "Yên Bái": "Lào Cai",
    "Điện Biên": "Điện Biên",
    "Đà Nẵng": "Đà Nẵng",
    "Đắk Lắk": "Đắk Lắk",
    "Đắk Nông": "Lâm Đồng",
    "Đồng Nai": "Đồng Nai",
    "Đồng Tháp": "Đồng Tháp",
}


def province_after_2025_merger(province: object) -> str:
    province_text = clean_text(province)
    return {compact(old): new for old, new in OLD_TO_NEW_PROVINCE_2025_NAMES.items()}.get(compact(province_text), province_text)


def province_merger_rows() -> pd.DataFrame:
    rows = []
    for old_province, new_province in OLD_TO_NEW_PROVINCE_2025_NAMES.items():
        rows.append(
            {
                "old_province_key": compact(old_province),
                "old_province": old_province,
                "new_province_key": compact(new_province),
                "new_province": new_province,
                "change_type": "unchanged" if compact(old_province) == compact(new_province) else "merged_or_renamed",
                "source": PROVINCE_MERGER_2025_SOURCE,
            }
        )
    return pd.DataFrame(rows).drop_duplicates("old_province_key").sort_values(["new_province", "old_province"])


def normalize_engine_type(value: object) -> str:
    text = clean_text(value).upper()
    return BIG5_ENGINE_TYPES.get(text, clean_text(value))


def source_name(path: Path, sheet: str) -> str:
    return f"{path.name}:{sheet}"


def read_reference(path: Path) -> pd.DataFrame:
    return pd.read_excel(path, sheet_name="Reference", dtype=str).fillna("")


def rows_from_reference(reference_files: list[Path]) -> dict[str, list[dict[str, object]]]:
    tables: dict[str, list[dict[str, object]]] = {
        "province_region_area_raw": [],
        "model_segment_body_raw": [],
        "engine_type_model_raw": [],
        "diesel_engine_prefix_raw": [],
        "vin_brand_model_rules_raw": [],
        "brand_classification_raw": [],
    }
    for path in reference_files:
        ref = read_reference(path)
        src = source_name(path, "Reference")

        for _, row in ref.iterrows():
            province = clean_text(row.get("Province", ""))
            if province:
                tables["province_region_area_raw"].append(
                    {
                        "province_key": compact(province),
                        "province": province,
                        "region": clean_text(row.get("Region", "")),
                        "area": clean_text(row.get("Area", "")),
                        "source": src,
                    }
                )

            model = clean_text(row.get("Model", ""))
            if model:
                segment = clean_text(row.get("Segment", ""))
                body_type = clean_text(row.get("Body Type", ""))
                tables["model_segment_body_raw"].append(
                    {
                        "model_key": compact(model),
                        "model": model,
                        "segment": segment,
                        "body_type": body_type,
                        "segment_body_type": segment_body_type(segment, body_type),
                        "source": src,
                    }
                )

            model_1 = clean_text(row.get("Model.1", ""))
            if model_1:
                segment_1 = clean_text(row.get("Segment.1", ""))
                tables["model_segment_body_raw"].append(
                    {
                        "model_key": compact(model_1),
                        "model": model_1,
                        "segment": segment_1.split("-", 1)[0] if "-" in segment_1 else "",
                        "body_type": segment_1.split("-", 1)[1] if "-" in segment_1 else segment_1,
                        "segment_body_type": segment_1,
                        "source": src,
                    }
                )

            engine_model = clean_text(row.get("Model.2", ""))
            engine_type = normalize_engine_type(row.get("Engine type", ""))
            if engine_model and engine_type:
                tables["engine_type_model_raw"].append(
                    {
                        "model_key": compact(engine_model),
                        "model": engine_model,
                        "engine_type": engine_type,
                        "source": src,
                    }
                )

            diesel_prefix = clean_text(row.get("Diesel First 3 Eng. Code", ""))
            if diesel_prefix:
                tables["diesel_engine_prefix_raw"].append(
                    {
                        "engine_code_prefix": diesel_prefix,
                        "engine_type": normalize_engine_type(row.get("Type", "Diesel")) or "Diesel",
                        "model_or_maker": clean_text(row.get("Model.3", "")),
                        "source": src,
                    }
                )

            brand = clean_text(row.get("BRAND", ""))
            vin = clean_text(row.get("VIN", ""))
            if brand or vin:
                tables["vin_brand_model_rules_raw"].append(
                    {
                        "brand_key": compact(brand),
                        "brand": brand,
                        "engine_type": normalize_engine_type(row.get("TYPE", "")),
                        "model": clean_text(row.get("MODEL", "")),
                        "vin_prefix": vin,
                        "source": src,
                    }
                )

            brand_class = clean_text(row.get("BRAND.1", ""))
            if brand_class:
                tables["brand_classification_raw"].append(
                    {
                        "brand_key": compact(brand_class),
                        "brand": brand_class,
                        "classification": clean_text(row.get("CLASSIFICTION", "")),
                        "source": src,
                    }
                )
    return tables


def segment_body_type(segment: str, body_type: str) -> str:
    if not segment and not body_type:
        return ""
    if body_type in {"MPV", "Pickup"}:
        return body_type
    if segment and body_type:
        if body_type in {"Hatchback", "Sedan"}:
            return f"{segment}-HB/SD"
        return f"{segment}-{body_type}"
    return segment or body_type


def historical_data_rows(data_files: list[tuple[Path, str]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for path, sheet in data_files:
        df = pd.read_excel(path, sheet_name=sheet, dtype=str).fillna("")
        src = source_name(path, sheet)
        wanted = ["Brand", "Model", "Model Code", "Segment", "Body Type", "Segment/Body Type", "Engine Type"]
        if not all(column in df.columns for column in wanted):
            continue
        grouped = (
            df.groupby(wanted, dropna=False)
            .size()
            .reset_index(name="rows")
            .sort_values("rows", ascending=False)
        )
        for _, row in grouped.iterrows():
            model_code = clean_text(row["Model Code"])
            model = clean_text(row["Model"])
            if not model_code and not model:
                continue
            rows.append(
                {
                    "brand_key": compact(row["Brand"]),
                    "brand": clean_text(row["Brand"]),
                    "model_code_key": compact(model_code),
                    "model_code": model_code,
                    "model_key": compact(model),
                    "model": model,
                    "segment": clean_text(row["Segment"]),
                    "body_type": clean_text(row["Body Type"]),
                    "segment_body_type": clean_text(row["Segment/Body Type"]),
                    "engine_type": normalize_engine_type(row["Engine Type"]),
                    "rows": int(row["rows"]),
                    "source": src,
                }
            )
    return rows


def current_candidate_rows(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    df = pd.read_excel(path, sheet_name="Data 2026_Apr", dtype=str).fillna("")
    wanted = [
        "Brand",
        "Model",
        "Model Code",
        "Segment",
        "Body Type",
        "Segment/Body Type",
        "Engine Type",
        "VIN Powertrain Detail",
        "VIN Powertrain Confidence",
        "VIN Powertrain Evidence",
    ]
    if not all(column in df.columns for column in wanted):
        return []
    grouped = (
        df.groupby(wanted, dropna=False)
        .size()
        .reset_index(name="rows")
        .sort_values("rows", ascending=False)
    )
    rows: list[dict[str, object]] = []
    for _, row in grouped.iterrows():
        rows.append(
            {
                "brand_key": compact(row["Brand"]),
                "brand": clean_text(row["Brand"]),
                "model_code_key": compact(row["Model Code"]),
                "model_code": clean_text(row["Model Code"]),
                "model_key": compact(row["Model"]),
                "model": clean_text(row["Model"]),
                "segment": clean_text(row["Segment"]),
                "body_type": clean_text(row["Body Type"]),
                "segment_body_type": clean_text(row["Segment/Body Type"]),
                "engine_type": normalize_engine_type(row["Engine Type"]),
                "vin_powertrain_detail": clean_text(row["VIN Powertrain Detail"]),
                "vin_powertrain_confidence": clean_text(row["VIN Powertrain Confidence"]),
                "vin_powertrain_evidence": clean_text(row["VIN Powertrain Evidence"]),
                "rows": int(row["rows"]),
                "source": source_name(path, "Data 2026_Apr"),
                "status": "candidate_from_current_output",
            }
        )
    return rows


def province_region_lookup(province_master: pd.DataFrame) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    if province_master.empty:
        return lookup
    for _, row in province_master.sort_values("rows", ascending=False).iterrows():
        province = clean_text(row.get("province", ""))
        province_key = compact(province)
        if not province_key or province_key in lookup:
            continue
        lookup[province_key] = {
            "province": province,
            "region": clean_text(row.get("region", "")),
            "area": clean_text(row.get("area", "")),
        }
    return lookup


def province_city_region_area_rows(raw_full_2025: Path, province_master: pd.DataFrame) -> list[dict[str, object]]:
    if not raw_full_2025.exists():
        return []

    raw_sheet = pd.ExcelFile(raw_full_2025).sheet_names[0]
    raw = pd.read_excel(raw_full_2025, sheet_name=raw_sheet, dtype=str, usecols=["Province", "City/District"]).fillna("")

    combined = pd.DataFrame(
        {
            "raw_province": raw["Province"].map(clean_text),
            "raw_city_district": raw["City/District"].map(clean_text),
        }
    )
    grouped = (
        combined.groupby(["raw_province", "raw_city_district"], dropna=False)
        .size()
        .reset_index(name="rows")
        .sort_values(["raw_province", "raw_city_district"], ascending=[True, True])
    )
    region_lookup = province_region_lookup(province_master)

    rows: list[dict[str, object]] = []
    source = f"{raw_full_2025.name}:{raw_sheet} + {PROVINCE_MERGER_2025_SOURCE}"
    for _, row in grouped.iterrows():
        raw_province = clean_text(row["raw_province"])
        raw_city = clean_text(row["raw_city_district"])
        province = province_after_2025_merger(raw_province)
        if not raw_province and not raw_city and not province:
            continue
        region_area = region_lookup.get(compact(province), {})
        rows.append(
            {
                "location_level": "city_district",
                "location_key": compact(f"{raw_province}|{raw_city}"),
                "raw_province_key": compact(raw_province),
                "raw_province": raw_province,
                "city_district_key": compact(raw_city),
                "city_district": raw_city,
                "processed_city_district": raw_city,
                "province_key": compact(province),
                "province": province,
                "region": region_area.get("region", ""),
                "area": region_area.get("area", ""),
                "mapping_source": "province_merger_2025_web_reference",
                "mapping_rows": int(row["rows"]),
                "mapping_share": 1,
                "processed_variant_count": 1,
                "source_count": 1,
                "sources": source,
                "rows": int(row["rows"]),
            }
        )
    return rows


def expand_province_rows(province_master: pd.DataFrame, city_rows: list[dict[str, object]]) -> pd.DataFrame:
    province_rows: list[dict[str, object]] = []
    for _, row in province_master.iterrows():
        raw_province = clean_text(row.get("province", ""))
        province = province_after_2025_merger(raw_province)
        province_rows.append(
            {
                "location_level": "province",
                "location_key": compact(province),
                "raw_province_key": compact(raw_province),
                "raw_province": raw_province,
                "city_district_key": "",
                "city_district": "",
                "processed_city_district": "",
                "province_key": compact(province),
                "province": province,
                "region": clean_text(row.get("region", "")),
                "area": clean_text(row.get("area", "")),
                "mapping_source": "province_reference_sheet",
                "mapping_rows": "",
                "mapping_share": "",
                "processed_variant_count": "",
                "source_count": row.get("source_count", ""),
                "sources": row.get("sources", ""),
                "rows": int(row.get("rows", 0) or 0),
            }
        )
    expanded = pd.DataFrame(province_rows + city_rows)
    if expanded.empty:
        return expanded
    province_level = expanded[expanded["location_level"].eq("province")]
    city_level = expanded[expanded["location_level"].ne("province")]
    if not province_level.empty:
        province_level = (
            province_level.groupby(["location_level", "location_key", "city_district_key", "city_district", "processed_city_district", "province_key", "province", "region", "area", "mapping_source"], dropna=False)
            .agg(
                raw_province_key=("raw_province_key", lambda values: " | ".join(sorted(set(map(str, values))))),
                raw_province=("raw_province", lambda values: " | ".join(sorted(set(map(str, values))))),
                mapping_rows=("mapping_rows", "first"),
                mapping_share=("mapping_share", "first"),
                processed_variant_count=("processed_variant_count", "first"),
                source_count=("source_count", lambda values: sum(pd.to_numeric(values, errors="coerce").fillna(0))),
                sources=("sources", lambda values: " | ".join(sorted(set(str(value) for value in values if str(value))))),
                rows=("rows", lambda values: int(pd.to_numeric(values, errors="coerce").fillna(0).sum())),
            )
            .reset_index()
        )
    expanded = pd.concat([province_level, city_level], ignore_index=True)
    return expanded.sort_values(["location_level", "province", "raw_province", "city_district"], ascending=[False, True, True, True])


def aggregate_exact(rows: list[dict[str, object]], key_columns: list[str], value_columns: list[str]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=key_columns + value_columns + ["source_count", "sources", "rows"])
    df = pd.DataFrame(rows)
    if "rows" not in df.columns:
        df["rows"] = 1
    grouped_rows: list[dict[str, object]] = []
    for keys, group in df.groupby(key_columns + value_columns, dropna=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        record = dict(zip(key_columns + value_columns, keys))
        record["source_count"] = group["source"].nunique() if "source" in group else 0
        record["sources"] = " | ".join(sorted(set(group.get("source", pd.Series(dtype=str)).astype(str))))
        record["rows"] = int(pd.to_numeric(group["rows"], errors="coerce").fillna(1).sum())
        grouped_rows.append(record)
    return pd.DataFrame(grouped_rows).sort_values("rows", ascending=False)


def conflict_report(master: pd.DataFrame, key_columns: list[str], value_columns: list[str], table_name: str) -> pd.DataFrame:
    if master.empty:
        return pd.DataFrame(columns=["table", *key_columns, "conflicting_values", "variants"])
    rows: list[dict[str, object]] = []
    for keys, group in master.groupby(key_columns, dropna=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        variants = group[value_columns].drop_duplicates()
        if len(variants) <= 1:
            continue
        record = {"table": table_name, **dict(zip(key_columns, keys))}
        record["conflicting_values"] = len(variants)
        record["variants"] = " || ".join("; ".join(f"{col}={row[col]}" for col in value_columns) for _, row in variants.iterrows())
        rows.append(record)
    return pd.DataFrame(rows)


def write_workbook(output_path: Path, sheets: dict[str, pd.DataFrame]) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for cell in worksheet[1]:
                header = str(cell.value or "")
                worksheet.column_dimensions[cell.column_letter].width = min(max(len(header) + 2, 12), 48)


def build_database(args: argparse.Namespace) -> tuple[Path, dict[str, pd.DataFrame]]:
    reference_files = [args.reference_2025, args.reference_2026]
    raw = rows_from_reference(reference_files)
    historical_rows = historical_data_rows([(args.reference_2025, "Data 2025"), (args.reference_2026, "Data 2026_Apr")])
    candidate_rows = current_candidate_rows(args.current_customer_output)

    sheets: dict[str, pd.DataFrame] = {}
    sheets["provenance"] = pd.DataFrame(
        [
            {"source_role": "2025 processed customer workbook", "path": str(args.reference_2025)},
            {"source_role": "2026 customer template workbook", "path": str(args.reference_2026)},
            {"source_role": "current generated customer output", "path": str(args.current_customer_output)},
            {"source_role": "raw full 2025 province/city source", "path": str(args.raw_full_2025 or "")},
        ]
    )

    province_master = aggregate_exact(raw["province_region_area_raw"], ["province_key", "province"], ["region", "area"])
    city_rows = province_city_region_area_rows(args.raw_full_2025, province_master) if args.raw_full_2025 else []
    model_master = aggregate_exact(raw["model_segment_body_raw"], ["model_key", "model"], ["segment", "body_type", "segment_body_type"])
    engine_model_master = aggregate_exact(raw["engine_type_model_raw"], ["model_key", "model"], ["engine_type"])
    diesel_prefix_master = aggregate_exact(raw["diesel_engine_prefix_raw"], ["engine_code_prefix"], ["engine_type", "model_or_maker"])
    vin_rule_master = aggregate_exact(raw["vin_brand_model_rules_raw"], ["brand_key", "brand", "vin_prefix"], ["engine_type", "model"])
    brand_class_master = aggregate_exact(raw["brand_classification_raw"], ["brand_key", "brand"], ["classification"])
    historical_model_code = aggregate_exact(
        historical_rows,
        ["brand_key", "brand", "model_code_key", "model_code"],
        ["model", "segment", "body_type", "segment_body_type", "engine_type"],
    )
    current_candidates = aggregate_exact(
        candidate_rows,
        ["brand_key", "brand", "model_code_key", "model_code"],
        [
            "model",
            "segment",
            "body_type",
            "segment_body_type",
            "engine_type",
            "vin_powertrain_detail",
            "vin_powertrain_confidence",
            "status",
        ],
    )

    sheets["province_region_area"] = expand_province_rows(province_master, city_rows)
    sheets["province_merger_2025"] = province_merger_rows()
    sheets["model_segment_body"] = model_master
    sheets["engine_type_model"] = engine_model_master
    sheets["diesel_engine_prefix"] = diesel_prefix_master
    sheets["vin_brand_model_rules"] = vin_rule_master
    sheets["brand_classification"] = brand_class_master
    sheets["historical_model_code"] = historical_model_code
    sheets["current_candidates"] = current_candidates

    conflicts = pd.concat(
        [
            conflict_report(province_master, ["province_key"], ["region", "area"], "province_region_area"),
            conflict_report(model_master, ["model_key"], ["segment", "body_type", "segment_body_type"], "model_segment_body"),
            conflict_report(engine_model_master, ["model_key"], ["engine_type"], "engine_type_model"),
            conflict_report(historical_model_code, ["brand_key", "model_code_key"], ["model", "segment", "body_type", "segment_body_type", "engine_type"], "historical_model_code"),
        ],
        ignore_index=True,
    )
    sheets["conflicts_to_review"] = conflicts

    summary_rows = []
    for sheet_name, df in sheets.items():
        summary_rows.append({"table": sheet_name, "rows": len(df)})
    sheets["summary"] = pd.DataFrame(summary_rows)

    output_path = args.output
    write_workbook(output_path, {"summary": sheets.pop("summary"), **sheets})
    return output_path, {"summary": pd.DataFrame(summary_rows), **sheets}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build reusable hard-reference database from processed customer workbooks.")
    parser.add_argument("--reference-2025", type=Path, required=True)
    parser.add_argument("--reference-2026", type=Path, required=True)
    parser.add_argument("--current-customer-output", type=Path, required=True)
    parser.add_argument("--raw-full-2025", type=Path)
    parser.add_argument("--output", type=Path, default=Path("hard_reference_database.xlsx"))
    args = parser.parse_args()

    output_path, sheets = build_database(args)
    print(output_path)
    print(sheets["summary"].to_string(index=False))
    if not sheets["conflicts_to_review"].empty:
        print("conflicts_to_review", len(sheets["conflicts_to_review"]))


if __name__ == "__main__":
    main()