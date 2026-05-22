# One-file Windows app. Run:  .\build_windows_app.ps1
# Embeds everything from app_bundle/ (database + column_map.txt).

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None
root = Path(SPECPATH)
bundle = root / "app_bundle"

hiddenimports = collect_submodules("openpyxl")

datas = []
for name in ("hard_reference_database.xlsx", "column_map.txt"):
    path = bundle / name
    if not path.is_file():
        raise SystemExit(
            f"ERROR: Missing {path}\n"
            "Run:  python prepare_app_bundle.py\n"
            "Or place the files in app_bundle/ and fix app_bundle/build_config.json"
        )
    datas.append((str(path), "."))

a = Analysis(
    ["vehicle_customer_gui.py"],
    pathex=[str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Convert Vehicle Data",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
