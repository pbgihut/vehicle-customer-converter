# Vehicle Customer Delivery App

This folder contains a local script that converts customer raw registration data into the customer workbook template while keeping the VIN logic and hard-reference lookup separate and auditable.

## Windows desktop app (recommended for customers)

Send them **one file**: `Convert Vehicle Data.exe`. They double-click it — no Python, no zip, no terminal.

### Build in the cloud (GitHub Actions — no Windows PC)

1. Push this repo to GitHub.
2. Ensure `app_bundle/hard_reference_database.xlsx` is committed **or** `app_bundle/build_config.json` points at workbooks that exist in the repo (so CI can build the database).
3. Open the repo on GitHub → **Actions** → **Build Windows app** → **Run workflow** (or push to `main`/`master`).
4. When the run finishes (green), open the run → **Artifacts** → download **Convert-Vehicle-Data-Windows** (zip with the `.exe` and how-to text).
5. Send customers `Convert Vehicle Data.exe` from that zip.

Edit `app_bundle/column_map.txt` before pushing if you need bundled column aliases; each push rebuilds the exe.

### Build on a Windows machine (optional)

1. Edit `app_bundle/build_config.json` — paths to your reference workbooks (used to build the database).
2. Edit `app_bundle/column_map.txt` — any default column aliases to ship inside the app.
3. Run:

```powershell
.\build_windows_app.ps1
```

The builder runs `prepare_app_bundle.py` (database + column map), then PyInstaller. Output: `dist\Convert Vehicle Data.exe`.

Rebuild the embedded database from sources: `.\build_windows_app.ps1 -ForceDb`

**Customer steps:**

1. Double-click `Convert Vehicle Data.exe` (put it on Desktop if they like).
2. **Step 1** — pick raw registration Excel.
3. **Step 2** — pick template Excel.
4. Click **Create my Excel file**.
5. Result opens automatically in Excel, saved beside the raw file as `{raw_name}_customer_result.xlsx`.

Include `CUSTOMER_HOW_TO_USE.txt` for SmartScreen (“More info” → “Run anyway”) the first time.

**Unusual column names:** edit `app_bundle/column_map.txt` before building, or rebuild after changing mappings there.

**Run the GUI from source (development):**

```zsh
python3 vehicle_customer_gui.py
```

## Files To Give The Customer (command-line bundle)

- `vehicle_customer_delivery_app.py`
- `organize_vehicle_dataset.py`
- `generate_customer_template_output.py`
- `build_hard_reference_database.py`
- `hard_reference_database.xlsx`
- `requirements_vehicle_customer_app.txt`

The customer also needs their raw workbook and the template workbook whose headers should be copied.

## Install Once

```zsh
python3 -m pip install -r requirements_vehicle_customer_app.txt
```

## Run For April 2026 Registration Raw Data

```zsh
python3 vehicle_customer_delivery_app.py \
  --raw "Đăng ký 04.26/Xe_moi_20260506_084832.xlsx" \
  --template "Đăng ký 04.26/YTD 2026 - Apr.xlsx" \
  --reference-db hard_reference_database.xlsx \
  --output "Đăng ký 04.26/Xe_moi_20260506_084832_customer_result.xlsx"
```

This writes the main customer data sheet using the `Data 2026_Apr` column order.

## Run For Full 2025 Raw Data

```zsh
python3 vehicle_customer_delivery_app.py \
  --raw "Data thô_Full 2025.xlsx" \
  --template "Data 2025 đã xử lý.xlsx" \
  --reference-db hard_reference_database.xlsx \
  --output "Data thô_Full 2025_customer_result.xlsx"
```

This writes the main customer data sheet using the `Data đã clean_2025` column order.

## Output Sheets

- Main data sheet: same sheet name and column order as the selected customer template sheet.
- `VIN logic`: plain-language VIN breakdown in the order `vin_1-3`, meaning, `vin_4-8`, meaning, `vin_9`, meaning, etc.
- `quality_summary`: row counts, VIN validity, check-digit warnings, and model correction counts.
- `schema_mapping`: which raw input column was used for each needed field, such as `vin`, `brand`, `model`, `province`, `production_year`, and `displacement`.
- `typo_cleanup_report`: normalized brands, province mappings, VIN cleaning, model reference corrections, and engine-type source notes.
- `discrepancies_to_review`: groups where rows with the same VIN/model pattern still disagree on important fields.

## If Raw Columns Move Or Have Different Names

Column position does not matter. The app reads by header name, not by Excel column letter.

For common header differences, the app recognizes aliases such as `VIN`, `Vincode`, `Chassis No`, `Số khung`, `Brand`, `Make`, `Nhãn hiệu`, `Model`, `Dòng xe`, `Province`, and `Registered Province`.

For safe fields, it can also infer by values. For example, if the VIN header is unknown but one column contains mostly valid 17-character VINs, the app can identify it.

If a customer uses unusual names, pass manual mappings:

```zsh
python3 vehicle_customer_delivery_app.py \
  --raw "customer_raw.xlsx" \
  --template "customer_template.xlsx" \
  --reference-db hard_reference_database.xlsx \
  --output "customer_result.xlsx" \
  --column-map vin="Chassis No" \
  --column-map brand="Maker" \
  --column-map model="Commercial Name" \
  --column-map production_year="MFG Year"
```

If the app cannot identify a required field (`vin`, `brand`, or `model`), it stops and prints the raw columns it saw plus the `--column-map` command needed to fix it. It does not silently guess those fields.

## Notes

- VIN check-digit mismatch is treated as a warning, not an automatic invalid VIN, because some Vietnam/non-US data may not follow the ISO/NHTSA check-digit rule strictly.
- Province/city mapping uses `hard_reference_database.xlsx`, including the 2025 Vietnam province merger reference from Nghị quyết 202/2025/QH15.
- Engine Type is reduced to the customer-friendly set: `Diesel`, `EV`, `HEV`, `Gasoline`, `PHEV`.
- To test quickly, add `--max-rows 500` to either command.