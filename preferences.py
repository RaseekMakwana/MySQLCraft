"""Tools > Preferences window and saved settings.

Settings are stored in %APPDATA%\\MySQLCraftTool\\settings.json.
"""
import json
import os
import tkinter as tk
from tkinter import messagebox, ttk

from license_core import APP_DIR  # %APPDATA%\MySQLCraftTool (moved there from SQLCraftTool / MySQLQueryTool)
SETTINGS_FILE = os.path.join(APP_DIR, "settings.json")

ROW_LIMIT_MIN, ROW_LIMIT_MAX = 1, 1_000_000
PANELS = {"query": True, "table": True, "result": True}  # Window menu
DEFAULTS = {"row_limit": 1000, "theme": "light", "auto_upper": True, "panels": PANELS}
THEMES = {"light": "Light (blue / white)", "dark": "Dark (charcoal)"}


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    settings = {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}
    try:  # guard against a hand-edited file
        settings["row_limit"] = min(ROW_LIMIT_MAX, max(ROW_LIMIT_MIN, int(settings["row_limit"])))
    except (TypeError, ValueError):
        settings["row_limit"] = DEFAULTS["row_limit"]
    if settings["theme"] not in THEMES:
        settings["theme"] = DEFAULTS["theme"]
    settings["auto_upper"] = bool(settings.get("auto_upper", True))
    p = settings.get("panels")
    settings["panels"] = {k: bool(p.get(k, v)) if isinstance(p, dict) else v
                          for k, v in PANELS.items()}
    return settings


def save_settings(settings):
    os.makedirs(APP_DIR, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def _muted():
    try:
        import theme
        return theme.c("muted")
    except Exception:
        return "#666666"


class PreferencesDialog(tk.Toplevel):
    """Modal. on_apply(settings) is called after settings are saved (OK or Apply)."""

    def __init__(self, master, on_apply=None):
        super().__init__(master)
        self.title("Preferences")
        self.resizable(False, False)
        self.transient(master)
        self.on_apply = on_apply
        self.settings = load_settings()

        outer = ttk.Frame(self, padding=8)
        outer.pack(fill="both", expand=True)
        nb = ttk.Notebook(outer)
        nb.pack(fill="both", expand=True)

        # ----- General tab -----
        general = ttk.Frame(nb, padding=10)
        nb.add(general, text="General")

        grp = ttk.LabelFrame(general, text=" Query results ", padding=(10, 6))
        grp.pack(fill="x")
        ttk.Label(grp, text="Number of rows to display", underline=0).grid(
            row=0, column=0, sticky="w")
        self.v_rows = tk.StringVar(value=str(self.settings["row_limit"]))
        self.e_rows = ttk.Spinbox(grp, textvariable=self.v_rows, from_=ROW_LIMIT_MIN,
                                  to=ROW_LIMIT_MAX, increment=100, width=12)
        self.e_rows.grid(row=0, column=1, sticky="w", padx=(12, 0))
        ttk.Label(grp, text="rows", foreground=_muted()).grid(row=0, column=2, sticky="w",
                                                            padx=(6, 0))
        ttk.Label(grp, wraplength=380, foreground=_muted(), justify="left", text=(
            "A SELECT without its own LIMIT shows at most this many records in the data "
            "table. A LIMIT written in the query is always used as written. Large numbers "
            "make queries slower.")).grid(row=1, column=0, columnspan=3, sticky="w",
                                         pady=(8, 0))

        look = ttk.LabelFrame(general, text=" Appearance ", padding=(10, 6))
        look.pack(fill="x", pady=(12, 0))
        ttk.Label(look, text="Theme", underline=0).grid(row=0, column=0, sticky="w")
        self.v_theme = tk.StringVar(value=self.settings["theme"])
        for i, (key, label) in enumerate(THEMES.items()):
            ttk.Radiobutton(look, text=label, value=key, variable=self.v_theme).grid(
                row=0, column=1 + i, sticky="w", padx=(12, 0))
        ttk.Label(look, foreground=_muted(), text="A new theme is applied when the "
                  "program restarts.").grid(row=1, column=0, columnspan=3, sticky="w",
                                            pady=(8, 0))

        ed = ttk.LabelFrame(general, text=" Query editor ", padding=(10, 6))
        ed.pack(fill="x", pady=(12, 0))
        self.v_upper = tk.BooleanVar(value=bool(self.settings.get("auto_upper", True)))
        ttk.Checkbutton(ed, text="Uppercase SQL keywords as you type",
                        variable=self.v_upper).grid(row=0, column=0, sticky="w")
        ttk.Label(ed, wraplength=380, foreground=_muted(), justify="left", text=(
            "select ... from ... where  becomes  SELECT ... FROM ... WHERE. Table and "
            "column names, quoted text and comments are left as written. "
            "Ctrl+Shift+U does the same for a selection or the whole query.")).grid(
            row=1, column=0, sticky="w", pady=(6, 0))

        # ----- buttons -----
        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(12, 0))
        ttk.Button(btns, text="Restore Defaults", command=self._defaults).pack(side="left")
        ttk.Button(btns, text="Apply", width=10, command=self._apply).pack(side="right")
        ttk.Button(btns, text="Cancel", width=10, command=self.destroy).pack(
            side="right", padx=(0, 6))
        ttk.Button(btns, text="OK", width=10, default="active", command=self._ok).pack(
            side="right", padx=(0, 6))

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Alt-n>", lambda e: self.e_rows.focus_set())

        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        y = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.grab_set()
        self.e_rows.focus_set()
        self.e_rows.selection_range(0, "end")

    def _read(self):
        text = self.v_rows.get().strip().replace(",", "")
        if not text.isdigit() or not ROW_LIMIT_MIN <= int(text) <= ROW_LIMIT_MAX:
            messagebox.showerror("Preferences", f"Number of rows must be a whole number "
                                 f"from {ROW_LIMIT_MIN:,} to {ROW_LIMIT_MAX:,}.", parent=self)
            self.e_rows.focus_set()
            return None
        return {**self.settings, "row_limit": int(text), "theme": self.v_theme.get(),
                "auto_upper": bool(self.v_upper.get())}

    def _apply(self):
        new = self._read()
        if new is None:
            return False
        try:
            save_settings(new)
        except OSError as ex:
            messagebox.showerror("Preferences", f"Could not save settings:\n{ex}", parent=self)
            return False
        self.settings = new
        self.v_rows.set(str(new["row_limit"]))
        if self.on_apply:
            self.on_apply(new)
        return True

    def _ok(self):
        if self._apply():
            self.destroy()

    def _defaults(self):
        self.v_rows.set(str(DEFAULTS["row_limit"]))
        self.v_theme.set(DEFAULTS["theme"])
        self.v_upper.set(DEFAULTS["auto_upper"])
