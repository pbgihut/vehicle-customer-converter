from __future__ import annotations

import argparse
import hashlib
import html
import math
import re
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd


VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
SPACE_RE = re.compile(r"\s+")
VIN_TRANSLITERATION = {
    **{str(number): number for number in range(10)},
    "A": 1,
    "B": 2,
    "C": 3,
    "D": 4,
    "E": 5,
    "F": 6,
    "G": 7,
    "H": 8,
    "J": 1,
    "K": 2,
    "L": 3,
    "M": 4,
    "N": 5,
    "P": 7,
    "R": 9,
    "S": 2,
    "T": 3,
    "U": 4,
    "V": 5,
    "W": 6,
    "X": 7,
    "Y": 8,
    "Z": 9,
}
VIN_CHECK_WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]
VIN_YEAR_CODES = "ABCDEFGHJKLMNPRSTVWXY123456789"
VIN_YEAR_BY_CODE = {code: 1980 + index for index, code in enumerate(VIN_YEAR_CODES)}


def normalize_text(value: object) -> str:
    if pd.isna(value):
        return ""
    text = str(value)
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("\u200b", " ")
    text = text.replace("(", " ").replace(")", " ")
    text = SPACE_RE.sub(" ", text.strip().upper())
    return text


def compact_text(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def model_codes(value: str) -> set[str]:
    codes: set[str] = set()
    for token in re.findall(r"[A-Z0-9]+", value.upper()):
        has_alpha = bool(re.search(r"[A-Z]", token))
        has_digit = bool(re.search(r"\d", token))
        if has_alpha and has_digit and len(token) >= 4:
            codes.add(token)
    return codes


def model_name_without_codes(value: str) -> str:
    codes = model_codes(value)
    tokens = [token for token in re.findall(r"[A-Z0-9]+", value.upper()) if token not in codes]
    return "".join(tokens)


def clean_vin(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", normalize_text(value))


def expected_check_digit(vin: str) -> str:
    if not VIN_RE.fullmatch(vin):
        return ""
    total = sum(VIN_TRANSLITERATION[char] * weight for char, weight in zip(vin, VIN_CHECK_WEIGHTS))
    remainder = total % 11
    return "X" if remainder == 10 else str(remainder)


def check_digit_status(vin: str) -> str:
    expected = expected_check_digit(vin)
    if not expected:
        return "not_checked_invalid_or_partial_vin"
    return "match" if vin[8] == expected else "mismatch"


def model_year_candidates(year_code: str, start_year: int = 1980, end_year: int = 2039) -> list[int]:
    base_year = VIN_YEAR_BY_CODE.get(year_code, 0)
    if not base_year:
        return []
    years: list[int] = []
    year = base_year
    while year <= end_year:
        if year >= start_year:
            years.append(year)
        year += 30
    return years


def parse_year(value: object) -> int | None:
    text = normalize_text(value)
    match = re.search(r"(?:19|20)\d{2}", text)
    if not match:
        return None
    return int(match.group(0))


def decode_model_year(year_code: str, production_year: int | None) -> int | None:
    candidates = model_year_candidates(year_code)
    if not candidates:
        return None
    if production_year in candidates:
        return production_year
    if production_year:
        return min(candidates, key=lambda year: abs(year - production_year))
    return max(year for year in candidates if year <= 2030)


def excel_col_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def best_model_match(value: str, candidates: list[str]) -> tuple[str, str, float]:
    value_compact = compact_text(value)
    value_tokens = set(value.split())
    value_codes = model_codes(value)
    value_name = model_name_without_codes(value)
    best_value = value
    best_reason = "unchanged"
    best_score = 0.0

    short_contained_matches = [
        candidate for candidate in candidates if value_compact and value_compact in compact_text(candidate) and len(value_compact) < 5
    ]
    if len(short_contained_matches) > 1 and not value_codes:
        return value, "unchanged_ambiguous_short_model", 0.0

    for candidate in candidates:
        candidate_compact = compact_text(candidate)
        candidate_tokens = set(candidate.split())
        candidate_codes = model_codes(candidate)
        candidate_name = model_name_without_codes(candidate)
        if not value_compact or not candidate_compact:
            score = 0.0
            reason = "unchanged"
        elif value_compact == candidate_compact:
            score = 1.0
            reason = "format_normalized"
        elif value_compact in candidate_compact:
            score = 0.93
            reason = "contained_in_canonical"
        elif candidate_compact in value_compact:
            score = 0.7
            reason = "unchanged_has_extra_trim_text"
        else:
            token_overlap = 0.0
            if value_tokens and candidate_tokens:
                token_overlap = len(value_tokens & candidate_tokens) / len(value_tokens | candidate_tokens)
            name_score = 0.0
            if value_name and candidate_name:
                name_score = SequenceMatcher(None, value_name, candidate_name).ratio()
            score = max(SequenceMatcher(None, value_compact, candidate_compact).ratio(), token_overlap, name_score)
            reason = "fuzzy_match"

        if value_codes and candidate_codes and value_codes.isdisjoint(candidate_codes):
            score = min(score, 0.7)
            reason = "unchanged_distinct_model_code"

        if score > best_score:
            best_value = candidate
            best_reason = reason
            best_score = score

    return best_value, best_reason, best_score


def canonicalize_models(df: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    canonical = pd.Series(df["__model_clean"], index=df.index, dtype="object")
    reasons = pd.Series("unchanged", index=df.index, dtype="object")
    scores = pd.Series(1.0, index=df.index, dtype="float64")
    mapping_rows: list[dict[str, object]] = []

    for vin_prefix, group in df.groupby("__vin_prefix8", dropna=False, sort=False):
        counts = group["__model_clean"].value_counts(dropna=False)
        total = int(counts.sum())
        candidate_floor = max(25, math.ceil(total * 0.005))
        candidates = [value for value, count in counts.items() if value and count >= candidate_floor]
        if not candidates and len(counts) > 0:
            candidates = [str(counts.index[0])]

        for model_value, count in counts.items():
            model_value = str(model_value)
            if not model_value or model_value in candidates:
                mapped_value = model_value
                reason = "unchanged"
                score = 1.0
            else:
                mapped_value, reason, score = best_model_match(model_value, candidates)
                if count > max(50, total * 0.01) or score < 0.82:
                    mapped_value = model_value
                    reason = "unchanged_low_confidence"

            row_mask = group.index[group["__model_clean"].eq(model_value)]
            canonical.loc[row_mask] = mapped_value
            reasons.loc[row_mask] = reason
            scores.loc[row_mask] = score
            mapping_rows.append(
                {
                    "vin_prefix8": vin_prefix,
                    "original_model_clean": model_value,
                    "canonical_model": mapped_value,
                    "rows": int(count),
                    "reason": reason,
                    "score": round(float(score), 4),
                    "prefix_rows": total,
                }
            )

    mapping = pd.DataFrame(mapping_rows)
    if not mapping.empty:
        mapping = mapping.sort_values(["vin_prefix8", "canonical_model", "rows"], ascending=[True, True, False])
    return canonical, mapping.assign(model_mapping_reason=mapping["reason"] if not mapping.empty else [])


def make_group_ids(df: pd.DataFrame) -> pd.Series:
    seeds = df["__group_seed"].drop_duplicates().tolist()
    seed_counts = df["__group_seed"].value_counts()
    seeds = sorted(seeds, key=lambda seed: (-int(seed_counts[seed]), seed))
    seed_to_id = {seed: f"G{index:05d}" for index, seed in enumerate(seeds, start=1)}
    return df["__group_seed"].map(seed_to_id)


def top_counts(series: pd.Series, limit: int = 8) -> str:
    cleaned = series.map(normalize_text).replace("", "<blank>")
    counts = cleaned.value_counts(dropna=False).head(limit)
    return " | ".join(f"{value} ({count})" for value, count in counts.items())


def majority_stats(series: pd.Series) -> tuple[str, int, int, float, str]:
    cleaned = series.map(normalize_text).replace("", "<blank>")
    counts = cleaned.value_counts(dropna=False)
    if counts.empty:
        return "", 0, 0, 0.0, ""
    majority_value = str(counts.index[0])
    majority_count = int(counts.iloc[0])
    unique_count = int(len(counts))
    majority_share = majority_count / int(counts.sum())
    alternatives = " | ".join(f"{value} ({count})" for value, count in counts.head(8).items())
    return majority_value, majority_count, unique_count, majority_share, alternatives


def engine_inference_status(value: str, unique_count: int, majority_share: float) -> str:
    if not value or value == "<blank>":
        return "unknown_missing_engine_value"
    if unique_count == 1:
        return "high_single_engine_value"
    if majority_share >= 0.95:
        return "high_consensus_engine_value"
    if majority_share >= 0.80:
        return "medium_mixed_engine_values"
    return "review_mixed_engine_values"


def add_engine_inference(df: pd.DataFrame) -> pd.DataFrame:
    inferred = pd.Series("", index=df.index, dtype="object")
    status = pd.Series("unknown_missing_engine_value", index=df.index, dtype="object")
    majority_pct = pd.Series(0.0, index=df.index, dtype="float64")
    top_values = pd.Series("", index=df.index, dtype="object")

    for group_id, group in df.groupby("__group_id", sort=False):
        majority_value, _, unique_count, majority_share, alternatives = majority_stats(group["__engine_displacement_clean"])
        group_status = engine_inference_status(majority_value, unique_count, majority_share)
        inferred.loc[group.index] = "" if majority_value == "<blank>" else majority_value
        status.loc[group.index] = group_status
        majority_pct.loc[group.index] = round(majority_share, 4)
        top_values.loc[group.index] = alternatives

    df["__vin_engine_descriptor_source"] = "VIN VDS chars 4-8; exact engine meaning is manufacturer-specific"
    df["__vin_engine_inferred"] = inferred
    df["__vin_engine_inference_status"] = status
    df["__vin_engine_inference_majority_pct"] = majority_pct
    df["__vin_engine_inference_top_values"] = top_values
    return df


def build_engine_inference(df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for group_id, group in df.groupby("__group_id", sort=False):
        majority_value, majority_count, unique_count, majority_share, alternatives = majority_stats(group["__engine_displacement_clean"])
        rows.append(
            {
                "group_id": group_id,
                "rows": int(len(group)),
                "vin_wmi_1_3": group["__vin_wmi_1_3"].iloc[0],
                "vin_vds_4_8": group["__vin_vds_4_8"].iloc[0],
                "vin_prefix8": group["__vin_prefix8"].iloc[0],
                "canonical_model": group["__model_canonical"].iloc[0],
                "engine_descriptor_source": "VIN VDS chars 4-8; exact engine meaning is manufacturer-specific",
                "inferred_engine_displacement": "" if majority_value == "<blank>" else majority_value,
                "engine_majority_count": majority_count,
                "engine_unique_values": unique_count,
                "engine_majority_pct": round(majority_share, 4),
                "engine_inference_status": engine_inference_status(majority_value, unique_count, majority_share),
                "engine_top_values": alternatives,
            }
        )
    return pd.DataFrame(rows).sort_values(["engine_majority_pct", "rows"], ascending=[True, False])


def parse_displacement(value: str) -> tuple[float | None, float | None]:
    text = normalize_text(value)
    if not text or "/" not in text:
        return None, None
    left, right = text.split("/", 1)

    def parse_number(part: str) -> float | None:
        match = re.search(r"\d+(?:\.\d+)?", part)
        return float(match.group(0)) if match else None

    displacement_cc = parse_number(left)
    output_kw = parse_number(right)
    return displacement_cc, output_kw


def has_keyword(text: str, keywords: list[str]) -> bool:
    return any(re.search(rf"(?<![A-Z0-9]){re.escape(keyword)}(?![A-Z0-9])", text) for keyword in keywords)


def has_phrase(text: str, phrases: list[str]) -> bool:
    return any(phrase in text for phrase in phrases)


def has_ev_word(text: str) -> bool:
    return bool(re.search(r"\b(EV|BEV|ELECTRIC|ĐIỆN)\b", text))


def classify_powertrain(model: str, brand: str, vehicle_type: str, displacement: str) -> tuple[str, str, str]:
    model_text = normalize_text(model)
    brand_text = normalize_text(brand)
    type_text = normalize_text(vehicle_type)
    all_text = f" {brand_text} {model_text} {type_text} "
    displacement_cc, output_kw = parse_displacement(displacement)
    displacement_text = normalize_text(displacement)

    hybrid_keywords = ["HYBRID", "HEV", "E:HEV", "E HEV", "EM-P", "EMP", "PHEV", "MHEV", "E-POWER", "E POWER", "DM-I", "DMI"]
    ev_model_keywords = [
        "LIMO GREEN",
        "MINIO GREEN",
        "HERIO GREEN",
        "EC VAN",
        "GREEN BUS",
        "EB 8",
        "LACHONG 900",
        "VF MPV",
        "IONIQ",
        "BYD M6",
        "BYD ATTO",
        "BYD SEALION",
        "BYD HAN",
        "BESTUNE XIAOMA",
        "EX2",
        "EX5",
        "BINGO",
        "MUSTANG MACH-E",
        "TAYCAN",
        "HONGGUANG MINI EV",
        "MINI EV",
        "MG4 EV",
        "EC40 RECHARGE",
        "IX3",
        "G 580 EQ",
        "GK48EV",
        "EVJ",
    ]
    diesel_keywords = [
        "HILUX",
        "EVEREST",
        "RANGER",
        "TRANSIT",
        "TRITON",
        "FRONTIER",
        "PORTER",
        "MIGHTY",
        "FUSO",
        "ISUZU",
        "HINO",
        "TERACO",
        "DOTHANH",
        "DONGFENG",
        "CHENGLONG",
        "CNHTC",
        "THACO TOWNER",
        "ZZ",
    ]
    heavy_vehicle_terms = ["Ô TÔ TẢI", "XE TẢI", "ĐẦU KÉO", "CHUYÊN DÙNG", "Ô TÔ KHÁCH", "SƠ MI RƠ MOÓC", "RƠ MOÓC"]
    commercial_vehicle_terms = ["TẢI", "ĐẦU KÉO", "Ô TÔ KHÁCH", "BUS", "THÙNG KÍN", "TẢI VAN", "BÁN HÀNG LƯU ĐỘNG", "TRỘN BÊ TÔNG"]
    passenger_vehicle_terms = ["Ô TÔ CON", "CHỞ NGƯỜI", "4 BÁNH"]
    trailer_terms = ["SMRM", "SƠ MI RƠ MOÓC", "RƠ MOÓC", "SEMI-TRAILER", "TRAILER"]
    special_equipment_terms = [
        "MÁY ĐÀO",
        "MÁY XÚC",
        "MÁY ỦI",
        "XE LU",
        "XE NÂNG",
        "CẦN TRỤC",
        "MÁY KHOAN",
        "MÁY RẢI",
        "QUÉT ĐƯỜNG",
        "BƠM BÊ TÔNG",
        "XE TỰ ĐỔ BÁNH LỐP",
    ]

    no_combustion_cc = displacement_cc is None or displacement_cc == 0
    has_output = output_kw is not None and output_kw > 0
    vinfast_ev_model = brand_text in {"VINFAST", "VINFSAT", ""} and bool(re.search(r"\bVF\s*\d|\bVF\s*MPV", model_text))

    lexus_hybrid_code = brand_text == "LEXUS" and bool(re.search(r"(?<![A-Z0-9])[A-Z]{1,3}\d{3}H(?![A-Z0-9])", model_text))

    if has_keyword(all_text, hybrid_keywords) or lexus_hybrid_code:
        if "PHEV" in all_text or "EM-P" in all_text or "EMP" in all_text or "DM-I" in all_text or "DMI" in all_text:
            return "plug_in_hybrid", "high", "hybrid/PHEV keyword in model"
        return "hybrid", "high", "hybrid keyword in model"

    if vinfast_ev_model or has_phrase(all_text, ev_model_keywords) or has_ev_word(all_text):
        if no_combustion_cc or has_output or brand_text in {"VINFAST", "BYD", "HYUNDAI", "GEELY", "FAW", "MG"}:
            return "ev", "high", "EV model keyword and electric-style displacement/power"
        return "ev", "medium", "EV model keyword"

    if has_phrase(type_text, trailer_terms) or has_phrase(model_text, trailer_terms):
        return "non_motorized_trailer", "high", "trailer/semi-trailer vehicle type; powertrain not applicable"

    if has_phrase(type_text, special_equipment_terms):
        if displacement_cc is not None and displacement_cc > 0:
            return "special_equipment_combustion", "medium", "special equipment with combustion displacement"
        if has_output:
            return "special_equipment_electric_or_hydraulic", "low", "special equipment with power value but no road-vehicle fuel signal"
        return "special_equipment_unspecified", "low", "special equipment; powertrain not decoded from VIN"

    if has_phrase(all_text, diesel_keywords):
        return "diesel", "medium", "diesel model/brand keyword"

    if has_phrase(all_text, heavy_vehicle_terms) and displacement_cc is not None and displacement_cc >= 1800:
        return "diesel", "medium", "commercial vehicle with combustion displacement"

    if displacement_cc is not None and displacement_cc > 0:
        return "gasoline", "medium", "combustion displacement present; no EV/hybrid/diesel signal"

    if no_combustion_cc and has_output:
        return "electric_unverified", "low", "electric-style power value but no reliable EV model signal"

    if has_phrase(type_text, commercial_vehicle_terms):
        return "commercial_combustion_unverified", "low", "commercial vehicle type but missing usable displacement/fuel evidence"

    if has_phrase(type_text, passenger_vehicle_terms):
        return "passenger_vehicle_unverified", "low", "passenger vehicle type but missing usable displacement/fuel evidence"

    return "vehicle_record_incomplete_unverified", "low", "vehicle record lacks reliable type/model/displacement evidence for public decoding"


def add_powertrain_inference(df: pd.DataFrame, model_col: str, brand_col: str, vehicle_type_col: str) -> pd.DataFrame:
    classifications = [
        classify_powertrain(model, brand, vehicle_type, displacement)
        for model, brand, vehicle_type, displacement in zip(
            df["__model_canonical"],
            df[brand_col],
            df[vehicle_type_col],
            df["__engine_displacement_clean"],
        )
    ]
    df["__powertrain_class"] = [classification for classification, _, _ in classifications]
    df["__powertrain_confidence"] = [confidence for _, confidence, _ in classifications]
    df["__powertrain_evidence"] = [evidence for _, _, evidence in classifications]
    return df


def build_powertrain_inference(df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for group_id, group in df.groupby("__group_id", sort=False):
        majority_value, majority_count, unique_count, majority_share, alternatives = majority_stats(group["__powertrain_class"])
        rows.append(
            {
                "group_id": group_id,
                "rows": int(len(group)),
                "vin_wmi_1_3": group["__vin_wmi_1_3"].iloc[0],
                "vin_vds_4_8": group["__vin_vds_4_8"].iloc[0],
                "vin_prefix8": group["__vin_prefix8"].iloc[0],
                "canonical_model": group["__model_canonical"].iloc[0],
                "powertrain_class": majority_value.lower(),
                "powertrain_majority_count": majority_count,
                "powertrain_unique_values": unique_count,
                "powertrain_majority_pct": round(majority_share, 4),
                "powertrain_top_values": alternatives,
                "powertrain_confidence_values": top_counts(group["__powertrain_confidence"], 5),
                "powertrain_evidence_values": top_counts(group["__powertrain_evidence"], 5),
                "inferred_engine_displacement": group["__vin_engine_inferred"].iloc[0],
                "engine_inference_status": group["__vin_engine_inference_status"].iloc[0],
            }
        )
    return pd.DataFrame(rows).sort_values(["powertrain_class", "rows"], ascending=[True, False])


def build_prefix_profile(df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for length in range(3, 13):
        prefix = df["__vin_clean"].str[:length]
        grouped = df.groupby(prefix, dropna=False)
        sizes = grouped.size()
        model_nunique = grouped["__model_clean"].nunique(dropna=False)
        brand_nunique = grouped["__brand_clean"].nunique(dropna=False)
        rows.append(
            {
                "prefix_length": length,
                "groups": int(len(sizes)),
                "singleton_groups": int((sizes == 1).sum()),
                "rows_in_mixed_model_groups": int(sizes[model_nunique > 1].sum()),
                "rows_in_mixed_brand_groups": int(sizes[brand_nunique > 1].sum()),
            }
        )
    return pd.DataFrame(rows)


def build_vin_standard_verification(df: pd.DataFrame) -> pd.DataFrame:
    checks = [
        ("total_rows", len(df)),
        ("standard_17_char_vin_rows", int(df["__vin_valid"].sum())),
        ("invalid_or_partial_vin_rows", int((~df["__vin_valid"]).sum())),
        ("check_digit_match_rows", int(df["__vin_check_digit_status"].eq("match").sum())),
        ("check_digit_mismatch_rows", int(df["__vin_check_digit_status"].eq("mismatch").sum())),
        (
            "check_digit_not_checked_invalid_or_partial_rows",
            int(df["__vin_check_digit_status"].eq("not_checked_invalid_or_partial_vin").sum()),
        ),
        ("production_year_present_rows", int(df["__production_year"].notna().sum())),
        (
            "vin_model_year_matches_production_rows",
            int(df["__vin_model_year_matches_production"].eq(True).sum()),
        ),
        (
            "vin_model_year_differs_from_production_rows",
            int(df["__vin_model_year_matches_production"].eq(False).sum()),
        ),
    ]

    return pd.DataFrame(
        {
            "check": [name for name, _ in checks],
            "rows": [value for _, value in checks],
        }
    )


def build_group_summary(df: pd.DataFrame, source_columns: list[str]) -> pd.DataFrame:
    summary_rows: list[dict[str, object]] = []
    for group_id, group in df.groupby("__group_id", sort=False):
        row: dict[str, object] = {
            "group_id": group_id,
            "rows": int(len(group)),
            "vin_prefix8": group["__vin_prefix8"].iloc[0],
            "canonical_model": group["__model_canonical"].iloc[0],
            "valid_vin_rows": int(group["__vin_valid"].sum()),
            "check_digit_match_rows": int(group["__vin_check_digit_status"].eq("match").sum()),
            "check_digit_mismatch_rows": int(group["__vin_check_digit_status"].eq("mismatch").sum()),
            "model_correction_rows": int(group["__model_corrected"].sum()),
            "vin_model_year_codes": top_counts(group["__vin_model_year_code_10"], 5),
            "vin_model_years_decoded": top_counts(group["__vin_model_year_decoded"], 5),
            "vin_plant_codes": top_counts(group["__vin_plant_code_11"], 5),
            "vin_engine_inferred": group["__vin_engine_inferred"].iloc[0],
            "vin_engine_inference_status": group["__vin_engine_inference_status"].iloc[0],
            "vin_engine_inference_majority_pct": group["__vin_engine_inference_majority_pct"].iloc[0],
            "vin_engine_inference_top_values": group["__vin_engine_inference_top_values"].iloc[0],
            "powertrain_class": top_counts(group["__powertrain_class"], 5),
            "powertrain_confidence": top_counts(group["__powertrain_confidence"], 5),
            "powertrain_evidence": top_counts(group["__powertrain_evidence"], 5),
        }
        for column in source_columns:
            majority_value, majority_count, unique_count, majority_share, alternatives = majority_stats(group[column])
            safe_name = normalize_text(column).replace(" ", "_").replace("/", "_")[:45]
            row[f"{safe_name}__majority"] = majority_value
            row[f"{safe_name}__majority_count"] = majority_count
            row[f"{safe_name}__unique_count"] = unique_count
            row[f"{safe_name}__top_values"] = alternatives
            if column in source_columns[7:]:
                row[f"{safe_name}__majority_pct"] = round(majority_share, 4)
        summary_rows.append(row)
    return pd.DataFrame(summary_rows).sort_values(["rows", "group_id"], ascending=[False, True])


def build_discrepancies(df: pd.DataFrame, characteristic_columns: list[str]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for group_id, group in df.groupby("__group_id", sort=False):
        if len(group) <= 1:
            continue
        for column in characteristic_columns:
            majority_value, majority_count, unique_count, majority_share, alternatives = majority_stats(group[column])
            if unique_count <= 1:
                continue
            rows.append(
                {
                    "group_id": group_id,
                    "rows": int(len(group)),
                    "vin_prefix8": group["__vin_prefix8"].iloc[0],
                    "canonical_model": group["__model_canonical"].iloc[0],
                    "column": column,
                    "unique_values": unique_count,
                    "majority_value": majority_value,
                    "majority_count": majority_count,
                    "majority_pct": round(majority_share, 4),
                    "top_values": alternatives,
                }
            )
    discrepancies = pd.DataFrame(rows)
    if discrepancies.empty:
        return discrepancies
    return discrepancies.sort_values(["majority_pct", "rows"], ascending=[True, False])


def build_quality_sheets(df: pd.DataFrame, source_columns: list[str], vin_col: str, model_col: str) -> dict[str, pd.DataFrame]:
    missing = pd.DataFrame(
        [
            {
                "column_letter": excel_col_letter(index),
                "column": column,
                "missing_or_blank_rows": int(df[column].map(normalize_text).eq("").sum()),
                "non_blank_rows": int(df[column].map(normalize_text).ne("").sum()),
                "unique_non_blank_values": int(df[column].map(normalize_text).replace("", pd.NA).dropna().nunique()),
            }
            for index, column in enumerate(source_columns, start=1)
        ]
    )

    invalid_columns = [
        source_columns[0],
        model_col,
        vin_col,
        "__vin_clean",
        "__vin_length",
        "__vin_valid",
        "__vin_check_digit_status",
        "__group_id",
    ]
    invalid_vins = df.loc[~df["__vin_valid"], invalid_columns].copy()

    check_digit_mismatches = df.loc[
        df["__vin_check_digit_status"].eq("mismatch"),
        [
            source_columns[0],
            model_col,
            vin_col,
            "__vin_clean",
            "__vin_check_digit_9",
            "__vin_check_digit_expected",
            "__vin_wmi_1_3",
            "__vin_vds_4_8",
            "__group_id",
        ],
    ].copy()

    model_year_mismatches = df.loc[
        df["__vin_model_year_matches_production"].eq(False),
        [
            source_columns[0],
            model_col,
            vin_col,
            "__vin_clean",
            "__vin_model_year_code_10",
            "__vin_model_year_candidates",
            "__vin_model_year_decoded",
            "__production_year",
            "__group_id",
        ],
    ].copy()

    duplicate_vin_rows = df[df["__vin_valid"]].groupby("__vin_clean").filter(lambda group: len(group) > 1)
    duplicate_vins = (
        duplicate_vin_rows.groupby("__vin_clean")
        .agg(
            rows=("__vin_clean", "size"),
            models=("__model_canonical", lambda values: top_counts(values, 5)),
            groups=("__group_id", lambda values: top_counts(values, 5)),
        )
        .reset_index()
        .sort_values("rows", ascending=False)
    )

    return {
        "missing_by_column": missing,
        "invalid_vins": invalid_vins,
        "check_digit_mismatches": check_digit_mismatches,
        "model_year_mismatches": model_year_mismatches,
        "duplicate_vins": duplicate_vins,
    }


def write_workbook(output_path: Path, sheets: dict[str, pd.DataFrame]) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet_name, data in sheets.items():
            safe_sheet_name = sheet_name[:31]
            data.to_excel(writer, sheet_name=safe_sheet_name, index=False)

        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_cells in worksheet.columns:
                header = str(column_cells[0].value or "")
                width = min(max(len(header) + 2, 12), 42)
                worksheet.column_dimensions[column_cells[0].column_letter].width = width


def organize(input_path: Path, output_path: Path) -> None:
    df = pd.read_excel(input_path, dtype=str).fillna("")
    source_columns = list(df.columns)
    model_col = source_columns[9]
    vin_col = source_columns[10]
    vehicle_type_col = source_columns[7]
    brand_col = source_columns[8]
    displacement_col = source_columns[15]
    production_year_col = source_columns[17]

    df.insert(0, "__source_row", range(2, len(df) + 2))
    source_columns = [column for column in df.columns if not str(column).startswith("__")]

    df["__vin_clean"] = df[vin_col].map(clean_vin)
    df["__vin_length"] = df["__vin_clean"].str.len()
    df["__vin_valid"] = df["__vin_clean"].map(lambda value: bool(VIN_RE.fullmatch(value)))
    df["__vin_wmi_1_3"] = df["__vin_clean"].str[:3]
    df["__vin_prefix3_wmi"] = df["__vin_wmi_1_3"]
    df["__vin_prefix8"] = df["__vin_clean"].str[:8].where(df["__vin_clean"].str.len().ge(8), "VIN_TOO_SHORT")
    df["__vin_wmi_vds_1_8"] = df["__vin_prefix8"]
    df["__vin_vds_4_8"] = df["__vin_clean"].str[3:8]
    df["__vin_check_digit_9"] = df["__vin_clean"].str[8:9]
    df["__vin_check_digit_expected"] = df["__vin_clean"].map(expected_check_digit)
    df["__vin_check_digit_status"] = df["__vin_clean"].map(check_digit_status)
    df["__vin_model_year_code_10"] = df["__vin_clean"].str[9:10]
    df["__vin_plant_code_11"] = df["__vin_clean"].str[10:11]
    df["__vin_serial_12_17"] = df["__vin_clean"].str[11:17]
    df["__production_year"] = df[production_year_col].map(parse_year)
    df["__vin_model_year_candidates"] = df["__vin_model_year_code_10"].map(lambda code: ", ".join(map(str, model_year_candidates(code))))
    df["__vin_model_year_decoded"] = [
        decode_model_year(year_code, production_year)
        for year_code, production_year in zip(df["__vin_model_year_code_10"], df["__production_year"])
    ]
    df["__vin_model_year_matches_production"] = df["__vin_model_year_decoded"].eq(df["__production_year"]).astype("object")
    df.loc[df["__production_year"].isna() | df["__vin_model_year_decoded"].isna(), "__vin_model_year_matches_production"] = pd.NA
    df["__model_clean"] = df[model_col].map(normalize_text)
    df["__brand_clean"] = df[brand_col].map(normalize_text)
    df["__engine_displacement_clean"] = df[displacement_col].map(normalize_text)

    df["__model_canonical"], model_mapping = canonicalize_models(df)
    df["__model_corrected"] = df["__model_clean"].ne(df["__model_canonical"])
    df["__group_seed"] = df["__vin_prefix8"] + "|" + df["__model_canonical"].replace("", "MODEL_BLANK")
    df["__group_id"] = make_group_ids(df)
    group_counts = df["__group_id"].value_counts()
    df["__group_row_count"] = df["__group_id"].map(group_counts)
    df["__group_confidence"] = "high"
    df.loc[~df["__vin_valid"], "__group_confidence"] = "medium_partial_vin"
    df.loc[df["__model_canonical"].eq(""), "__group_confidence"] = "low_missing_model"
    df = add_engine_inference(df)
    df = add_powertrain_inference(df, model_col, brand_col, vehicle_type_col)

    prefix_profile = build_prefix_profile(df)
    vin_standard_verification = build_vin_standard_verification(df)
    engine_inference = build_engine_inference(df)
    powertrain_inference = build_powertrain_inference(df)
    summary = build_group_summary(df, source_columns)
    characteristic_columns = source_columns[7:9] + source_columns[11:]
    discrepancies = build_discrepancies(df, characteristic_columns)
    quality_sheets = build_quality_sheets(df, source_columns, vin_col, model_col)

    correction_sheet = model_mapping[model_mapping["original_model_clean"].ne(model_mapping["canonical_model"])].copy()
    if correction_sheet.empty:
        correction_sheet = model_mapping.head(0).copy()

    output_columns = [
        "__group_id",
        "__group_row_count",
        "__group_confidence",
        "__source_row",
        "__vin_clean",
        "__vin_valid",
        "__vin_wmi_1_3",
        "__vin_prefix8",
        "__vin_wmi_vds_1_8",
        "__vin_vds_4_8",
        "__vin_check_digit_9",
        "__vin_check_digit_expected",
        "__vin_check_digit_status",
        "__vin_model_year_code_10",
        "__vin_model_year_candidates",
        "__vin_model_year_decoded",
        "__production_year",
        "__vin_model_year_matches_production",
        "__vin_plant_code_11",
        "__vin_serial_12_17",
        "__engine_displacement_clean",
        "__vin_engine_descriptor_source",
        "__vin_engine_inferred",
        "__vin_engine_inference_status",
        "__vin_engine_inference_majority_pct",
        "__vin_engine_inference_top_values",
        "__powertrain_class",
        "__powertrain_confidence",
        "__powertrain_evidence",
        "__model_clean",
        "__model_canonical",
        "__model_corrected",
    ] + source_columns

    organized_rows = df[output_columns].sort_values(["__group_row_count", "__group_id", "__vin_clean"], ascending=[False, True, True])

    sheets = {
        "organized_rows": organized_rows,
        "group_summary": summary,
        "discrepancies": discrepancies,
        "model_corrections": correction_sheet,
        "engine_inference": engine_inference,
        "powertrain_inference": powertrain_inference,
        "vin_standard_verification": vin_standard_verification,
        "vin_prefix_profile": prefix_profile,
        **quality_sheets,
    }
    write_workbook(output_path, sheets)


def main() -> None:
    parser = argparse.ArgumentParser(description="Organize a vehicle registration workbook by VIN and model.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    output = args.output
    if output is None:
        output = args.input.with_name(args.input.stem + "_organized.xlsx")
    organize(args.input, output)
    print(output)


if __name__ == "__main__":
    main()