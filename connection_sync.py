"""Tools > Export/Import Connection Details.

Export writes the chosen saved connections (host, user, password, port, databases and
options) to a .sync file. Import reads one and adds its connections to this PC.

.sync file = base64 text of:
    b"SQLCSYNC" | version (1 byte) | mode (1 byte) | salt (16) | nonce (12) | AES-256-GCM data
mode 0: key from MySQLCraft's built-in secret (any MySQLCraft can open the file)
mode 1: key from a password (made only by v34; still readable, no longer written)
GCM also detects a damaged or edited file.
"""
import base64
import datetime as dt
import json
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import connection_dialog as cd
import theme

MAGIC = b"SQLCSYNC"
VERSION = 1
_APP_SECRET = b"SQLCraft/connection-sync/2026/7f3c9a1e5b"
ROUNDS = 200_000
FILETYPES = [("MySQLCraft connections", "*.sync"), ("All files", "*.*")]
COLUMNS = [("name", "Connection Name", 190), ("host", "Host", 140),
           ("user", "Username", 110), ("port", "Port", 60), ("type", "Connection type", 110)]


class SyncError(Exception):
    pass


# ---------------- file format ----------------
def _key(secret, salt):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=ROUNDS).derive(secret)


def encode(profiles, password=""):
    """profiles: {name: profile} -> .sync file text."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    payload = json.dumps({
        "app": "MySQLCraft", "format": VERSION,
        "exported": dt.datetime.now().isoformat(timespec="seconds"),
        "connections": profiles}, ensure_ascii=False).encode("utf-8")
    mode = 1 if password else 0
    salt, nonce = os.urandom(16), os.urandom(12)
    head = MAGIC + bytes([VERSION, mode])
    key = _key(password.encode("utf-8") if password else _APP_SECRET, salt)
    data = AESGCM(key).encrypt(nonce, payload, head)  # header is authenticated too
    text = base64.b64encode(head + salt + nonce + data).decode("ascii")
    return "\n".join(text[i:i + 76] for i in range(0, len(text), 76)) + "\n"


def needs_password(text):
    raw = _raw(text)
    return raw[len(MAGIC) + 1] == 1


def _raw(text):
    try:
        raw = base64.b64decode("".join(text.split()), validate=True)
    except (ValueError, TypeError):
        raw = b""
    if len(raw) < len(MAGIC) + 2 + 28 + 16 or not raw.startswith(MAGIC):
        raise SyncError("This is not a MySQLCraft connections (.sync) file.")
    if raw[len(MAGIC)] != VERSION:
        raise SyncError("This .sync file was made by a newer version of MySQLCraft.")
    return raw


def decode(text, password=""):
    """.sync file text -> {name: profile}. Raises SyncError."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = _raw(text)
    n = len(MAGIC) + 2
    head, salt, nonce, data = raw[:n], raw[n:n + 16], raw[n + 16:n + 28], raw[n + 28:]
    mode = head[-1]
    if mode == 1 and not password:
        raise SyncError("This file is protected with a password.")
    key = _key(password.encode("utf-8") if mode == 1 else _APP_SECRET, salt)
    try:
        payload = AESGCM(key).decrypt(nonce, data, head)
    except InvalidTag:
        raise SyncError("Wrong password." if mode == 1 else
                        "The file is damaged or was changed after export.") from None
    conns = json.loads(payload.decode("utf-8")).get("connections", {})
    if not isinstance(conns, dict):
        raise SyncError("The file has no connections.")
    out = {}
    for name, p in conns.items():
        if isinstance(p, dict) and str(name).strip():
            prof = {**cd.DEFAULT_PROFILE, **{k: v for k, v in p.items()
                                             if k in cd.DEFAULT_PROFILE}}
            out[str(name).strip()] = prof
    return out


def unique_name(name, taken):
    if name not in taken:
        return name
    i = 2
    while f"{name} ({i})" in taken:
        i += 1
    return f"{name} ({i})"


def merge(existing, incoming, chosen, replace):
    """Add chosen incoming profiles. replace=True overwrites same-named ones,
    otherwise they are added as 'Name (2)'. Returns (profiles, added, replaced)."""
    result = dict(existing)
    added, replaced = [], []
    for name in chosen:
        if name in result and replace:
            replaced.append(name)
            result[name] = dict(incoming[name])
        else:
            new = unique_name(name, result)
            added.append(new)
            result[new] = dict(incoming[name])
    return result, added, replaced


# ---------------- shared window ----------------
class _ConnectionsWindow(tk.Toplevel):
    """List of connections with tick boxes, file name row and two buttons."""

    def __init__(self, master, title, profiles, ok_text):
        super().__init__(master)
        self.withdraw()
        self.title(title)
        self.transient(master)
        self.configure(bg=theme.c("win"))
        self.minsize(640, 380)
        self.profiles = profiles

        frm = ttk.Frame(self, padding=(10, 8, 10, 8))
        frm.pack(fill="both", expand=True)
        self.frm = frm
        self.v_all = tk.BooleanVar(value=True)
        ttk.Checkbutton(frm, text="Select/Deselect All", variable=self.v_all,
                        command=self._toggle_all).pack(anchor="w")

        # same table as the query result panel; the row checkboxes choose the connections
        from data_grid import DataGrid
        self.names = sorted(profiles, key=str.lower)
        self.grid = DataGrid(frm, toolbar=False, on_menu=lambda e: None,
                             on_state=self._grid_changed)
        self.grid.pack(fill="both", expand=True, pady=(6, 8))
        self.grid.set_result([label for _, label, _ in COLUMNS],
                             [(n, profiles[n].get("host", ""), profiles[n].get("user", ""),
                               str(profiles[n].get("port", "")), "Direct") for n in self.names])
        self.grid.checked = set(range(len(self.names)))
        self.grid.canvas.bind("<Return>", lambda e: (self._ok(), "break")[1])
        self.grid.redraw()

        self.extra = ttk.Frame(frm)       # optional rows (password, duplicates)
        self.extra.pack(fill="x")
        row = ttk.Frame(frm)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="File name").pack(side="left")
        self.v_file = tk.StringVar()
        self.e_file = ttk.Entry(row, textvariable=self.v_file)
        self.e_file.pack(side="left", fill="x", expand=True, padx=(12, 8))
        self.browse_btn = ttk.Button(row, text="...", width=4, command=self._browse)
        self.browse_btn.pack(side="left")

        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(14, 0))
        ttk.Button(btns, text="Cancel", width=12, command=self.destroy).pack(side="right")
        self.ok_btn = ttk.Button(btns, text=ok_text, width=12, command=self._ok)
        self.ok_btn.pack(side="right", padx=(0, 8))
        self.v_file.trace_add("write", lambda *a: self._update())
        self._grid_changed()
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self._ok())

    def _show(self):
        self._update()
        self.update_idletasks()
        m = self.master
        w, h = max(self.winfo_reqwidth(), 700), max(self.winfo_reqheight(), 420)
        x = m.winfo_rootx() + (m.winfo_width() - w) // 2
        y = m.winfo_rooty() + (m.winfo_height() - h) // 3
        self.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")
        self.deiconify()
        self.grab_set()
        self.e_file.focus_set()

    # ----- ticks -----
    def _grid_changed(self):
        if not hasattr(self, "ok_btn"):
            return
        self.v_all.set(len(self.grid.checked) == len(self.names))
        self._update()

    def _flip(self, name, value=None):
        i = self.names.index(name)
        on = (i not in self.grid.checked) if value is None else value
        (self.grid.checked.add if on else self.grid.checked.discard)(i)
        self.grid.redraw()

    def _toggle_all(self):
        self.grid.checked = set(range(len(self.names))) if self.v_all.get() else set()
        self.grid.redraw()

    def chosen(self):
        return [self.names[i] for i in self.grid.view if i in self.grid.checked]

    def _update(self):
        ok = bool(self.chosen()) and bool(self.v_file.get().strip())
        self.ok_btn.state(["!disabled"] if ok else ["disabled"])


# ---------------- export ----------------
class ExportDialog(_ConnectionsWindow):
    def __init__(self, master):
        profiles, _ = cd.load_store()
        super().__init__(master, "Export Connection Details", profiles, "Export")
        if not profiles:
            messagebox.showinfo("Export Connection Details",
                                "There are no saved connections to export.", parent=master)
            self.destroy()
            return
        self._show()

    def _browse(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="Export connections to", defaultextension=".sync",
            filetypes=FILETYPES, initialfile="MySQLCraft_connections.sync")
        if path:
            self.v_file.set(os.path.normpath(path))

    def _ok(self):
        if self.ok_btn.instate(["disabled"]):
            return
        path = self.v_file.get().strip()
        if not os.path.splitext(path)[1]:
            path += ".sync"
        if os.path.exists(path) and not messagebox.askyesno(
                "Export", f"{path}\n\nalready exists. Replace it?", parent=self):
            return
        names = self.chosen()
        try:
            text = encode({n: self.profiles[n] for n in names})
            with open(path, "w", encoding="ascii", newline="\n") as f:
                f.write(text)
        except OSError as ex:
            messagebox.showerror("Export", f"Could not write the file:\n\n{ex}", parent=self)
            return
        no_pw = [n for n in names if not self.profiles[n].get("password")]
        note = ("\n\nNo password is saved for: " + ", ".join(no_pw)) if no_pw else ""
        messagebox.showinfo("Export", f"{len(names)} connection(s) exported to\n{path}{note}",
                            parent=self)
        self.destroy()


# ---------------- import ----------------
def import_connections(master, path=None, on_done=None):
    """Ask for a .sync file, then show what it holds and import the ticked ones."""
    path = path or filedialog.askopenfilename(parent=master, title="Import connections",
                                              filetypes=FILETYPES)
    if not path:
        return None
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            text = f.read()
        password = ""
        if needs_password(text):
            password = _ask_password(master)
            if password is None:
                return None
        incoming = decode(text, password)
    except (OSError, SyncError, ValueError) as ex:
        messagebox.showerror("Import Connection Details", str(ex), parent=master)
        return None
    if not incoming:
        messagebox.showinfo("Import Connection Details", "The file has no connections.",
                            parent=master)
        return None
    return ImportDialog(master, path, incoming, on_done)


def _ask_password(master):
    win = tk.Toplevel(master)
    win.withdraw()
    win.title("Password")
    win.transient(master)
    win.resizable(False, False)
    frm = ttk.Frame(win, padding=10)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="This file is protected. Enter its password:").pack(anchor="w")
    v = tk.StringVar()
    e = ttk.Entry(frm, textvariable=v, show="•", width=36)
    e.pack(fill="x", pady=(6, 12))
    result = [None]

    def ok(_=None):
        result[0] = v.get()
        win.destroy()
    row = ttk.Frame(frm)
    row.pack(fill="x")
    ttk.Button(row, text="Cancel", width=10, command=win.destroy).pack(side="right")
    ttk.Button(row, text="OK", width=10, command=ok).pack(side="right", padx=(0, 8))
    win.bind("<Return>", ok)
    win.bind("<Escape>", lambda _: win.destroy())
    win.update_idletasks()
    win.geometry(f"+{master.winfo_rootx() + 120}+{master.winfo_rooty() + 120}")
    win.deiconify()
    win.grab_set()
    e.focus_set()
    master.wait_window(win)
    return result[0]


class ImportDialog(_ConnectionsWindow):
    def __init__(self, master, path, incoming, on_done=None):
        super().__init__(master, "Import Connection Details", incoming, "Import")
        self.on_done = on_done
        self.existing, self.last = cd.load_store()
        self.v_file.set(os.path.normpath(path))
        self.e_file.state(["readonly"])
        self.browse_btn.state(["disabled"])
        clash = [n for n in incoming if n in self.existing]
        self.v_replace = tk.BooleanVar(value=True)
        if clash:
            row = ttk.Frame(self.extra)
            row.pack(fill="x", pady=(0, 6))
            ttk.Label(row, text=f"{len(clash)} name(s) already exist here:").pack(side="left")
            ttk.Radiobutton(row, text="Replace them", value=True,
                            variable=self.v_replace).pack(side="left", padx=(12, 0))
            ttk.Radiobutton(row, text="Keep both (add as 'Name (2)')", value=False,
                            variable=self.v_replace).pack(side="left", padx=(12, 0))
        self._show()
        self.ok_btn.focus_set()

    def _browse(self):
        pass

    def _ok(self):
        if self.ok_btn.instate(["disabled"]):
            return
        merged, added, replaced = merge(self.existing, self.profiles, self.chosen(),
                                        self.v_replace.get())
        try:
            cd.save_store(merged, self.last)  # passwords re-encrypted for this Windows user
        except OSError as ex:
            messagebox.showerror("Import", f"Could not save the connections:\n\n{ex}",
                                 parent=self)
            return
        msg = f"{len(added) + len(replaced)} connection(s) imported."
        if replaced:
            msg += f"\nReplaced: {', '.join(replaced)}"
        renamed = [n for n in added if n not in self.profiles]
        if renamed:
            msg += f"\nAdded as: {', '.join(renamed)}"
        msg += "\n\nThey are listed in File > New Connection."
        if self.on_done:
            self.on_done(added + replaced)
        messagebox.showinfo("Import", msg, parent=self)
        self.destroy()
