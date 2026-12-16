"""Left-side object browser.

    user@host
      matrix                      (bold)
        Tables
          activity_log
            Columns
              id, bigint unsigned          (key icon = primary key)
              log_name, varchar(255), Nullable
            Indexes
              PRIMARY (id), Unique
        Views
          ...

Uses its own MySQL connection on one background worker thread, so browsing
never interferes with a query running in the editor. Children are loaded
lazily when a node is expanded (or a table is clicked).
"""
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import pymysql

import icons
import theme

LOADING = "__loading__"
CONNECTION_LOST = (2006, 2013, 2055)
PLACEHOLDER = "Filter (Ctrl+Shift+B)"


def q(name):
    return "`" + name.replace("`", "``") + "`"


def make_icons():
    names = ("server", "db", "folder_tables", "table", "view", "folder_columns", "column",
             "key", "folder_indexes", "index")
    return {n: icons.tk(n, 16) for n in names}


class SchemaBrowser(ttk.Frame):
    def __init__(self, master, on_open_table=None, on_insert_text=None, on_create_table=None,
                 on_rename_table=None, on_drop_table=None, on_truncate_table=None,
                 on_duplicate_table=None, on_alter_table=None, **kw):
        super().__init__(master, **kw)
        self.on_create_table = on_create_table  # (db) -> None
        self.on_rename_table = on_rename_table  # (db, table) -> None
        self.on_drop_table = on_drop_table      # (db, table, is_view) -> None
        self.on_truncate_table = on_truncate_table  # (db, table) -> None
        self.on_duplicate_table = on_duplicate_table  # (db, table) -> None
        self.on_alter_table = on_alter_table  # (db, table) -> None
        self.on_open_table = on_open_table      # (db, table) -> None
        self.on_insert_text = on_insert_text    # (text) -> None
        self.icons = make_icons()
        self.profile = None
        self.cache = {}           # db -> [(table, type)]
        self.loaded = set()       # iids whose children are loaded
        self.filter_db = None     # database the filter box applies to
        self._jobs = None
        self._results = queue.Queue()
        self._gen = 0             # bumps on reconnect, drops stale results

        # ----- filter -----
        self.placeholder = PLACEHOLDER  # grey hint in the box, names the database
        self.v_filter = tk.StringVar()
        efr = ttk.Frame(self)
        efr.pack(fill="x", padx=2, pady=(3, 3))
        self.filter_entry = ttk.Entry(efr, textvariable=self.v_filter, font=("Segoe UI", 9))
        self.filter_entry.pack(fill="x")
        self._placeholder(self.filter_entry)
        self.clear_btn = tk.Label(efr, image=icons.tk("clear", 14), bg=theme.c("entry_bg"),
                                  cursor="hand2")
        self.clear_btn.place(relx=1.0, x=-4, rely=0.5, anchor="e")
        self.clear_btn.bind("<Button-1>", lambda e: self._clear_filter())
        self.v_filter.trace_add("write", lambda *a: self._apply_filter())
        self.filter_entry.bind("<Escape>", lambda e: (self.v_filter.set(""),
                                                      self.tree.focus_set()))

        # ----- tree -----
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        style = ttk.Style(self)
        style.configure("Browser.Treeview", font=("Segoe UI", 9), rowheight=20,
                        background=theme.c("tree_bg"), fieldbackground=theme.c("tree_bg"),
                        foreground=theme.c("tree_fg"), borderwidth=0)
        style.map("Browser.Treeview", background=[("selected", theme.c("tree_sel"))],
                  foreground=[("selected", theme.c("tree_sel_fg"))])
        self.tree = ttk.Treeview(frame, show="tree", selectmode="browse",
                                 style="Browser.Treeview")
        # minwidth > visible width => horizontal scrollbar for long column labels
        self.tree.column("#0", width=270, minwidth=270, stretch=True)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=theme.autohide(hsb))
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.bold = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.tree.tag_configure("bold", font=self.bold)
        self.tree.tag_configure("muted", foreground=theme.c("muted"))
        self.tree.tag_configure("error", foreground=theme.c("tree_err"))

        self.tree.bind("<<TreeviewOpen>>", self._on_open)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<Return>", self._on_enter)
        self.tree.bind("<F2>", self._on_f2)
        self.tree.bind("<Delete>", self._on_delete_key)
        self.tree.bind("<space>", lambda e: (self.toggle(self.tree.focus()), "break")[1])
        self.tree.bind("<plus>", lambda e: (self.expand(self.tree.focus()), "break")[1])
        self.tree.bind("<KP_Add>", lambda e: (self.expand(self.tree.focus()), "break")[1])
        self.tree.bind("<minus>", lambda e: (self.collapse(self.tree.focus()), "break")[1])
        self.tree.bind("<KP_Subtract>", lambda e: (self.collapse(self.tree.focus()), "break")[1])
        self.bind_all("<Control-Shift-B>", lambda e: self.focus_filter())
        self.bind_all("<Control-B>", lambda e: self.focus_filter())

        self.menu = tk.Menu(self, tearoff=False)
        self._poll()
        self.clear()

    # ---------------- public ----------------
    def connect(self, name, profile, connect_fn):
        """Show the server for a new connection and load its databases."""
        self.disconnect()
        self.profile = profile
        self._gen += 1
        self._jobs = queue.Queue()
        threading.Thread(target=self._worker, args=(self._jobs, connect_fn, self._gen),
                         daemon=True).start()
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", iid="server", image=self.icons["server"], open=True,
                         text=f" {profile['user']}@{profile['host']}")
        self._load_databases()

    def disconnect(self):
        if self._jobs:
            try:  # drop waiting jobs: they must not open a connection after this
                while True:
                    self._jobs.get_nowait()
            except queue.Empty:
                pass
            self._jobs.put(None)  # stops worker and closes its connection
            self._jobs = None
        self._gen += 1
        self.cache.clear()
        self.loaded.clear()
        self._set_filter_db(None)

    def clear(self):
        self.disconnect()
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", text=" Not connected", tags=("muted",))

    def refresh(self):
        if not self._jobs or not self.tree.exists("server"):
            return
        self.cache.clear()
        self.loaded.clear()
        self._load_databases()

    def _clear_filter(self):
        self.v_filter.set("")
        self.filter_entry.insert(0, self.placeholder)   # tree gets focus: show the hint again
        self.filter_entry.configure(foreground="#999")
        self.tree.focus_set()

    def focus_filter(self):
        self.filter_entry.focus_set()
        self.filter_entry.select_range(0, "end")
        return "break"

    # ---------------- background work ----------------
    def _worker(self, jobs, connect_fn, gen):
        conn = None
        while True:
            job = jobs.get()
            if job is None:
                break
            fn, cb = job
            try:
                if conn is None:
                    conn = connect_fn()
                try:
                    res = fn(conn)
                except pymysql.err.OperationalError as ex:
                    if not (ex.args and ex.args[0] in CONNECTION_LOST):
                        raise
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = connect_fn()       # reconnect once (reads only)
                    res = fn(conn)
                self._results.put((gen, cb, res, None))
            except Exception as ex:
                self._results.put((gen, cb, None, ex))
        if conn:
            try:
                conn.close()
            except Exception:
                pass

    def _submit(self, fn, cb):
        if self._jobs:
            self._jobs.put((fn, cb))

    def _poll(self):
        try:
            while True:
                gen, cb, res, err = self._results.get_nowait()
                if gen == self._gen:
                    cb(res, err)
        except queue.Empty:
            pass
        self.after(50, self._poll)

    @staticmethod
    def _fetch(*queries):
        """Run one or more (sql, args) queries; returns list of result rows."""
        def run(conn):
            out = []
            with conn.cursor() as cur:
                for sql, args in queries:
                    cur.execute(sql, args)
                    out.append(cur.fetchall())
            return out
        return run

    # ---------------- tree helpers ----------------
    def _clear_children(self, parent):
        for child in self.tree.get_children(parent):
            self._forget(child)
            self.tree.delete(child)

    def _forget(self, iid):
        self.loaded.discard(iid)
        for child in self.tree.get_children(iid):
            self._forget(child)

    def _placeholder_child(self, parent, text=" Loading..."):
        self.tree.insert(parent, "end", iid=f"{parent}|{LOADING}", text=text, tags=("muted",))

    def _set_loading(self, parent):
        self._clear_children(parent)
        self._placeholder_child(parent)

    def _show_error(self, parent, err):
        self._clear_children(parent)
        self.tree.insert(parent, "end", text=f" Error: {err}", tags=("error",))

    # ---------------- loading ----------------
    def _load_databases(self):
        self._set_loading("server")
        wanted = [d.strip() for d in self.profile.get("databases", "").split(";") if d.strip()]

        def done(res, err):
            if not self.tree.exists("server"):
                return
            if err:
                self._show_error("server", err)
                return
            names = [r[0] for r in res[0]]
            if wanted:  # only the databases listed in the connection
                lower = {n.lower(): n for n in names}
                names = [lower.get(w.lower(), w) for w in wanted]
            self._clear_children("server")
            for db in names:
                iid = f"db|{db}"
                self.tree.insert("server", "end", iid=iid, text=f" {db}",
                                 image=self.icons["db"], tags=("bold",))
                self._placeholder_child(iid)
            self.loaded.add("server")
            if names:  # expand the first (default) database automatically
                first = f"db|{names[0]}"
                self.tree.item(first, open=True)
                self._set_filter_db(names[0])
                self._ensure_loaded(first)
        self._submit(self._fetch(("SHOW DATABASES", None)), done)

    def _ensure_loaded(self, iid):
        if iid in self.loaded or not self.tree.exists(iid):
            return
        kind = iid.split("|", 1)[0]
        if kind == "db":
            self._load_tables(iid.split("|", 1)[1])
        elif kind == "tbl":
            _, db, table = iid.split("|", 2)
            self._load_table_details(db, table)

    def _load_tables(self, db):
        iid = f"db|{db}"
        self.loaded.add(iid)
        self._set_loading(iid)

        def done(res, err):
            if not self.tree.exists(iid):
                return
            if err:
                self.loaded.discard(iid)
                self._show_error(iid, err)
                return
            self.cache[db] = [(r[0], r[1]) for r in res[0]]
            self._clear_children(iid)
            self.tree.insert(iid, "end", iid=f"tables|{db}", text=" Tables",
                             image=self.icons["folder_tables"], open=True)
            if any("VIEW" in (t or "") for _, t in self.cache[db]):
                self.tree.insert(iid, "end", iid=f"views|{db}", text=" Views",
                                 image=self.icons["view"])
            self._fill_tables(db)
        self._submit(self._fetch((
            "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME", (db,))), done)

    def _fill_tables(self, db):
        flt = self._filter_text() if db == self.filter_db else ""
        folders = {"tables": f"tables|{db}", "views": f"views|{db}"}
        for f in folders.values():
            if self.tree.exists(f):
                self._clear_children(f)
        counts = {"tables": 0, "views": 0}
        for name, ttype in self.cache.get(db, []):
            if flt and flt not in name.lower():
                continue
            kind = "views" if "VIEW" in (ttype or "") else "tables"
            parent = folders[kind]
            if not self.tree.exists(parent):
                continue
            tid = f"tbl|{db}|{name}"
            self.tree.insert(parent, "end", iid=tid, text=f" {name}",
                             image=self.icons["view" if kind == "views" else "table"])
            self._placeholder_child(tid)
            counts[kind] += 1
        for kind, parent in folders.items():
            if self.tree.exists(parent) and not counts[kind]:
                self.tree.insert(parent, "end", tags=("muted",),
                                 text=" (no match)" if flt else f" (no {kind})")

    def _load_table_details(self, db, table):
        """Columns + indexes of one table, in two folders."""
        tid = f"tbl|{db}|{table}"
        self.loaded.add(tid)
        self._set_loading(tid)

        def done(res, err):
            if not self.tree.exists(tid):
                return
            if err:
                self.loaded.discard(tid)
                self._show_error(tid, err)
                return
            cols, idx_rows = res
            self._clear_children(tid)
            cid = f"cols|{db}|{table}"
            self.tree.insert(tid, "end", iid=cid, text=" Columns",
                             image=self.icons["folder_columns"], open=True)
            for name, ctype, key, nullable in cols:
                label = f" {name}, {ctype}" + (", Nullable" if nullable == "YES" else "")
                self.tree.insert(cid, "end", iid=f"col|{db}|{table}|{name}", text=label,
                                 image=self.icons["key" if key == "PRI" else "column"])
            if not cols:
                self.tree.insert(cid, "end", text=" (no columns)", tags=("muted",))

            xid = f"idx|{db}|{table}"
            self.tree.insert(tid, "end", iid=xid, text=" Indexes",
                             image=self.icons["folder_indexes"])
            indexes = {}
            for key_name, non_unique, column in idx_rows:
                info = indexes.setdefault(key_name, {"cols": [], "unique": not int(non_unique)})
                info["cols"].append(column)
            for key_name, info in indexes.items():
                label = f" {key_name} ({', '.join(info['cols'])})" + \
                        (", Unique" if info["unique"] else "")
                self.tree.insert(xid, "end", iid=f"index|{db}|{table}|{key_name}", text=label,
                                 image=self.icons["key" if key_name == "PRIMARY" else "index"])
            if not indexes:
                self.tree.insert(xid, "end", text=" (no indexes)", tags=("muted",))

        self._submit(self._fetch(
            ("SELECT COLUMN_NAME, COLUMN_TYPE, COLUMN_KEY, IS_NULLABLE "
             "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
             "ORDER BY ORDINAL_POSITION", (db, table)),
            ("SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME FROM information_schema.STATISTICS "
             "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
             "ORDER BY INDEX_NAME = 'PRIMARY' DESC, INDEX_NAME, SEQ_IN_INDEX", (db, table)),
        ), done)

    # ---------------- filter ----------------
    def _filter_text(self):
        t = self.v_filter.get().strip()
        return "" if t == self.placeholder else t.lower()

    def _set_filter_db(self, db):
        if db == self.filter_db:
            return
        old = self.filter_db
        self.filter_db = db
        showing_hint = self.filter_entry.get() == self.placeholder
        self.placeholder = f"Filter tables in {db} (Ctrl+Shift+B)" if db else PLACEHOLDER
        if showing_hint:  # update the grey hint text
            self.filter_entry.delete(0, "end")
            self.filter_entry.insert(0, self.placeholder)
        # filter moved to another database: show the old one unfiltered again
        if old in self.cache and self._filter_text():
            self._fill_tables(old)
        if db in self.cache and self._filter_text():
            self._fill_tables(db)

    def _apply_filter(self):
        if self.filter_db in self.cache:
            self._fill_tables(self.filter_db)

    # ---------------- events ----------------
    def _db_of(self, iid):
        parts = iid.split("|")
        return parts[1] if len(parts) > 1 and parts[0] in (
            "db", "tables", "views", "tbl", "cols", "idx", "col", "index") else None

    def _on_open(self, _):
        self._ensure_loaded(self.tree.focus())

    def _on_select(self, _):
        db = self._db_of(self.tree.focus())
        if db:
            self._set_filter_db(db)

    # ----- expand / collapse (same behaviour on every level) -----
    def is_expandable(self, iid):
        return bool(iid) and self.tree.exists(iid) and bool(self.tree.get_children(iid))

    def expand(self, iid):
        if self.is_expandable(iid):
            self.tree.item(iid, open=True)
            self._ensure_loaded(iid)  # lazy-load children on first expand

    def collapse(self, iid):
        if self.is_expandable(iid):
            self.tree.item(iid, open=False)

    def toggle(self, iid):
        if not self.is_expandable(iid):
            return
        if self.tree.item(iid, "open"):
            self.collapse(iid)
        else:
            self.expand(iid)

    def collapse_all(self, iid=""):
        for child in self.tree.get_children(iid):
            self.collapse_all(child)
            if child != "server":
                self.tree.item(child, open=False)

    def expand_children(self, iid):
        """Expand a node and its already-loaded folders (one level of loading)."""
        self.expand(iid)
        for child in self.tree.get_children(iid):
            if not child.startswith(("tbl|", "db|")):  # folders: Tables/Views/Columns/Indexes
                self.expand(child)

    def _on_click(self, event):
        """Click on a row's name/icon toggles it. Clicks on the +/- box are left
        to the Treeview itself (it toggles and fires <<TreeviewOpen/Close>>)."""
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        if "indicator" in self.tree.identify_element(event.x, event.y):
            return None
        self.tree.focus(iid)
        self.tree.selection_set(iid)
        self.toggle(iid)
        return "break"

    def _on_double(self, event):
        """The first click already toggled the row; the double-click only
        runs actions (it must not toggle a second time)."""
        iid = self.tree.identify_row(event.y)
        if "indicator" in self.tree.identify_element(event.x, event.y):
            self.toggle(iid)  # quick double-click on +/- : toggle again like normal
            return "break"
        if iid.startswith("tbl|") and self.on_open_table:
            _, db, table = iid.split("|", 2)
            self.expand(iid)
            self.on_open_table(db, table)
        elif iid.startswith("col|") and self.on_insert_text:
            self.on_insert_text(q(iid.split("|", 3)[3]))
        return "break"

    def _on_enter(self, _):
        iid = self.tree.focus()
        if iid.startswith("tbl|") and self.on_open_table:
            _, db, table = iid.split("|", 2)
            self.on_open_table(db, table)
        else:
            self.toggle(iid)
        return "break"

    def _on_right_click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or iid.endswith(LOADING) or not (iid == "server" or "|" in iid):
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        parts = iid.split("|")
        kind = parts[0]
        m = self.menu
        m.delete(0, "end")
        if kind in ("tables", "db") and self.on_create_table:
            m.add_command(label="Create Table...", image=self.icons["table"], compound="left",
                          command=lambda: self.on_create_table(parts[1]))
            m.add_separator()
        if self.is_expandable(iid):
            if self.tree.item(iid, "open"):
                m.add_command(label="Collapse", command=lambda: self.collapse(iid))
            else:
                m.add_command(label="Expand", command=lambda: self.expand(iid))
            m.add_command(label="Expand with sub-folders",
                          command=lambda: self.expand_children(iid))
            m.add_command(label="Collapse all", command=self.collapse_all)
        if kind not in ("db", "tbl", "col", "index"):
            m.tk_popup(event.x_root, event.y_root)
            return
        if m.index("end") is not None:
            m.add_separator()
        if kind == "tbl" and self.on_open_table:
            m.add_command(label="Open table (SELECT *)",
                          command=lambda: self.on_open_table(parts[1], parts[2]))
        if kind in ("tbl", "col", "db") and self.on_insert_text:
            m.add_command(label="Insert name into editor",
                          command=lambda: self.on_insert_text(q(parts[-1])))
        m.add_command(label="Copy name", command=lambda: (self.clipboard_clear(),
                                                          self.clipboard_append(parts[-1])))
        if kind == "tbl" and (self.on_rename_table or self.on_alter_table):
            m.add_separator()
        if kind == "tbl" and self.on_alter_table:
            view = self.is_view(parts[1], parts[2])
            m.add_command(label="Alter Table..." + (" (not for views)" if view else ""),
                          state="disabled" if view else "normal",
                          image=self.icons["table"], compound="left",
                          command=lambda: self.on_alter_table(parts[1], parts[2]))
        if kind == "tbl" and self.on_rename_table:
            m.add_command(label="Rename Table...", accelerator="F2",
                          command=lambda: self.on_rename_table(parts[1], parts[2]))
        if kind == "tbl" and self.on_duplicate_table:
            view = self.is_view(parts[1], parts[2])
            m.add_command(label="Duplicate Table Structure/Data..." +
                          (" (not for views)" if view else ""),
                          state="disabled" if view else "normal",
                          image=self.icons.setdefault("clone", icons.tk("clone", 16)),
                          compound="left",
                          command=lambda: self.on_duplicate_table(parts[1], parts[2]))
        if kind == "tbl" and self.on_truncate_table:
            view = self.is_view(parts[1], parts[2])
            m.add_command(label="Truncate Table" + (" (not for views)" if view else ""),
                          state="disabled" if view else "normal",
                          command=lambda: self.on_truncate_table(parts[1], parts[2]))
        if kind == "tbl" and self.on_drop_table:
            m.add_command(label="Delete Table From Database", accelerator="Del",
                          image=self.icons.setdefault("delete", icons.tk("delete", 16)),
                          compound="left",
                          command=lambda: self.on_drop_table(parts[1], parts[2],
                                                             self.is_view(parts[1], parts[2])))
        if kind in ("db", "tbl"):
            m.add_separator()
            m.add_command(label="Refresh", command=lambda: self._reload(iid))
        m.tk_popup(event.x_root, event.y_root)

    def _on_f2(self, _=None):
        iid = self.tree.focus()
        if iid.startswith("tbl|") and self.on_rename_table:
            _, db, table = iid.split("|", 2)
            self.on_rename_table(db, table)
        return "break"

    def is_view(self, db, table):
        return any(n == table and "VIEW" in (t or "") for n, t in self.cache.get(db, []))

    def _on_delete_key(self, _=None):
        iid = self.tree.focus()
        if iid.startswith("tbl|") and self.on_drop_table:
            _, db, table = iid.split("|", 2)
            self.on_drop_table(db, table, self.is_view(db, table))
        return "break"

    def select_table(self, db, table):
        """Select a table once the list has been (re)loaded."""
        iid = f"tbl|{db}|{table}"

        def attempt(tries=20):
            if self.tree.exists(iid):
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
            elif tries:
                self.after(150, lambda: attempt(tries - 1))
        attempt()

    def reload_db(self, db):
        """Reload the table list of a database (e.g. after CREATE TABLE)."""
        if self.tree.exists(f"db|{db}"):
            self._reload(f"db|{db}")

    def _reload(self, iid):
        self.loaded.discard(iid)
        if iid.startswith("db|"):
            self.cache.pop(iid.split("|", 1)[1], None)
        self.tree.item(iid, open=True)
        self._ensure_loaded(iid)

    # ---------------- placeholder ----------------
    def _placeholder(self, ent):
        def show(_=None):
            if not ent.get():
                ent.insert(0, self.placeholder)
                ent.configure(foreground="#999")

        def hide(_=None):
            if ent.get() == self.placeholder and str(ent.cget("foreground")) == "#999":
                ent.delete(0, "end")
                ent.configure(foreground="")
        ent.bind("<FocusIn>", hide, add="+")
        ent.bind("<FocusOut>", show, add="+")
        show()
