from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from build_hard_reference_database import compact, province_after_2025_merger
from generate_customer_template_output import (
    first_positive_number,
    map_origin,
    map_proprietor,
    normalize_brand,
    parse_date,
    reduced_engine_type,
)
from organize_vehicle_dataset import (
    VIN_RE,
    add_engine_inference,
    add_powertrain_inference,
    build_discrepancies,
    canonicalize_models,
    check_digit_status,
    clean_vin,
    decode_model_year,
    expected_check_digit,
    make_group_ids,
    model_year_candidates,
    normalize_text,
    parse_year,
)


CUSTOMER_SHEET_HINTS = ["Data 2026_Apr", "Data đã clean_2025", "Data 2025"]
BASE_CUSTOMER_COLUMNS = {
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
    "Fuel",
}
BIG5_ENGINE_TYPES = {"Diesel", "EV", "HEV", "Gasoline", "PHEV"}
SOURCE_FIELDS = [
    "date",
    "day",
    "month",
    "year",
    "proprietor",
    "brand",
    "model",
    "origin",
    "fuel",
    "production_year",
    "displacement",
    "vin",
    "engine_code",
    "license_plate",
    "address",
    "province",
    "district",
    "plate_color",
    "model_code",
    "vehicle_type",
]
REQUIRED_SOURCE_FIELDS = {"brand", "model", "vin"}
SOURCE_COLUMN_ALIASES = {
    "date": ["(2) Date", "Date", "Registration Date", "Registered Date", "Ngày đăng ký", "Ngay dang ky"],
    "day": ["Day", "Ngày", "Ngay"],
    "month": ["Month", "Tháng", "Thang"],
    "year": ["Year", "Năm", "Nam"],
    "proprietor": ["Proprieto", "Proprietor", "Owner Type", "(14) Legal", "Legal", "Đối tượng", "Doi tuong"],
    "brand": ["Brand", "Make", "Maker", "Manufacturer", "Marque", "(9) Brand", "Nhãn hiệu", "Nhan hieu", "Hãng xe", "Hang xe"],
    "model": ["Model", "Model Name", "(10) Model", "Dòng xe", "Dong xe", "Tên xe", "Ten xe"],
    "origin": ["Orgin", "Origin", "(19) Origin", "Nguồn gốc", "Nguon goc", "Xuất xứ", "Xuat xu"],
    "fuel": ["Fuel", "Fuel Type", "Nhiên liệu", "Nhien lieu"],
    "production_year": ["Year of manufacture", "Manufacture Year", "Production Year", "(18) Production year", "Năm sản xuất", "Nam san xuat"],
    "displacement": ["Displacement volume", "Displacement", "Engine Capacity", "Cylinder Capacity", "(16) Displacement", "Dung tích", "Dung tich"],
    "vin": ["Vincode", "VIN", "Vehicle Identification Number", "Chassis", "Chassis No", "Frame No", "(11) VIN", "Số khung", "So khung", "Mã VIN", "Ma VIN"],
    "engine_code": ["Engine Code", "Engine No", "Motor No", "Số máy", "So may"],
    "license_plate": ["License plate", "Plate number", "Registration Plate", "(3) Plate number", "Biển số", "Bien so"],
    "address": ["Add", "Address", "Registered Address", "(4) Registered Address", "Địa chỉ", "Dia chi"],
    "province": ["Province", "Registered Province", "(5) Registered Province", "Tỉnh", "Tinh", "Tỉnh/TP", "Tinh/TP"],
    "district": ["City/District", "District", "Registered District", "(6) Registered District", "Quận/Huyện", "Quan/Huyen"],
    "plate_color": ["Color of Plate", "Plate color", "(13) Plate color", "Màu biển", "Mau bien"],
    "model_code": ["Model Code", "Model code", "Code Model", "Mã kiểu loại", "Ma kieu loai"],
    "vehicle_type": ["Type of vehicle", "Vehicle Type", "(8) Type of vehicle", "Loại xe", "Loai xe"],
}


def clean_text(value: object) -> str:
    if pd.isna(value):
        return ""
    return " ".join(str(value).replace("\xa0", " ").replace("\u200b", " ").split())


def first_existing_column(columns: list[str], candidates: list[str], required: bool = False) -> str:
    compacted = {compact(column): column for column in columns}
    for candidate in candidates:
        if candidate in columns:
            return candidate
        key = compact(candidate)
        if key in compacted:
            return compacted[key]
    if required:
        raise KeyError(f"Missing required column. Tried: {', '.join(candidates)}")
    return ""


def parse_column_overrides(values: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    valid_fields = {compact(field).lower(): field for field in SOURCE_FIELDS}
    for item in values:
        if "=" not in item:
            raise ValueError(f"Column map must use FIELD=COLUMN format, got: {item}")
        field, column = item.split("=", 1)
        field_key = compact(field).lower()
        if field_key not in valid_fields:
            raise ValueError(f"Unknown field in --column-map: {field}. Expected one of: {', '.join(SOURCE_FIELDS)}")
        overrides[valid_fields[field_key]] = clean_text(column)
    return overrides


def detected_column_by_values(df: pd.DataFrame, field: str, ignored: set[str]) -> str:
    if field not in {"vin", "production_year", "displacement"}:
        return ""
    best_column = ""
    best_score = 0.0
    for column in df.columns:
        column_name = str(column)
        if column_name in ignored:
            continue
        sample = df[column].dropna().astype(str).map(clean_text)
        sample = sample[sample.ne("")].head(500)
        if sample.empty:
            continue
        if field == "vin":
            score = sample.map(lambda value_text: bool(VIN_RE.fullmatch(clean_vin(value_text)))).mean()
        elif field == "production_year":
            score = sample.map(lambda value_text: plausible_year(parse_year(value_text))).mean()
        elif field == "displacement":
            score = sample.map(plausible_displacement).mean()
        else:
            score = 0.0
        if score > best_score:
            best_column = column_name
            best_score = float(score)
    thresholds = {"vin": 0.30, "production_year": 0.70, "displacement": 0.45}
    return best_column if best_score >= thresholds.get(field, 1.0) else ""


def plausible_year(value_text: object) -> bool:
    try:
        year = int(value_text)
    except (TypeError, ValueError):
        return False
    return 1980 <= year <= 2035


def plausible_displacement(value_text: object) -> bool:
    number = first_positive_number(value_text)
    if not number:
        return False
    try:
        return 50 <= float(number) <= 10000
    except ValueError:
        return False


def resolve_source_column(df: pd.DataFrame, field: str, overrides: dict[str, str], used: set[str]) -> str:
    columns = list(map(str, df.columns))
    if field in overrides:
        requested = first_existing_column(columns, [overrides[field]])
        if not requested:
            raise KeyError(f"--column-map {field}={overrides[field]} did not match any raw column")
        return requested
    found = first_existing_column(columns, SOURCE_COLUMN_ALIASES[field])
    if found:
        return found
    return detected_column_by_values(df, field, used)


def selected_template_sheet(template_path: Path, requested_sheet: str = "") -> str:
    workbook = pd.ExcelFile(template_path)
    if requested_sheet:
        for sheet in workbook.sheet_names:
            if compact(sheet) == compact(requested_sheet):
                return sheet
        raise KeyError(f"Template sheet not found: {requested_sheet}")

    for hint in CUSTOMER_SHEET_HINTS:
        for sheet in workbook.sheet_names:
            if compact(sheet) == compact(hint):
                return sheet

    best_sheet = ""
    best_score = -1
    for sheet in workbook.sheet_names:
        columns = set(map(str, pd.read_excel(template_path, sheet_name=sheet, nrows=0).columns))
        score = len(columns & BASE_CUSTOMER_COLUMNS)
        if score > best_score:
            best_sheet = sheet
            best_score = score
    if best_score < 8:
        raise ValueError(f"Could not identify a customer template sheet in {template_path}")
    return best_sheet


def selected_raw_sheet(raw_path: Path, requested_sheet: str = "") -> str:
    workbook = pd.ExcelFile(raw_path)
    if requested_sheet:
        for sheet in workbook.sheet_names:
            if compact(sheet) == compact(requested_sheet):
                return sheet
        raise KeyError(f"Raw sheet not found: {requested_sheet}")
    return workbook.sheet_names[0]


class HardReference:
    def __init__(self, path: Path):
        self.path = path
        self.location_by_raw_city: dict[str, dict[str, str]] = {}
        self.location_by_raw_province: dict[str, dict[str, str]] = {}
        self.model_code_by_brand: dict[str, dict[str, str]] = {}
        self.model_code_any_brand: dict[str, dict[str, str]] = {}
        self.model_facts: dict[str, dict[str, str]] = {}
        self.engine_by_model: dict[str, str] = {}
        self._load()

    def _read_sheet(self, sheet_name: str) -> pd.DataFrame:
        try:
            return pd.read_excel(self.path, sheet_name=sheet_name, dtype=str).fillna("")
        except ValueError:
            return pd.DataFrame()

    def _load(self) -> None:
        location = self._read_sheet("province_region_area")
        for _, row in location.iterrows():
            record = {
                "province": clean_text(row.get("province", "")),
                "city_district": clean_text(row.get("processed_city_district", "")) or clean_text(row.get("city_district", "")),
                "region": clean_text(row.get("region", "")),
                "area": clean_text(row.get("area", "")),
            }
            raw_province = clean_text(row.get("raw_province", ""))
            raw_city = clean_text(row.get("city_district", ""))
            if raw_province and raw_city:
                self.location_by_raw_city[compact(f"{raw_province}|{raw_city}")] = record
            if raw_province:
                self.location_by_raw_province.setdefault(compact(raw_province), record)
            if record["province"]:
                self.location_by_raw_province.setdefault(compact(record["province"]), record)

        for sheet_name in ["historical_model_code", "current_candidates"]:
            model_code = self._read_sheet(sheet_name)
            if model_code.empty:
                continue
            model_code["__rows"] = pd.to_numeric(model_code.get("rows", 0), errors="coerce").fillna(0)
            for _, row in model_code.sort_values("__rows", ascending=False).iterrows():
                model_code_key = clean_text(row.get("model_code_key", "")) or compact(row.get("model_code", ""))
                if not model_code_key:
                    continue
                record = self._model_record(row)
                brand_key = clean_text(row.get("brand_key", "")) or compact(row.get("brand", ""))
                if brand_key:
                    self.model_code_by_brand.setdefault(f"{brand_key}|{model_code_key}", record)
                self.model_code_any_brand.setdefault(model_code_key, record)

        model_segment = self._read_sheet("model_segment_body")
        for _, row in model_segment.iterrows():
            key = clean_text(row.get("model_key", "")) or compact(row.get("model", ""))
            if key:
                self.model_facts.setdefault(key, self._model_record(row))

        engine_model = self._read_sheet("engine_type_model")
        for _, row in engine_model.iterrows():
            key = clean_text(row.get("model_key", "")) or compact(row.get("model", ""))
            engine = normalize_engine_type(row.get("engine_type", ""))
            if key and engine:
                self.engine_by_model.setdefault(key, engine)

    @staticmethod
    def _model_record(row: pd.Series) -> dict[str, str]:
        return {
            "model": clean_text(row.get("model", "")),
            "segment": clean_text(row.get("segment", "")),
            "body_type": clean_text(row.get("body_type", "")),
            "segment_body_type": clean_text(row.get("segment_body_type", "")),
            "engine_type": normalize_engine_type(row.get("engine_type", "")),
        }

    def location(self, province: object, city_district: object) -> dict[str, str]:
        raw_province = clean_text(province)
        raw_city = clean_text(city_district)
        if raw_province and raw_city:
            found = self.location_by_raw_city.get(compact(f"{raw_province}|{raw_city}"))
            if found:
                return found
        found = self.location_by_raw_province.get(compact(raw_province))
        if found:
            return found
        mapped_province = province_after_2025_merger(raw_province)
        found = self.location_by_raw_province.get(compact(mapped_province))
        if found:
            return {**found, "province": mapped_province}
        return {"province": mapped_province, "city_district": raw_city, "region": "", "area": ""}

    def model(self, brand: object, model_code: object, model: object) -> dict[str, str]:
        brand_key = compact(brand)
        model_code_key = compact(model_code)
        model_key = compact(model)
        if brand_key and model_code_key:
            found = self.model_code_by_brand.get(f"{brand_key}|{model_code_key}")
            if found:
                return found
        if model_code_key and model_code_key in self.model_code_any_brand:
            return self.model_code_any_brand[model_code_key]
        for key in [model_key, model_code_key]:
            if key in self.model_facts:
                return self.model_facts[key]
        for key, values in self.model_facts.items():
            if key and model_code_key and key in model_code_key:
                return values
        return {"model": clean_text(model) or clean_text(model_code), "segment": "", "body_type": "", "segment_body_type": "", "engine_type": ""}

    def engine_type_for_model(self, model_value: object) -> str:
        return self.engine_by_model.get(compact(model_value), "")


def normalize_engine_type(value: object) -> str:
    text = clean_text(value).upper()
    mapping = {
        "DIESEL": "Diesel",
        "EV": "EV",
        "ELECTRIC": "EV",
        "BEV": "EV",
        "HEV": "HEV",
        "HYBRID": "HEV",
        "GASOLINE": "Gasoline",
        "PETROL": "Gasoline",
        "PHEV": "PHEV",
        "PLUG IN HYBRID": "PHEV",
        "PLUG-IN HYBRID": "PHEV",
    }
    return mapping.get(text, clean_text(value) if clean_text(value) in BIG5_ENGINE_TYPES else "")


def source_schema(df: pd.DataFrame, overrides: dict[str, str] | None = None) -> dict[str, str]:
    overrides = overrides or {}
    schema: dict[str, str] = {}
    used: set[str] = set()
    for field in SOURCE_FIELDS:
        column = resolve_source_column(df, field, overrides, used)
        schema[field] = column
        if column:
            used.add(column)

    if not schema["model_code"]:
        schema["model_code"] = schema["model"]

    missing = sorted(field for field in REQUIRED_SOURCE_FIELDS if not schema[field])
    if missing:
        raw_columns = ", ".join(map(str, df.columns))
        examples = "; ".join(f"--column-map {field}=\"RAW COLUMN NAME\"" for field in missing)
        raise KeyError(f"Could not identify required source columns: {', '.join(missing)}. Use {examples}. Raw columns: {raw_columns}")
    return schema


def value(row: pd.Series, column: str) -> str:
    return clean_text(row.get(column, "")) if column else ""


def date_parts(row: pd.Series, schema: dict[str, str]) -> tuple[object, object, object]:
    day = value(row, schema["day"])
    month = value(row, schema["month"])
    year = value(row, schema["year"])
    if day or month or year:
        return day, month, year
    parsed = parse_date(value(row, schema["date"]))
    if parsed is None:
        return "", "", ""
    return parsed.day, parsed.month, parsed.year


def normalize_proprietor(value_text: str) -> str:
    if value_text in {"Personal", "Company", "Government", "International organization"}:
        return value_text
    return map_proprietor(value_text) or value_text


def normalize_origin(value_text: str) -> str:
    if value_text in {"Viet Nam", "Other"}:
        return value_text
    return map_origin(value_text) or value_text


def add_vin_columns(df: pd.DataFrame, schema: dict[str, str]) -> pd.DataFrame:
    vin_col = schema["vin"]
    model_col = schema["model"]
    brand_col = schema["brand"]
    displacement_col = schema["displacement"]
    production_year_col = schema["production_year"]

    df = df.copy()
    df.insert(0, "__source_row", range(2, len(df) + 2))
    df["__vin_clean"] = df[vin_col].map(clean_vin)
    df["__vin_valid"] = df["__vin_clean"].map(lambda vin: bool(VIN_RE.fullmatch(vin)))
    df["__vin_wmi_1_3"] = df["__vin_clean"].str[:3]
    df["__vin_vds_4_8"] = df["__vin_clean"].str[3:8]
    df["__vin_check_digit_9"] = df["__vin_clean"].str[8:9]
    df["__vin_check_digit_expected"] = df["__vin_clean"].map(expected_check_digit)
    df["__vin_check_digit_status"] = df["__vin_clean"].map(check_digit_status)
    df["__vin_model_year_code_10"] = df["__vin_clean"].str[9:10]
    df["__vin_plant_code_11"] = df["__vin_clean"].str[10:11]
    df["__vin_serial_12_17"] = df["__vin_clean"].str[11:17]
    df["__vin_prefix8"] = df["__vin_clean"].str[:8].where(df["__vin_clean"].str.len().ge(8), "VIN_TOO_SHORT")
    df["__production_year"] = df[production_year_col].map(parse_year) if production_year_col else pd.NA
    df["__vin_model_year_candidates"] = df["__vin_model_year_code_10"].map(lambda code: ", ".join(map(str, model_year_candidates(code))))
    df["__vin_model_year_decoded"] = [
        decode_model_year(year_code, production_year)
        for year_code, production_year in zip(df["__vin_model_year_code_10"], df["__production_year"])
    ]
    df["__vin_model_year_matches_production"] = df["__vin_model_year_decoded"].eq(df["__production_year"]).astype("object")
    df.loc[df["__production_year"].isna() | df["__vin_model_year_decoded"].isna(), "__vin_model_year_matches_production"] = pd.NA
    df["__model_clean"] = df[model_col].map(normalize_text)
    df["__brand_clean"] = df[brand_col].map(normalize_text)
    df["__engine_displacement_clean"] = df[displacement_col].map(normalize_text) if displacement_col else ""
    df["__model_canonical"], _ = canonicalize_models(df)
    df["__model_corrected"] = df["__model_clean"].ne(df["__model_canonical"])
    df["__group_seed"] = df["__vin_prefix8"] + "|" + df["__model_canonical"].replace("", "MODEL_BLANK")
    df["__group_id"] = make_group_ids(df)
    df["__group_row_count"] = df["__group_id"].map(df["__group_id"].value_counts())
    df["__group_confidence"] = "high"
    df.loc[~df["__vin_valid"], "__group_confidence"] = "medium_partial_vin"
    df.loc[df["__model_canonical"].eq(""), "__group_confidence"] = "low_missing_model"
    df = add_engine_inference(df)
    vehicle_type_col = schema["vehicle_type"] or schema["model"]
    df = add_powertrain_inference(df, model_col, brand_col, vehicle_type_col)
    return df


def build_data_sheet(df: pd.DataFrame, template_columns: list[str], schema: dict[str, str], ref: HardReference) -> tuple[pd.DataFrame, list[dict[str, str]]]:
    records: list[dict[str, object]] = []
    cleanup_rows: list[dict[str, str]] = []

    for _, row in df.iterrows():
        raw_brand = value(row, schema["brand"])
        raw_model = value(row, schema["model"])
        raw_model_code = value(row, schema["model_code"])
        raw_province = value(row, schema["province"])
        raw_district = value(row, schema["district"])
        location = ref.location(raw_province, raw_district)
        model_ref = ref.model(raw_brand, raw_model_code, raw_model)
        reference_engine = model_ref.get("engine_type", "") or ref.engine_type_for_model(model_ref.get("model", ""))
        engine_type, engine_source = reduced_engine_type(row["__powertrain_class"], reference_engine, value(row, schema["vehicle_type"]))
        day, month, year = date_parts(row, schema)
        vin_clean = row["__vin_clean"]

        output = {
            "Day": day,
            "Month": month,
            "Year": year,
            "Proprieto": normalize_proprietor(value(row, schema["proprietor"])),
            "Brand": normalize_brand(raw_brand),
            "Model": model_ref.get("model", "") or row["__model_canonical"] or raw_model,
            "Orgin": normalize_origin(value(row, schema["origin"])),
            "Fuel": normalize_engine_type(value(row, schema["fuel"])) or engine_type,
            "Year of manufacture": value(row, schema["production_year"]),
            "Displacement volume": first_positive_number(value(row, schema["displacement"])),
            "Vincode": value(row, schema["vin"]),
            "Engine Code": value(row, schema["engine_code"]),
            "License plate": value(row, schema["license_plate"]),
            "Add": value(row, schema["address"]),
            "Province": location.get("province", raw_province),
            "City/District": location.get("city_district", raw_district) or raw_district,
            "Color of Plate": value(row, schema["plate_color"]),
            "Model Code": raw_model_code,
            "Region": location.get("region", ""),
            "Area": location.get("area", ""),
            "Segment": model_ref.get("segment", ""),
            "Body Type": model_ref.get("body_type", ""),
            "Segment/Body Type": model_ref.get("segment_body_type", ""),
            "Engine Type": engine_type,
        }
        records.append({column: output.get(column, "") for column in template_columns})

        add_cleanup(cleanup_rows, "Brand", raw_brand, output["Brand"], row["__source_row"], "normalized_brand_spelling")
        add_cleanup(cleanup_rows, "Province", raw_province, output["Province"], row["__source_row"], "mapped_to_2025_merged_province")
        add_cleanup(cleanup_rows, "City/District", raw_district, output["City/District"], row["__source_row"], "normalized_city_district")
        add_cleanup(cleanup_rows, "Model", raw_model, output["Model"], row["__source_row"], "reference_model_lookup")
        add_cleanup(cleanup_rows, "Vincode", value(row, schema["vin"]), vin_clean, row["__source_row"], "cleaned_vin_for_logic")
        if reference_engine:
            cleanup_rows.append(
                {
                    "column": "Engine Type",
                    "original_value": clean_text(row["__powertrain_class"]),
                    "cleaned_value": engine_type,
                    "action": f"{engine_source}; reference={reference_engine}",
                    "example_source_row": str(row["__source_row"]),
                    "rows": "1",
                }
            )

    return pd.DataFrame(records, columns=template_columns), cleanup_rows


def add_cleanup(rows: list[dict[str, str]], column: str, original: object, cleaned: object, source_row: object, action: str) -> None:
    original_text = clean_text(original)
    cleaned_text = clean_text(cleaned)
    if original_text == cleaned_text:
        return
    rows.append(
        {
            "column": column,
            "original_value": original_text,
            "cleaned_value": cleaned_text,
            "action": action,
            "example_source_row": str(source_row),
            "rows": "1",
        }
    )


def aggregate_cleanup(rows: list[dict[str, str]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["column", "original_value", "cleaned_value", "action", "rows", "example_source_row"])
    df = pd.DataFrame(rows)
    grouped = (
        df.groupby(["column", "original_value", "cleaned_value", "action"], dropna=False)
        .agg(rows=("rows", "count"), example_source_row=("example_source_row", "first"))
        .reset_index()
        .sort_values(["rows", "column"], ascending=[False, True])
    )
    return grouped


def build_vin_logic_sheet(df: pd.DataFrame, schema: dict[str, str]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for _, row in df.iterrows():
        wmi = clean_text(row["__vin_wmi_1_3"])
        vds = clean_text(row["__vin_vds_4_8"])
        check_digit = clean_text(row["__vin_check_digit_9"])
        year_code = clean_text(row["__vin_model_year_code_10"])
        plant = clean_text(row["__vin_plant_code_11"])
        serial = clean_text(row["__vin_serial_12_17"])
        status = clean_text(row["__vin_check_digit_status"])
        rows.append(
            {
                "vin_1-3": wmi,
                "vin_1-3_indicates": "WMI: maker/region identifier. Use with Brand and reference data; not enough alone for full model.",
                "vin_4-8": vds,
                "vin_4-8_indicates": "Vehicle descriptor. Manufacturer-specific model/body/engine pattern; this app groups similar records by it.",
                "vin_9": check_digit,
                "vin_9_indicates": f"Check digit. Expected {row['__vin_check_digit_expected'] or '<not checked>'}; status: {status}.",
                "vin_10": year_code,
                "vin_10_indicates": f"Model-year code. Possible years: {row['__vin_model_year_candidates'] or '<unknown>'}; chosen: {row['__vin_model_year_decoded'] or '<blank>'}.",
                "vin_11": plant,
                "vin_11_indicates": "Plant code. Manufacturer-specific assembly plant code.",
                "vin_12-17": serial,
                "vin_12-17_indicates": "Serial sequence. Identifies production sequence within the maker pattern.",
                "source_row": row["__source_row"],
                "vincode_original": value(row, schema["vin"]),
                "vin_clean": row["__vin_clean"],
                "vin_valid_17_chars": bool(row["__vin_valid"]),
                "production_year": row["__production_year"] if not pd.isna(row["__production_year"]) else "",
                "production_year_match": row["__vin_model_year_matches_production"] if not pd.isna(row["__vin_model_year_matches_production"]) else "",
                "vin_group_id": row["__group_id"],
                "vin_group_row_count": row["__group_row_count"],
                "powertrain_plain": plain_powertrain(row["__powertrain_class"]),
                "powertrain_confidence": row["__powertrain_confidence"],
                "plain_language_summary": vin_summary(row),
            }
        )
    return pd.DataFrame(rows)


def plain_powertrain(value_text: object) -> str:
    mapping = {
        "diesel": "Diesel evidence found",
        "gasoline": "Gasoline/combustion evidence found",
        "ev": "Electric vehicle evidence found",
        "hybrid": "Hybrid evidence found",
        "plug_in_hybrid": "Plug-in hybrid evidence found",
    }
    return mapping.get(clean_text(value_text), clean_text(value_text))


def vin_summary(row: pd.Series) -> str:
    if not row["__vin_valid"]:
        return "VIN is missing, partial, or has characters outside the 17-character VIN standard. Treat VIN-derived fields as low confidence."
    if row["__vin_check_digit_status"] == "mismatch":
        return "VIN has 17 valid characters, but the check digit does not match the ISO/NHTSA formula. Keep as warning; some non-US data may not follow it strictly."
    return "VIN has 17 valid characters and can be grouped by WMI/VDS/model-year/plant/serial logic."


def build_quality_summary(df: pd.DataFrame, data: pd.DataFrame, template_sheet: str, raw_path: Path, template_path: Path, reference_db: Path) -> pd.DataFrame:
    rows = [
        ("raw_file", str(raw_path)),
        ("template_file", str(template_path)),
        ("template_sheet", template_sheet),
        ("reference_database", str(reference_db)),
        ("rows_processed", len(df)),
        ("output_columns", len(data.columns)),
        ("valid_17_character_vins", int(df["__vin_valid"].sum())),
        ("invalid_or_partial_vins", int((~df["__vin_valid"]).sum())),
        ("check_digit_matches", int(df["__vin_check_digit_status"].eq("match").sum())),
        ("check_digit_mismatches_warning_only", int(df["__vin_check_digit_status"].eq("mismatch").sum())),
        ("model_corrections", int(df["__model_corrected"].sum())),
        ("blank_engine_type_outputs", int(data.get("Engine Type", pd.Series(dtype=str)).fillna("").eq("").sum()) if "Engine Type" in data.columns else 0),
    ]
    return pd.DataFrame(rows, columns=["check", "value"])


def build_schema_mapping_sheet(schema: dict[str, str], raw_columns: list[str], overrides: dict[str, str]) -> pd.DataFrame:
    rows = []
    for field in SOURCE_FIELDS:
        column = schema.get(field, "")
        rows.append(
            {
                "source_field": field,
                "raw_column_used": column,
                "status": "mapped" if column else "optional_not_found",
                "selection_method": "manual_column_map" if field in overrides else "auto_header_or_value_detection",
                "recognized_aliases": ", ".join(SOURCE_COLUMN_ALIASES[field]),
            }
        )
    rows.append(
        {
            "source_field": "raw_columns_seen",
            "raw_column_used": " | ".join(raw_columns),
            "status": "info",
            "selection_method": "input_workbook",
            "recognized_aliases": "",
        }
    )
    return pd.DataFrame(rows)


def discrepancy_sheet(df: pd.DataFrame, schema: dict[str, str]) -> pd.DataFrame:
    columns = [schema[key] for key in ["brand", "model", "province", "district", "displacement", "production_year", "origin"] if schema.get(key)]
    columns = [column for column in dict.fromkeys(columns) if column in df.columns]
    if not columns:
        return pd.DataFrame()
    return build_discrepancies(df, columns)


def write_output(output_path: Path, sheet_name: str, data: pd.DataFrame, vin_logic: pd.DataFrame, quality: pd.DataFrame, schema_mapping: pd.DataFrame, cleanup: pd.DataFrame, discrepancies: pd.DataFrame) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        data.to_excel(writer, sheet_name=sheet_name[:31], index=False)
        vin_logic.to_excel(writer, sheet_name="VIN logic", index=False)
        quality.to_excel(writer, sheet_name="quality_summary", index=False)
        schema_mapping.to_excel(writer, sheet_name="schema_mapping", index=False)
        cleanup.to_excel(writer, sheet_name="typo_cleanup_report", index=False)
        discrepancies.to_excel(writer, sheet_name="discrepancies_to_review", index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for cell in worksheet[1]:
                header = str(cell.value or "")
                worksheet.column_dimensions[cell.column_letter].width = min(max(len(header) + 2, 12), 48)


def process(raw_path: Path, template_path: Path, reference_db: Path, output_path: Path, raw_sheet: str = "", template_sheet: str = "", max_rows: int = 0, column_overrides: dict[str, str] | None = None) -> None:
    raw_sheet_name = selected_raw_sheet(raw_path, raw_sheet)
    template_sheet_name = selected_template_sheet(template_path, template_sheet)
    raw = pd.read_excel(raw_path, sheet_name=raw_sheet_name, dtype=str, nrows=max_rows or None).fillna("")
    template_columns = list(pd.read_excel(template_path, sheet_name=template_sheet_name, nrows=0).columns)
    column_overrides = column_overrides or {}
    schema = source_schema(raw, column_overrides)
    reference = HardReference(reference_db)
    enriched = add_vin_columns(raw, schema)
    data, cleanup_rows = build_data_sheet(enriched, template_columns, schema, reference)
    vin_logic = build_vin_logic_sheet(enriched, schema)
    quality = build_quality_summary(enriched, data, template_sheet_name, raw_path, template_path, reference_db)
    schema_mapping = build_schema_mapping_sheet(schema, list(map(str, raw.columns)), column_overrides)
    cleanup = aggregate_cleanup(cleanup_rows)
    discrepancies = discrepancy_sheet(enriched, schema)
    write_output(output_path, template_sheet_name, data, vin_logic, quality, schema_mapping, cleanup, discrepancies)
    print(output_path)
    print(quality.to_string(index=False))


def main() -> None:
    parser = argparse.ArgumentParser(description="Create customer vehicle template output from raw registration data.")
    parser.add_argument("--raw", type=Path, required=True, help="Customer raw Excel workbook.")
    parser.add_argument("--template", type=Path, required=True, help="Customer processed/template workbook to copy sheet headers from.")
    parser.add_argument("--reference-db", type=Path, default=Path("hard_reference_database.xlsx"), help="Hard-fact reference database workbook.")
    parser.add_argument("--output", type=Path, help="Output workbook path.")
    parser.add_argument("--raw-sheet", default="", help="Optional raw sheet name. Defaults to first sheet.")
    parser.add_argument("--template-sheet", default="", help="Optional template sheet name. Defaults to best matching customer data sheet.")
    parser.add_argument("--max-rows", type=int, default=0, help="Optional row limit for test runs.")
    parser.add_argument("--column-map", action="append", default=[], help="Manual raw column override, for example --column-map vin=\"Chassis No\". Can be repeated.")
    args = parser.parse_args()

    output = args.output or args.raw.with_name(args.raw.stem + "_customer_result.xlsx")
    process(args.raw, args.template, args.reference_db, output, args.raw_sheet, args.template_sheet, args.max_rows, parse_column_overrides(args.column_map))


if __name__ == "__main__":
    main()