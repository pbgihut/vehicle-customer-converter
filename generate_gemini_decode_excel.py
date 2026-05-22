from __future__ import annotations

import argparse
import importlib.util
import re
from pathlib import Path
from typing import Any

import pandas as pd


def load_gemini_decoder(script_path: Path):
    spec = importlib.util.spec_from_file_location("gemini_code", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.VINDecoder


def clean_text(value: object) -> str:
    if pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value).replace("\xa0", " ").replace("\u200b", " ").strip())


def clean_vin(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", clean_text(value).upper())


def attr_value(attributes: Any, key: str) -> str:
    if isinstance(attributes, dict):
        return clean_text(attributes.get(key, ""))
    return ""


def decode_row(vin_decoder, vin: str) -> dict[str, object]:
    decoder = vin_decoder(vin)
    decoded = decoder.decode()
    if "Error" in decoded:
        return {
            "gemini_error": decoded["Error"],
            "gemini_structure_check_pass": False,
        }

    validation = decoded.get("Validation", {})
    wmi = decoded.get("World Manufacturer Identifier (WMI)", {})
    vds = decoded.get("Vehicle Descriptor Section (VDS)", {})
    vis = decoded.get("Vehicle Identifier Section (VIS)", {})
    attributes = vds.get("Decoded Heuristic Attributes", {})

    return {
        "gemini_error": "",
        "gemini_structure_check_pass": validation.get("Structure Check Pass", ""),
        "gemini_check_digit_provided": validation.get("Check Digit Provided", ""),
        "gemini_check_digit_calculated": validation.get("Check Digit Calculated", ""),
        "gemini_mathematical_integrity_pass": validation.get("Mathematical Integrity Pass", ""),
        "gemini_wmi_block": wmi.get("WMI Block", ""),
        "gemini_geographic_region": wmi.get("Geographic Region", ""),
        "gemini_country_of_assembly": wmi.get("Country of Assembly", ""),
        "gemini_resolved_corporate_entity": wmi.get("Resolved Corporate Entity", ""),
        "gemini_full_vds_string": vds.get("Full VDS String", ""),
        "gemini_position_4_8_code": vds.get("Position 4-8 Code", ""),
        "gemini_vehicle_type": attr_value(attributes, "Vehicle Type"),
        "gemini_model_ecosystem": attr_value(attributes, "Model Ecosystem"),
        "gemini_trim_tier": attr_value(attributes, "Trim Tier"),
        "gemini_powertrain_specs": attr_value(attributes, "Powertrain Specs"),
        "gemini_battery_setup": attr_value(attributes, "Battery Setup"),
        "gemini_descriptor_core": attr_value(attributes, "Descriptor Core"),
        "gemini_platform_information": attr_value(attributes, "Platform Information"),
        "gemini_note": attr_value(attributes, "Note"),
        "gemini_model_year_character": vis.get("Model Year Character", ""),
        "gemini_resolved_model_year": vis.get("Resolved Model Year", ""),
        "gemini_assembly_plant_code": vis.get("Assembly Plant Identifier Code", ""),
        "gemini_sequential_serial": vis.get("Sequential Production Serial", ""),
    }


def top_counts(series: pd.Series, limit: int = 15) -> pd.DataFrame:
    counts = series.fillna("<blank>").astype(str).value_counts(dropna=False).head(limit)
    return counts.rename_axis("value").reset_index(name="rows")


def write_workbook(output_path: Path, sheets: dict[str, pd.DataFrame]) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_cells in worksheet.columns:
                header = str(column_cells[0].value or "")
                worksheet.column_dimensions[column_cells[0].column_letter].width = min(max(len(header) + 2, 12), 42)


def generate(input_path: Path, gemini_script_path: Path, output_path: Path) -> None:
    vin_decoder = load_gemini_decoder(gemini_script_path)
    df = pd.read_excel(input_path, dtype=str).fillna("")
    source_columns = list(df.columns)
    model_col = source_columns[9]
    vin_col = source_columns[10]

    decoded_rows: list[dict[str, object]] = []
    for source_index, row in df.iterrows():
        vin_clean = clean_vin(row[vin_col])
        decoded = decode_row(vin_decoder, vin_clean)
        decoded_rows.append(
            {
                "source_row": int(source_index) + 2,
                "source_model": row[model_col],
                "source_vin": row[vin_col],
                "vin_clean": vin_clean,
                **decoded,
            }
        )

    decoded_df = pd.DataFrame(decoded_rows)
    summary = pd.DataFrame(
        [
            {"metric": "total_rows", "rows": len(decoded_df)},
            {"metric": "structure_check_pass_rows", "rows": int(decoded_df["gemini_structure_check_pass"].eq(True).sum())},
            {"metric": "structure_check_fail_rows", "rows": int(decoded_df["gemini_structure_check_pass"].eq(False).sum())},
            {
                "metric": "check_digit_pass_rows",
                "rows": int(decoded_df["gemini_mathematical_integrity_pass"].eq(True).sum()),
            },
            {
                "metric": "check_digit_fail_rows",
                "rows": int(decoded_df["gemini_mathematical_integrity_pass"].eq(False).sum()),
            },
        ]
    )

    wmi_summary = (
        decoded_df.groupby(["gemini_wmi_block", "gemini_country_of_assembly", "gemini_resolved_corporate_entity"], dropna=False)
        .agg(
            rows=("vin_clean", "size"),
            check_digit_pass_rows=("gemini_mathematical_integrity_pass", lambda values: int(values.eq(True).sum())),
            check_digit_fail_rows=("gemini_mathematical_integrity_pass", lambda values: int(values.eq(False).sum())),
        )
        .reset_index()
        .sort_values("rows", ascending=False)
    )

    sheets = {
        "gemini_decoded_rows": decoded_df,
        "gemini_summary": summary,
        "gemini_wmi_summary": wmi_summary,
        "gemini_errors": decoded_df[decoded_df["gemini_error"].ne("")].copy(),
        "top_corporate_entities": top_counts(decoded_df["gemini_resolved_corporate_entity"]),
        "top_vehicle_types": top_counts(decoded_df["gemini_vehicle_type"]),
        "top_powertrain_specs": top_counts(decoded_df["gemini_powertrain_specs"]),
    }
    write_workbook(output_path, sheets)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate an Excel workbook from gemini-code.py VINDecoder output.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--gemini-script", type=Path, default=Path("gemini-code.py"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    output_path = args.output or args.input.with_name(args.input.stem + "_gemini_decode.xlsx")
    generate(args.input, args.gemini_script, output_path)
    print(output_path)


if __name__ == "__main__":
    main()