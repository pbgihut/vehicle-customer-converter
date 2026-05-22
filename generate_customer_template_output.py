from __future__ import annotations

import argparse
import html
import re
import unicodedata
from pathlib import Path

import pandas as pd


SPACE_RE = re.compile(r"\s+")
NON_ALNUM_RE = re.compile(r"[^A-Z0-9]+")

CUSTOMER_COLUMNS = [
    "Day",
    "Month",
    "Year",
    "Proprieto",
    "Brand",
    "Model",
    "Orgin",
    "Year of manufacture",
    "Displacement volume",
    "Vincode",
    "Engine Code",
    "License plate",
    "Add",
    "Province",
    "City/District",
    "Color of Plate",
    "Model Code",
    "Region",
    "Area",
    "Segment",
    "Body Type",
    "Segment/Body Type",
    "Engine Type",
]

VIN_LOGIC_COLUMNS = [
    "VIN Clean",
    "VIN Valid",
    "VIN WMI",
    "VIN VDS 4-8",
    "VIN Prefix 8",
    "VIN Check Digit",
    "VIN Expected Check Digit",
    "VIN Check Digit Status",
    "VIN Model Year Code",
    "VIN Model Year Candidates",
    "VIN Model Year Decoded",
    "VIN Production Year Match",
    "VIN Plant Code",
    "VIN Serial",
    "VIN Group ID",
    "VIN Group Row Count",
    "VIN Group Confidence",
    "VIN Engine Descriptor",
    "VIN Engine Inference Status",
    "VIN Engine Inference Majority Pct",
    "VIN Engine Inference Top Values",
    "VIN Powertrain Detail",
    "VIN Powertrain Confidence",
    "VIN Powertrain Evidence",
    "Model Clean",
    "Model Canonical",
    "Model Corrected",
]


def clean_text(value: object) -> str:
    if pd.isna(value):
        return ""
    text = html.unescape(str(value))
    text = text.replace("\xa0", " ").replace("\u200b", " ")
    return SPACE_RE.sub(" ", text.strip())


def upper_text(value: object) -> str:
    return clean_text(value).upper()


def compact(value: object) -> str:
    text = upper_text(value)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return NON_ALNUM_RE.sub("", text)


def first_existing_column(columns: list[str], candidates: list[str]) -> str:
    compacted = {compact(column): column for column in columns}
    for candidate in candidates:
        if candidate in columns:
            return candidate
        key = compact(candidate)
        if key in compacted:
            return compacted[key]
    raise KeyError(f"None of these columns exist: {candidates}")


def parse_date(value: object) -> pd.Timestamp | None:
    text = clean_text(value)
    if not text:
        return None
    parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)
    if pd.isna(parsed):
        parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed


def map_proprietor(value: object) -> str:
    text = upper_text(value)
    if not text:
        return ""
    if "ĐẠI SỨ" in text or "TO CHUC NUOC NGOAI" in compact(text) or "TỔ CHỨC NƯỚC NGOÀI" in text:
        return "International organization"
    if "CƠ QUAN" in text or "CONG AN" in compact(text) or "QUAN DOI" in compact(text):
        return "Government"
    if "TỔ CHỨC" in text or "TO CHUC" in compact(text):
        return "Company"
    if "CÁ NHÂN" in text or "CA NHAN" in compact(text):
        return "Personal"
    return ""


def map_origin(value: object) -> str:
    text = upper_text(value)
    text_compact = compact(text)
    if not text:
        return ""
    if "SANXUAT" in text_compact or "LAPRAP" in text_compact:
        return "Viet Nam"
    if "NHAP" in text_compact:
        return "Other"
    return ""


def first_positive_number(value: object) -> str:
    text = clean_text(value).replace(",", ".")
    numbers = re.findall(r"\d+(?:\.\d+)?", text)
    for number in numbers:
        numeric = float(number)
        if numeric > 0:
            return str(int(numeric)) if numeric.is_integer() else str(numeric)
    return ""


def build_lookup(df: pd.DataFrame, key_col: str, value_cols: list[str]) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    if key_col not in df.columns:
        return lookup
    for _, row in df.iterrows():
        key = compact(row.get(key_col, ""))
        if not key or key in lookup:
            continue
        values = {column: clean_text(row.get(column, "")) for column in value_cols if column in df.columns}
        if any(values.values()):
            lookup[key] = values
    return lookup


def build_template_model_lookup(template_data: pd.DataFrame) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    needed = ["Model", "Segment", "Body Type", "Segment/Body Type", "Engine Type"]
    if "Model Code" not in template_data.columns:
        return lookup
    for _, row in template_data.iterrows():
        key = compact(row.get("Model Code", ""))
        if not key or key in lookup:
            continue
        values = {column: clean_text(row.get(column, "")) for column in needed if column in template_data.columns}
        if values.get("Model"):
            lookup[key] = values
    return lookup


def province_lookup(ref: pd.DataFrame) -> dict[str, dict[str, str]]:
    return build_lookup(ref, "Province", ["Region", "Area"])


def find_province(values: dict[str, dict[str, str]], province: object) -> dict[str, str]:
    key = compact(province)
    if not key:
        return {}
    for ref_key, ref_values in values.items():
        if ref_key and (ref_key in key or key in ref_key):
            return ref_values
    return {}


def model_reference_rows(ref: pd.DataFrame, template_data: pd.DataFrame) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    for _, row in template_data.drop_duplicates("Model").iterrows():
        model = clean_text(row.get("Model", ""))
        if model:
            rows.append(
                {
                    "model": model,
                    "segment": clean_text(row.get("Segment", "")),
                    "body_type": clean_text(row.get("Body Type", "")),
                    "segment_body_type": clean_text(row.get("Segment/Body Type", "")),
                    "engine_type": clean_text(row.get("Engine Type", "")),
                }
            )

    for _, row in ref.iterrows():
        model = clean_text(row.get("Model", ""))
        if model:
            segment = clean_text(row.get("Segment", ""))
            body_type = clean_text(row.get("Body Type", ""))
            rows.append(
                {
                    "model": model,
                    "segment": segment,
                    "body_type": body_type,
                    "segment_body_type": f"{segment}-{body_type}" if segment and body_type and body_type not in {"MPV", "Pickup"} else body_type,
                    "engine_type": "",
                }
            )
        engine_model = clean_text(row.get("Model.2", ""))
        engine_type = clean_text(row.get("Engine type", ""))
        if engine_model:
            rows.append(
                {
                    "model": engine_model,
                    "segment": "",
                    "body_type": "",
                    "segment_body_type": "",
                    "engine_type": engine_type,
                }
            )

    dedup: dict[str, dict[str, str]] = {}
    for row in rows:
        key = compact(row["model"])
        if not key:
            continue
        if key not in dedup:
            dedup[key] = row
        else:
            for column, value in row.items():
                if value and not dedup[key].get(column):
                    dedup[key][column] = value
    return sorted(dedup.values(), key=lambda row: len(compact(row["model"])), reverse=True)


def find_model_reference(model_code: object, refs: list[dict[str, str]], exact_lookup: dict[str, dict[str, str]]) -> dict[str, str]:
    key = compact(model_code)
    if not key:
        return {}
    if key in exact_lookup:
        return exact_lookup[key]
    for row in refs:
        ref_key = compact(row["model"])
        if ref_key and ref_key in key:
            return {
                "Model": row["model"],
                "Segment": row.get("segment", ""),
                "Body Type": row.get("body_type", ""),
                "Segment/Body Type": row.get("segment_body_type", ""),
                "Engine Type": row.get("engine_type", ""),
            }
    return {}


def reduced_engine_type(powertrain_class: object, reference_engine_type: str, vehicle_type: object) -> tuple[str, str]:
    ref = upper_text(reference_engine_type)
    if ref in {"DIESEL", "EV", "HEV", "GASOLINE", "PHEV"}:
        return {"DIESEL": "Diesel", "EV": "EV", "HEV": "HEV", "GASOLINE": "Gasoline", "PHEV": "PHEV"}[ref], "customer_reference"

    powertrain = clean_text(powertrain_class)
    mapping = {
        "diesel": ("Diesel", "vin_powertrain_detail"),
        "gasoline": ("Gasoline", "vin_powertrain_detail"),
        "ev": ("EV", "vin_powertrain_detail"),
        "electric_unverified": ("EV", "vin_powertrain_collapsed_unverified"),
        "special_equipment_electric_or_hydraulic": ("EV", "vin_powertrain_collapsed_low_confidence"),
        "hybrid": ("HEV", "vin_powertrain_detail"),
        "plug_in_hybrid": ("PHEV", "vin_powertrain_detail"),
        "special_equipment_combustion": ("Diesel", "customer_big5_fallback_special_equipment"),
        "commercial_combustion_unverified": ("Diesel", "customer_big5_fallback_commercial"),
        "passenger_vehicle_unverified": ("Gasoline", "customer_big5_fallback_passenger"),
        "vehicle_record_incomplete_unverified": ("Gasoline", "customer_big5_fallback_incomplete_record"),
        "non_motorized_trailer": ("Diesel", "customer_big5_forced_non_motorized_trailer"),
        "special_equipment_unspecified": ("Diesel", "customer_big5_fallback_special_equipment_unspecified"),
    }
    if powertrain in mapping:
        return mapping[powertrain]

    type_text = upper_text(vehicle_type)
    if "RƠ MOÓC" in type_text or "SMRM" in type_text or "TRAILER" in type_text:
        return "Diesel", "customer_big5_forced_non_motorized_trailer"
    return "Gasoline", "customer_big5_fallback_no_evidence"


def normalize_brand(value: object) -> str:
    brand = clean_text(value).upper()
    if brand == "VINFSAT":
        return "VINFAST"
    return brand


def build_customer_output(organized_path: Path, template_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = pd.read_excel(organized_path, sheet_name="organized_rows", dtype=str).fillna("")
    template_data = pd.read_excel(template_path, sheet_name="Data 2026_Apr", dtype=str).fillna("")
    ref = pd.read_excel(template_path, sheet_name="Reference", dtype=str).fillna("")

    province_map = province_lookup(ref)
    model_code_lookup = build_template_model_lookup(template_data)
    model_refs = model_reference_rows(ref, template_data)

    columns = list(df.columns)
    date_col = first_existing_column(columns, ["(2) Date"])
    plate_col = first_existing_column(columns, ["(3) Plate number"])
    address_col = first_existing_column(columns, ["(4) Registered Address"])
    province_col = first_existing_column(columns, ["(5) Registered Province"])
    district_col = first_existing_column(columns, ["(6) Registered District"])
    type_col = first_existing_column(columns, ["(8) Type of vehicle"])
    brand_col = first_existing_column(columns, ["(9) Brand"])
    model_col = first_existing_column(columns, ["(10) Model"])
    vin_col = first_existing_column(columns, ["(11) VIN"])
    plate_color_col = first_existing_column(columns, ["(13) Plate color"])
    legal_col = first_existing_column(columns, ["(14) Legal"])
    displacement_col = first_existing_column(columns, ["(16) Displacement"])
    production_year_col = first_existing_column(columns, ["(18) Production year"])
    origin_col = first_existing_column(columns, ["(19) Origin"])

    records: list[dict[str, object]] = []
    summary_rows: list[dict[str, object]] = []
    for _, row in df.iterrows():
        parsed_date = parse_date(row[date_col])
        raw_model_code = clean_text(row[model_col])
        model_ref = find_model_reference(raw_model_code, model_refs, model_code_lookup)
        simplified_model = clean_text(model_ref.get("Model", "")) or clean_text(row.get("__model_canonical", "")) or raw_model_code
        province_values = find_province(province_map, row[province_col])
        engine_type, engine_type_source = reduced_engine_type(row["__powertrain_class"], model_ref.get("Engine Type", ""), row[type_col])

        record = {
            "Day": parsed_date.day if parsed_date is not None else "",
            "Month": parsed_date.month if parsed_date is not None else "",
            "Year": parsed_date.year if parsed_date is not None else "",
            "Proprieto": map_proprietor(row[legal_col]),
            "Brand": normalize_brand(row[brand_col]),
            "Model": simplified_model,
            "Orgin": map_origin(row[origin_col]),
            "Year of manufacture": clean_text(row[production_year_col]),
            "Displacement volume": first_positive_number(row[displacement_col]),
            "Vincode": clean_text(row[vin_col]),
            "Engine Code": "",
            "License plate": clean_text(row[plate_col]),
            "Add": clean_text(row[address_col]),
            "Province": clean_text(row[province_col]),
            "City/District": clean_text(row[district_col]),
            "Color of Plate": clean_text(row[plate_color_col]),
            "Model Code": raw_model_code,
            "Region": province_values.get("Region", ""),
            "Area": province_values.get("Area", ""),
            "Segment": model_ref.get("Segment", ""),
            "Body Type": model_ref.get("Body Type", ""),
            "Segment/Body Type": model_ref.get("Segment/Body Type", ""),
            "Engine Type": engine_type,
            "VIN Clean": row["__vin_clean"],
            "VIN Valid": row["__vin_valid"],
            "VIN WMI": row["__vin_wmi_1_3"],
            "VIN VDS 4-8": row["__vin_vds_4_8"],
            "VIN Prefix 8": row["__vin_prefix8"],
            "VIN Check Digit": row["__vin_check_digit_9"],
            "VIN Expected Check Digit": row["__vin_check_digit_expected"],
            "VIN Check Digit Status": row["__vin_check_digit_status"],
            "VIN Model Year Code": row["__vin_model_year_code_10"],
            "VIN Model Year Candidates": row["__vin_model_year_candidates"],
            "VIN Model Year Decoded": row["__vin_model_year_decoded"],
            "VIN Production Year Match": row["__vin_model_year_matches_production"],
            "VIN Plant Code": row["__vin_plant_code_11"],
            "VIN Serial": row["__vin_serial_12_17"],
            "VIN Group ID": row["__group_id"],
            "VIN Group Row Count": row["__group_row_count"],
            "VIN Group Confidence": row["__group_confidence"],
            "VIN Engine Descriptor": row["__vin_engine_inferred"],
            "VIN Engine Inference Status": row["__vin_engine_inference_status"],
            "VIN Engine Inference Majority Pct": row["__vin_engine_inference_majority_pct"],
            "VIN Engine Inference Top Values": row["__vin_engine_inference_top_values"],
            "VIN Powertrain Detail": row["__powertrain_class"],
            "VIN Powertrain Confidence": row["__powertrain_confidence"],
            "VIN Powertrain Evidence": row["__powertrain_evidence"],
            "Model Clean": row["__model_clean"],
            "Model Canonical": row["__model_canonical"],
            "Model Corrected": row["__model_corrected"],
        }
        records.append(record)
        summary_rows.append(
            {
                "Engine Type": engine_type or "<blank>",
                "Engine Type Source": engine_type_source,
                "VIN Powertrain Detail": row["__powertrain_class"],
                "VIN Powertrain Confidence": row["__powertrain_confidence"],
            }
        )

    output = pd.DataFrame(records, columns=CUSTOMER_COLUMNS + VIN_LOGIC_COLUMNS)
    summary_source = pd.DataFrame(summary_rows)
    summary = (
        summary_source.groupby(["Engine Type", "Engine Type Source", "VIN Powertrain Detail", "VIN Powertrain Confidence"], dropna=False)
        .size()
        .reset_index(name="rows")
        .sort_values("rows", ascending=False)
    )
    return output, summary


def write_workbook(output_path: Path, data: pd.DataFrame, summary: pd.DataFrame) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        data.to_excel(writer, sheet_name="Data 2026_Apr", index=False)
        summary.to_excel(writer, sheet_name="engine_type_mapping", index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_cells in worksheet.columns:
                header = str(column_cells[0].value or "")
                worksheet.column_dimensions[column_cells[0].column_letter].width = min(max(len(header) + 2, 12), 42)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a customer-template workbook with reduced engine type and VIN logic columns.")
    parser.add_argument("organized_workbook", type=Path)
    parser.add_argument("template_workbook", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    output_path = args.output or args.organized_workbook.with_name(args.organized_workbook.stem + "_customer_template_vin.xlsx")
    data, summary = build_customer_output(args.organized_workbook, args.template_workbook)
    write_workbook(output_path, data, summary)
    print(output_path)
    print(data["Engine Type"].fillna("").replace("", "<blank>").value_counts().to_string())


if __name__ == "__main__":
    main()