"""'Connect to MySQL Host' dialog with saved connection profiles.

Profiles are stored in %APPDATA%\\MySQLCraftTool\\connections.json.
Saved passwords are encrypted with Windows DPAPI (only your Windows
user account on this PC can decrypt them).
"""
import base64
import copy
import ctypes
import ctypes.wintypes as wt
import json
import os
import socket
import threading
import tkinter as tk

import theme
from tkinter import messagebox, simpledialog, ttk

import pymysql

from license_core import APP_DIR, APP_NAME  #%APPDATA%\MySQLCraftTool (moved there from SQLCraftTool / MySQLQueryTool)
STORE = os.path.join(APP_DIR, "connections.json")

DEFAULT_PROFILE = {
    "host": "localhost", "user": "root", "password": "", "save_password": True,
    "port": 3306, "databases": "", "compress": False,
    "idle_timeout_default": True, "idle_timeout": 28800, "keepalive": "",
}


# ---------------- password encryption (Windows DPAPI) ----------------
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    src = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(src, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else \
        ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def encrypt(text):
    return base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode() if text else ""


def decrypt(token):
    try:
        return _dpapi(base64.b64decode(token), False).decode("utf-8") if token else ""
    except Exception:
        return ""


# ---------------- profile storage ----------------
def load_store():
    try:
        with open(STORE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    profiles = {}
    for name, p in data.get("profiles", {}).items():
        prof = {**DEFAULT_PROFILE, **p}
        prof["password"] = decrypt(p.get("password", ""))
        profiles[name] = prof
    return profiles, data.get("last")


def save_store(profiles, last):
    os.makedirs(APP_DIR, exist_ok=True)
    out = {}
    for name, p in profiles.items():
        q = dict(p)
        q["password"] = encrypt(p["password"]) if p.get("save_password") else ""
        out[name] = q
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"profiles": out, "last": last}, f, indent=2)
    os.replace(tmp, STORE)


def default_database(profile):
    dbs = [d.strip() for d in profile.get("databases", "").split(";") if d.strip()]
    return dbs[0] if dbs else None


def open_connection(profile):
    """Open a pymysql connection for a profile (used by dialog and main app)."""
    init = ["net_read_timeout=600", "net_write_timeout=600"]
    if not profile.get("idle_timeout_default", True):
        t = int(profile.get("idle_timeout") or 28800)
        init += [f"wait_timeout={t}", f"interactive_timeout={t}"]
    conn = pymysql.connect(
        host=profile["host"], port=int(profile.get("port") or 3306),
        user=profile["user"], password=profile.get("password", ""),
        database=default_database(profile), charset="utf8mb4",
        connect_timeout=10, autocommit=True,
        init_command="SET SESSION " + ", ".join(init),
    )
    try:  # TCP keep-alive so idle connections are not silently dropped
        conn._sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except Exception:
        pass
    return conn


# ---------------- dialog ----------------
class ConnectionDialog(tk.Toplevel):
    """Modal dialog. After wait_window(): .result = (profile_name, profile, conn) or None."""

    def __init__(self, master, license_check=None):
        super().__init__(master)
        self.license_check = license_check  # () -> bool, asks to register if expired
        self.title("Connect to MySQL Host")
        self.resizable(False, False)
        self.transient(master)
        self.result = None
        self.busy = False
        self.profiles, last = load_store()
        if not self.profiles:
            self.profiles = {"Local": copy.deepcopy(DEFAULT_PROFILE)}
        self.current = last if last in self.profiles else next(iter(self.profiles))
        self.dirty = False
        self._loading = False

        self._build()
        self._load_profile(self.current)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda e: self._cancel())
        self.bind("<Return>", lambda e: self._connect())

        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        y = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.grab_set()
        self.e_pass.focus_set() if not self.v_pass.get() else self.e_host.focus_set()

    # ---------- layout ----------
    def _build(self):
        outer = ttk.Frame(self, padding=8)
        outer.pack(fill="both", expand=True)

        # Left banner
        banner = tk.Canvas(outer, width=180, height=440, bg="#14607f", highlightthickness=0)
        banner.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, 12))
        self._draw_banner(banner)

        right = ttk.Frame(outer)
        right.grid(row=0, column=1, sticky="nsew")

        # Profile buttons
        btns = ttk.Frame(right)
        btns.pack(fill="x")
        self.b_save = None
        for text, ul, cmd in [("New...", 0, self._new), ("Clone...", 2, self._clone),
                              ("Save", 0, self._save), ("Rename...", 0, self._rename),
                              ("Delete", 0, self._delete)]:
            b = ttk.Button(btns, text=text, underline=ul, command=cmd, width=11)
            b.pack(side="left", padx=(0, 6))
            self.bind(f"<Alt-{text[ul].lower()}>", lambda e, c=cmd: c())
            if text == "Save":
                self.b_save = b

        row = ttk.Frame(right)
        row.pack(fill="x", pady=(12, 8))
        ttk.Label(row, text="Saved Connections", underline=1).pack(side="left")
        self.v_profile = tk.StringVar()
        self.cb = ttk.Combobox(row, textvariable=self.v_profile, state="readonly", width=34)
        self.cb.pack(side="left", padx=(8, 0), fill="x", expand=True)
        self.cb.bind("<<ComboboxSelected>>", self._on_select)
        self.bind("<Alt-a>", lambda e: self.cb.focus_set())

        form = ttk.LabelFrame(right, text=" MySQL ", padding=(10, 8))
        form.pack(fill="both", expand=True)

        self.v_host, self.v_user, self.v_pass = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.v_port, self.v_dbs = tk.StringVar(), tk.StringVar()
        self.v_savepw, self.v_compress = tk.BooleanVar(), tk.BooleanVar()
        self.v_idle_default, self.v_idle = tk.BooleanVar(), tk.StringVar()
        self.v_keepalive = tk.StringVar()

        def lbl(text, ul, r):
            ttk.Label(form, text=text, underline=ul).grid(row=r, column=0, sticky="w", pady=4)

        lbl("MySQL Host Address", 6, 0)
        self.e_host = ttk.Entry(form, textvariable=self.v_host, width=32)
        self.e_host.grid(row=0, column=1, columnspan=2, sticky="we")
        lbl("Username", 0, 1)
        e_user = ttk.Entry(form, textvariable=self.v_user, width=32)
        e_user.grid(row=1, column=1, columnspan=2, sticky="we")
        lbl("Password", 0, 2)
        self.e_pass = ttk.Entry(form, textvariable=self.v_pass, show="●", width=24)
        self.e_pass.grid(row=2, column=1, sticky="we")
        ttk.Checkbutton(form, text="Save Password", variable=self.v_savepw,
                        command=self._mark_dirty).grid(row=2, column=2, sticky="w", padx=(8, 0))
        lbl("Port", -1, 3)
        e_port = ttk.Entry(form, textvariable=self.v_port, width=12)
        e_port.grid(row=3, column=1, sticky="w")
        lbl("Database(s)", 4, 4)
        e_dbs = ttk.Entry(form, textvariable=self.v_dbs, width=32)
        e_dbs.grid(row=4, column=1, columnspan=2, sticky="we")
        ttk.Label(form, text="(Use ';' to separate multiple databases. Leave blank to "
                             "display all)", foreground=theme.c("muted")).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(2, 6))
        for key, widget in (("h", self.e_host), ("u", e_user), ("p", self.e_pass),
                            ("b", e_dbs)):
            self.bind(f"<Alt-{key}>", lambda e, w=widget: w.focus_set())

        ttk.Checkbutton(form, text="Use Compressed Protocol (not supported by driver)",
                        variable=self.v_compress, state="disabled").grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(0, 6))

        bottom = ttk.Frame(form)
        bottom.grid(row=7, column=0, columnspan=3, sticky="we")
        idle = ttk.LabelFrame(bottom, text=" Session Idle Timeout ", padding=(8, 4))
        idle.pack(side="left", fill="y")
        ttk.Radiobutton(idle, text="Default", value=True, variable=self.v_idle_default,
                        command=self._idle_toggle).pack(side="left")
        ttk.Radiobutton(idle, value=False, variable=self.v_idle_default,
                        command=self._idle_toggle).pack(side="left", padx=(8, 0))
        self.e_idle = ttk.Entry(idle, textvariable=self.v_idle, width=8)
        self.e_idle.pack(side="left")
        ttk.Label(idle, text="(seconds)").pack(side="left", padx=(6, 0))
        ka = ttk.LabelFrame(bottom, text=" Keep-Alive Interval ", padding=(8, 4))
        ka.pack(side="left", fill="y", padx=(10, 0))
        ttk.Entry(ka, textvariable=self.v_keepalive, width=8).pack(side="left")
        ttk.Label(ka, text="(seconds)").pack(side="left", padx=(6, 0))

        form.columnconfigure(1, weight=1)

        for v in (self.v_host, self.v_user, self.v_pass, self.v_port, self.v_dbs,
                  self.v_idle, self.v_keepalive):
            v.trace_add("write", lambda *a: self._mark_dirty())

        # Bottom buttons
        ttk.Separator(outer).grid(row=2, column=0, columnspan=2, sticky="we", pady=6)
        foot = ttk.Frame(outer)
        foot.grid(row=3, column=0, columnspan=2, sticky="e")
        self.b_connect = ttk.Button(foot, text="Connect", underline=0, width=16,
                                    command=self._connect, default="active")
        self.b_cancel = ttk.Button(foot, text="Cancel", underline=4, width=16,
                                   command=self._cancel)
        self.b_test = ttk.Button(foot, text="Test Connection", underline=0, width=18,
                                 command=self._test)
        for b in (self.b_connect, self.b_cancel, self.b_test):
            b.pack(side="left", padx=(8, 0))
        self.bind("<Alt-c>", lambda e: self._connect())
        self.bind("<Alt-e>", lambda e: self._cancel())
        self.bind("<Alt-t>", lambda e: self._test())
        self.status = ttk.Label(outer, text="", foreground=theme.c("muted"))
        self.status.grid(row=3, column=0, sticky="w")

    def _draw_banner(self, c):
        import icons
        self._banner_logo = icons.tk("app", 104)
        c.create_image(90, 175, image=self._banner_logo)
        import tkinter.font as tkfont
        size = 20  # largest size at which the name fits the 180px banner
        while size > 10 and tkfont.Font(family="Segoe UI", size=size,
                                         weight="bold").measure(APP_NAME) > 164:
            size -= 1
        c.create_text(90, 290, text=APP_NAME, fill="white", font=("Segoe UI", size, "bold"))
        c.create_text(90, 322, text="for MySQL", fill="#cfe7f1", font=("Segoe UI", 12))


    # ---------- profile handling ----------
    def _refresh_combo(self):
        names = sorted(self.profiles, key=str.lower)
        self.cb["values"] = names
        self.v_profile.set(self.current)

    def _load_profile(self, name):
        self._loading = True
        p = self.profiles[name]
        self.current = name
        self.v_host.set(p["host"])
        self.v_user.set(p["user"])
        self.v_pass.set(p["password"])
        self.v_savepw.set(p["save_password"])
        self.v_port.set(str(p["port"]))
        self.v_dbs.set(p["databases"])
        self.v_compress.set(p["compress"])
        self.v_idle_default.set(p["idle_timeout_default"])
        self.v_idle.set(str(p["idle_timeout"]))
        self.v_keepalive.set(str(p["keepalive"]))
        self._idle_toggle()
        self._refresh_combo()
        self._loading = False
        self._set_dirty(False)

    def _form_profile(self, validate=True):
        p = {
            "host": self.v_host.get().strip(), "user": self.v_user.get().strip(),
            "password": self.v_pass.get(), "save_password": self.v_savepw.get(),
            "port": self.v_port.get().strip(), "databases": self.v_dbs.get().strip(),
            "compress": self.v_compress.get(),
            "idle_timeout_default": self.v_idle_default.get(),
            "idle_timeout": self.v_idle.get().strip(), "keepalive": self.v_keepalive.get().strip(),
        }
        if not validate:
            return p
        errors = []
        if not p["host"]:
            errors.append("MySQL Host Address is required.")
        if not p["user"]:
            errors.append("Username is required.")
        for key, label, lo, hi in (("port", "Port", 1, 65535),
                                   ("idle_timeout", "Session Idle Timeout", 1, 31536000)):
            if key == "idle_timeout" and p["idle_timeout_default"]:
                p[key] = int(p[key]) if p[key].isdigit() else 28800
                continue
            if not p[key].isdigit() or not lo <= int(p[key]) <= hi:
                errors.append(f"{label} must be a number between {lo} and {hi}.")
            else:
                p[key] = int(p[key])
        if p["keepalive"]:
            if not p["keepalive"].isdigit() or int(p["keepalive"]) < 1:
                errors.append("Keep-Alive Interval must be a whole number of seconds "
                              "(or blank for none).")
            else:
                p["keepalive"] = int(p["keepalive"])
        if errors:
            messagebox.showerror("Invalid settings", "\n".join(errors), parent=self)
            return None
        return p

    def _mark_dirty(self):
        if not self._loading:
            self._set_dirty(True)

    def _set_dirty(self, dirty):
        self.dirty = dirty
        if self.b_save:
            self.b_save.state(["!disabled"] if dirty else ["disabled"])

    def _idle_toggle(self):
        self.e_idle.state(["disabled"] if self.v_idle_default.get() else ["!disabled"])
        self._mark_dirty()

    def _confirm_discard(self):
        """Ask to save unsaved edits. Returns False if the user cancelled."""
        if not self.dirty:
            return True
        ans = messagebox.askyesnocancel(
            "Unsaved changes", f"Save changes to '{self.current}'?", parent=self)
        if ans is None:
            return False
        if ans:
            return self._save()
        return True

    def _persist(self):
        try:
            save_store(self.profiles, self.current)
        except OSError as ex:
            messagebox.showerror("Save failed", str(ex), parent=self)
            return False
        return True

    def _ask_name(self, title, initial=""):
        name = simpledialog.askstring(title, "Connection name:", initialvalue=initial,
                                      parent=self)
        if name is None:
            return None
        name = name.strip()
        if not name:
            return None
        if name in self.profiles:
            messagebox.showerror(title, f"A connection named '{name}' already exists.",
                                 parent=self)
            return None
        return name

    def _on_select(self, _=None):
        name = self.v_profile.get()
        if name == self.current:
            return
        if not self._confirm_discard():
            self.v_profile.set(self.current)
            return
        self._load_profile(name)

    def _new(self):
        if not self._confirm_discard():
            return
        name = self._ask_name("New Connection", "New Connection")
        if name:
            self.profiles[name] = copy.deepcopy(DEFAULT_PROFILE)
            self._load_profile(name)
            self._persist()
            self.e_host.focus_set()

    def _clone(self):
        p = self._form_profile(validate=False)
        name = self._ask_name("Clone Connection", f"{self.current} - Copy")
        if name:
            base = copy.deepcopy(self.profiles[self.current])
            base.update({k: v for k, v in p.items()})
            self.profiles[name] = base
            # keep numeric fields sane even if form had bad input
            prof = self.profiles[name]
            for k, d in (("port", 3306), ("idle_timeout", 28800)):
                prof[k] = int(prof[k]) if str(prof[k]).isdigit() else d
            if not str(prof["keepalive"]).isdigit():
                prof["keepalive"] = ""
            self._load_profile(name)
            self._persist()

    def _save(self):
        p = self._form_profile()
        if p is None:
            return False
        self.profiles[self.current] = p
        if self._persist():
            self._set_dirty(False)
            return True
        return False

    def _rename(self):
        name = self._ask_name("Rename Connection", self.current)
        if name:
            self.profiles[name] = self.profiles.pop(self.current)
            self.current = name
            self._refresh_combo()
            self._persist()

    def _delete(self):
        if not messagebox.askyesno("Delete Connection",
                                   f"Delete the saved connection '{self.current}'?",
                                   parent=self):
            return
        del self.profiles[self.current]
        if not self.profiles:
            self.profiles = {"Local": copy.deepcopy(DEFAULT_PROFILE)}
        self.current = sorted(self.profiles, key=str.lower)[0]
        self._load_profile(self.current)
        self._persist()

    # ---------- connect / test ----------
    def _set_busy(self, busy, msg=""):
        self.busy = busy
        for b in (self.b_connect, self.b_test):
            b.state(["disabled"] if busy else ["!disabled"])
        self.status.config(text=msg)
        self.config(cursor="watch" if busy else "")

    def _run_bg(self, profile, on_done):
        """Connect in a worker thread; deliver the result on the Tk thread."""
        box = []

        def work():
            try:
                box.append((open_connection(profile), None))
            except Exception as ex:
                box.append((None, ex))
        threading.Thread(target=work, daemon=True).start()

        def poll():
            if box:
                on_done(*box[0])
            else:
                self.after(50, poll)
        self.after(50, poll)

    def _license_allows(self):
        """Check the license right before touching the database."""
        if not self.license_check:
            return True
        ok = self.license_check()
        if self.winfo_exists():
            self.grab_set()  # the Register window took the grab; take it back
            self.lift()
        return ok

    def _test(self):
        if self.busy:
            return
        if not self._license_allows():
            return
        p = self._form_profile()
        if p is None:
            return
        self._set_busy(True, "Testing...")

        def done(conn, err):
            self._set_busy(False)
            if err:
                messagebox.showerror("Test Connection", f"Connection failed:\n\n{err}",
                                     parent=self)
                return
            try:
                version = conn.get_server_info()
            finally:
                conn.close()
            messagebox.showinfo("Test Connection",
                                f"Connection successful!\n\nMySQL version: {version}",
                                parent=self)
        self._run_bg(p, done)

    def _connect(self):
        if self.busy:
            return
        if not self._license_allows():
            return
        p = self._form_profile()
        if p is None:
            return
        # Save edits to this profile automatically when connecting
        if self.dirty:
            self.profiles[self.current] = p
            self._set_dirty(False)
        self._persist()
        self._set_busy(True, "Connecting...")

        def done(conn, err):
            self._set_busy(False)
            if err:
                messagebox.showerror("Connect", f"Connection failed:\n\n{err}", parent=self)
                return
            self.result = (self.current, p, conn)
            self.destroy()
        self._run_bg(p, done)

    def _cancel(self):
        if self.busy:
            return
        if self.dirty and not self._confirm_discard():
            return
        self.destroy()
