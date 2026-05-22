# App bundle (embedded in `Convert Vehicle Data.exe`)

Edit these files **before** running `build_windows_app.ps1`. The builder copies them into the Windows app.

| File | Purpose |
|------|---------|
| `build_config.json` | Paths to source workbooks used to build `hard_reference_database.xlsx` |
| `column_map.txt` | Column aliases baked into the app (`field=Raw Column Name`) |
| `hard_reference_database.xlsx` | Created by the builder (or place a ready-made copy here) |

## Build flow

```powershell
# 1. Set workbook paths in build_config.json
# 2. Optionally edit column_map.txt
# 3. Build
.\build_windows_app.ps1

# Rebuild database from sources even if xlsx already exists:
.\build_windows_app.ps1 -ForceDb
```

Customers only receive the `.exe` — both files above are inside it.

## GitHub Actions (build without a Windows PC)

Commit `hard_reference_database.xlsx` here (recommended), then use the **Build Windows app** workflow on GitHub. Download the `.exe` from the run artifacts.
