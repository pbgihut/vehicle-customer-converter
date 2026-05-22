"""Foolproof desktop app: pick two Excel files, get the result. No terminal."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from tkinter import END, StringVar, Text, Tk, filedialog, messagebox, ttk

from vehicle_customer_delivery_app import parse_column_overrides, process


APP_TITLE = "Vehicle Data Converter"
EXE_NAME = "Convert Vehicle Data"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundled_resource(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / name


def read_column_map_file(path: Path) -> list[str]:
    if not path.is_file():
        return []
    lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" in stripped:
            lines.append(stripped)
    return lines


def bundle_candidates(name: str) -> list[Path]:
    paths = [bundled_resource(name), app_dir() / "app_bundle" / name]
    seen: set[Path] = set()
    ordered: list[Path] = []
    for path in paths:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(path)
    return ordered


def reference_db_path() -> Path:
    """Bundled at build time; optional override beside the exe for support updates."""
    override = app_dir() / "hard_reference_database.xlsx"
    if override.is_file():
        return override
    for candidate in bundle_candidates("hard_reference_database.xlsx"):
        if candidate.is_file():
            return candidate
    return override


def output_path_for(raw: Path) -> Path:
    return raw.with_name(f"{raw.stem}_customer_result.xlsx")


def load_column_maps() -> list[str]:
    """Bundled column_map.txt from builder, then optional override next to the exe."""
    lines: list[str] = []
    seen_files: set[Path] = set()
    for path in [*bundle_candidates("column_map.txt"), app_dir() / "column_map.txt"]:
        resolved = path.resolve()
        if resolved in seen_files or not path.is_file():
            continue
        seen_files.add(resolved)
        lines.extend(read_column_map_file(path))
    return lines


def open_path(path: Path) -> None:
    path = path.resolve()
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


def friendly_error(exc: BaseException) -> str:
    text = str(exc).strip()
    if isinstance(exc, KeyError) and "column" in text.lower():
        return (
            "We could not match some columns in your raw file to the expected fields "
            "(VIN, brand, model).\n\n"
            f"Details: {text}\n\n"
            "Ask your support contact to update column mappings in the app bundle and rebuild."
        )
    if isinstance(exc, FileNotFoundError):
        return f"A file was missing:\n{text}"
    return f"Something went wrong:\n{text}"


class VehicleCustomerApp(Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.minsize(520, 420)
        self.geometry("560x480")
        try:
            self.tk.call("tk", "scaling", 1.35)
        except Exception:
            pass

        self.raw_path = StringVar()
        self.template_path = StringVar()
        self.busy = False
        self.last_output: Path | None = None
        self.column_maps = load_column_maps()

        ref = reference_db_path()
        if not ref.is_file():
            messagebox.showerror(
                APP_TITLE,
                "This app is missing its built-in reference database.\n\n"
                "Please download a fresh copy of the app from your provider.",
            )
            self.destroy()
            return

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        if sys.platform == "win32":
            style.theme_use("vista")

        outer = ttk.Frame(self, padding=20)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text=APP_TITLE, font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            outer,
            text="1. Choose your raw registration file\n2. Choose your template file\n3. Click the button — done",
            font=("Segoe UI", 11),
            foreground="#333",
        ).pack(anchor="w", pady=(8, 20))

        self._step_button(outer, "Step 1 — Raw registration file (.xlsx)", self._pick_raw)
        self.raw_label = ttk.Label(outer, text="No file chosen yet", foreground="#666", wraplength=500)
        self.raw_label.pack(anchor="w", pady=(4, 14))

        self._step_button(outer, "Step 2 — Template file (.xlsx)", self._pick_template)
        self.template_label = ttk.Label(outer, text="No file chosen yet", foreground="#666", wraplength=500)
        self.template_label.pack(anchor="w", pady=(4, 14))

        self.result_label = ttk.Label(
            outer,
            text="Your result will be saved next to the raw file.",
            foreground="#444",
            wraplength=500,
        )
        self.result_label.pack(anchor="w", pady=(0, 16))

        self.generate_btn = ttk.Button(
            outer,
            text="Create my Excel file",
            command=self._start_generate,
            style="Accent.TButton",
        )
        self.generate_btn.pack(anchor="w", ipady=6)

        try:
            style.configure("Accent.TButton", font=("Segoe UI", 12, "bold"))
        except Exception:
            pass

        self.progress = ttk.Progressbar(outer, mode="indeterminate")
        self.progress.pack(fill="x", pady=(14, 8))

        self.status = ttk.Label(outer, text="Ready when you have chosen both files.", foreground="#555")
        self.status.pack(anchor="w")

        self.detail_log = Text(outer, height=4, wrap="word", font=("Consolas", 9), state="disabled")
        self.detail_log.pack(fill="x", pady=(10, 0))

    def _step_button(self, parent: ttk.Frame, text: str, command) -> None:
        ttk.Button(parent, text=text, command=command).pack(anchor="w", fill="x", ipady=4)

    def _pick_raw(self) -> None:
        path = filedialog.askopenfilename(
            title="Step 1 — Choose raw registration Excel",
            filetypes=[("Excel files", "*.xlsx *.xls")],
        )
        if not path:
            return
        raw = Path(path)
        self.raw_path.set(str(raw))
        self.raw_label.configure(text=raw.name, foreground="#111")
        self._update_result_hint()

    def _pick_template(self) -> None:
        path = filedialog.askopenfilename(
            title="Step 2 — Choose template Excel",
            filetypes=[("Excel files", "*.xlsx *.xls")],
        )
        if not path:
            return
        template = Path(path)
        self.template_path.set(str(template))
        self.template_label.configure(text=template.name, foreground="#111")

    def _update_result_hint(self) -> None:
        raw = self.raw_path.get().strip()
        if not raw:
            return
        out = output_path_for(Path(raw))
        self.result_label.configure(text=f"Result file: {out.name}\nSaved in the same folder as your raw file.")

    def _set_status(self, message: str) -> None:
        self.status.configure(text=message)

    def _log_detail(self, message: str) -> None:
        self.detail_log.configure(state="normal")
        self.detail_log.delete("1.0", END)
        self.detail_log.insert(END, message.rstrip())
        self.detail_log.configure(state="disabled")

    def _ready_paths(self) -> tuple[Path, Path, Path] | None:
        raw_text = self.raw_path.get().strip()
        template_text = self.template_path.get().strip()
        if not raw_text:
            messagebox.showinfo(APP_TITLE, "Please choose your raw registration file (Step 1).")
            return None
        if not template_text:
            messagebox.showinfo(APP_TITLE, "Please choose your template file (Step 2).")
            return None
        raw = Path(raw_text)
        template = Path(template_text)
        if not raw.is_file():
            messagebox.showerror(APP_TITLE, "The raw file could not be found. Please choose it again.")
            return None
        if not template.is_file():
            messagebox.showerror(APP_TITLE, "The template file could not be found. Please choose it again.")
            return None
        return raw, template, output_path_for(raw)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        if busy:
            self.generate_btn.configure(state="disabled")
            self.progress.start(12)
        else:
            self.generate_btn.configure(state="normal")
            self.progress.stop()

    def _start_generate(self) -> None:
        if self.busy:
            return
        paths = self._ready_paths()
        if not paths:
            return
        raw, template, output = paths

        if output.exists():
            replace = messagebox.askyesno(
                APP_TITLE,
                f"{output.name} already exists in that folder.\n\nReplace it?",
                icon="warning",
            )
            if not replace:
                return

        try:
            column_overrides = parse_column_overrides(self.column_maps)
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, f"column_map.txt is invalid:\n{exc}")
            return

        self._set_busy(True)
        self._set_status("Working… please wait. Large files can take a minute.")
        self._log_detail("")

        def worker() -> None:
            try:
                process(raw, template, reference_db_path(), output, column_overrides=column_overrides)
            except Exception as exc:
                self.after(0, lambda: self._on_failed(exc, traceback.format_exc()))
            else:
                self.after(0, lambda: self._on_success(output))

        threading.Thread(target=worker, daemon=True).start()

    def _on_success(self, output: Path) -> None:
        self._set_busy(False)
        self.last_output = output
        self._set_status("Done! Your Excel file is ready.")
        self._log_detail(str(output))
        messagebox.showinfo(
            APP_TITLE,
            f"Finished!\n\nYour file is here:\n{output}\n\nIt will open now.",
        )
        try:
            open_path(output)
        except Exception:
            messagebox.showinfo(APP_TITLE, f"File saved here:\n{output}")

    def _on_failed(self, exc: BaseException, details: str) -> None:
        self._set_busy(False)
        self._set_status("Could not finish. See message below.")
        self._log_detail(details)
        messagebox.showerror(APP_TITLE, friendly_error(exc))

    def _on_close(self) -> None:
        if self.busy:
            if not messagebox.askyesno(APP_TITLE, "Still working. Close anyway?"):
                return
        self.destroy()


def main() -> None:
    VehicleCustomerApp().mainloop()


if __name__ == "__main__":
    main()
