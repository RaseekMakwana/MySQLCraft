"""One connection tab: its own database browser and MySQL connection, plus any
number of query tabs (Query 1 | Query 2 | +), each with its own SQL editor and
result tabs (1 Result | 2 Messages). The main window (sql_query_tool.QueryTool)
owns the menus, toolbar, connection tabs, license checks and status bar.
"""
import os
import re
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import pymysql

from connection_dialog import default_database, open_connection
from data_grid import DataGrid
from schema_browser import SchemaBrowser
from sql_editor import SQLEditor
import theme
from ui_tabs import CODE_FONT, UI_FONT, UI_FONT_B, BlueTabStrip

CONNECTION_LOST = (2006, 2013, 2055)  # server gone away / lost connection
READ_ONLY_PREFIXES = ("select", "show", "describe", "desc", "explain", "with")
NUMERIC_TYPES = {0, 1, 2, 3, 4, 5, 8, 9, 13, 16, 246}  # MySQL field type codes


# ---------------- SQL helpers ----------------
def is_read_only(sql):
    return sql.lstrip("( \t\r\n").lower().startswith(READ_ONLY_PREFIXES)


def is_pageable(sql):
    """A SELECT without its own LIMIT (and not FOR UPDATE / INTO) can be paged."""
    low = sql.strip().rstrip(";").lower()
    if not low.lstrip("( \t\r\n").startswith(("select", "with")):
        return False
    return not re.search(r"\b(limit|for\s+update|lock\s+in\s+share\s+mode|into)\b", low)


def add_limit(sql, offset, count, enabled=True):
    """Page a SELECT that has no LIMIT: LIMIT offset, count+1 (+1 tells us whether
    there is a next page). Returns (sql, paged)."""
    s = sql.strip().rstrip(";").rstrip()
    if not enabled or not is_pageable(s):
        return s, False
    return f"{s}\nLIMIT {offset}, {count + 1}", True


def qid(name):
    """Quote an identifier for SQL that goes through pymysql's %s formatting."""
    return "`" + name.replace("`", "``").replace("%", "%%") + "`"


def qid_raw(name):
    """Quote an identifier for SQL executed without parameters."""
    return "`" + name.replace("`", "``") + "`"


def _s(v):
    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else (v or "")


_NAME = r"(`(?:[^`]|``)+`|[\w$]+)"


def detect_table(sql):
    """(database, table) of the first table after FROM, or (None, None)."""
    m = re.search(r"\bfrom\s+" + _NAME + r"(?:\s*\.\s*" + _NAME + r")?", sql, re.I)
    if not m:
        return None, None
    unq = lambda n: n[1:-1].replace("``", "`") if n and n.startswith("`") else n
    if m.group(2):
        return unq(m.group(1)), unq(m.group(2))
    return None, unq(m.group(1))


class QueryTab:
    """One query tab inside a connection: editor, result grid, messages, paging."""
    _seq = 0

    def __init__(self, session, parent, number):
        QueryTab._seq += 1
        self.key = f"q{QueryTab._seq}"
        self.session = session
        self.title = f"Query {number}"
        self.path = None              # .sql file shown in this tab (File > Open / Save)
        self.saved_text = ""          # text as last opened/saved, for the unsaved mark
        self.newline, self.bom = "\r\n", False  # kept as in the opened file
        self.dirty = False
        self.last_sql = None          # statement shown in the grid (without our LIMIT)
        self.paged, self.offset, self.limit = False, 0, None
        self.edit_info = None         # table/primary key of the shown result
        self.note = ""
        self.st_db, self.st_table, self.st_records = session.current_db or "", "", ""

        self.frame = tk.Frame(parent, bg=theme.c("strip"))
        paned = tk.PanedWindow(self.frame, orient="vertical", bg=theme.c("strip"), sashwidth=5, bd=0,
                               showhandle=False, opaqueresize=False, proxybackground=theme.c("tree_sel"),
                               proxyborderwidth=0, proxyrelief="flat")
        # opaqueresize=False: dragging the divider moves only a guide line and the panels
        # are resized once on release - live resizing made the window blink
        paned.pack(fill="both", expand=True)
        self._paned = paned
        paned.bind("<Configure>", self._first_layout)
        self.editor = SQLEditor(paned)
        self.editor.text.bind("<Control-Return>", lambda e: (session.run_query(), "break")[1])
        # file shortcuts here too: Tk's text box uses Ctrl+O for "open line"
        self.editor.text.bind("<Control-o>", lambda e: (session.open_sql_file(), "break")[1])
        self.editor.text.bind("<Control-s>", lambda e: (session.save_query(self), "break")[1])
        self.editor.text.bind("<Control-S>", lambda e: (session.save_query(self, True),
                                                       "break")[1])
        self.editor.on_change = lambda: session.query_changed(self)
        paned.add(self.editor, minsize=80, stretch="always", height=260)

        lower = tk.Frame(paned, bg=theme.c("strip"))
        paned.add(lower, minsize=120, stretch="always")
        self._lower = lower
        self.rstrip = BlueTabStrip(lower, on_select=self._result_tab, font_size=9)
        self.rstrip.pack(fill="x")
        body = tk.Frame(lower, bg=theme.c("content"))
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.grid = DataGrid(body, on_page=lambda: session.page_changed(self),
                             default_rows=session.app.settings["row_limit"],
                             on_delete=lambda idx: session.delete_rows(self, idx),
                             on_clone=lambda idx: session.clone_rows(self, idx),
                             on_update=lambda r, c, v: session.update_cell(self, r, c, v))
        self.grid.on_count = lambda shown, total: session.show_record_count(self, shown, total)
        self.grid.grid(row=0, column=0, sticky="nsew")
        mframe = tk.Frame(body, bg=theme.c("content"))
        mframe.grid(row=0, column=0, sticky="nsew")
        self.messages = tk.Text(mframe, font=CODE_FONT, wrap="word", bd=0, padx=8, pady=6,
                                state="disabled", bg=theme.c("content"),
                                fg=theme.c("content_fg"), highlightthickness=0)
        msb = ttk.Scrollbar(mframe, orient="vertical", command=self.messages.yview)
        self.messages.configure(yscrollcommand=msb.set)
        msb.pack(side="right", fill="y")
        self.messages.pack(fill="both", expand=True)
        self.messages.tag_configure("error", foreground=theme.c("msg_err"))
        self.messages.tag_configure("muted", foreground=theme.c("muted"))
        self.pages = {"result": self.grid, "messages": mframe}
        self.rstrip.add("result", "1 Result", icon="result")
        self.rstrip.add("messages", "2 Messages", icon="messages", select=False)
        self.show_page("result")

    def _first_layout(self, event):
        """Editor 40% / results 60% the first time the tab gets its real size."""
        if event.height > 200:
            self._paned.unbind("<Configure>")
            h = event.height
            self._paned.after_idle(lambda: self._place_sash(int(h * 0.40)))

    def _place_sash(self, y):
        try:
            self._paned.sash_place(0, 0, y)
        except tk.TclError:
            pass  # one of the two panels is hidden (Window menu)

    def apply_panels(self, panels):
        """Window menu: show/hide the editor (Query Panel) and results (Result Panel)."""
        self._paned.paneconfigure(self.editor, hide=not panels.get("query", True))
        self._paned.paneconfigure(self._lower, hide=not panels.get("result", True))

    def _result_tab(self, key):
        self.show_page(key)

    def show_page(self, key):
        self.rstrip.select(key)
        self.pages[key].tkraise()

    def log(self, sql, lines, error=False):
        """Append one entry to the Messages tab."""
        t = self.messages
        t.configure(state="normal")
        if t.get("1.0", "end-1c"):
            t.insert("end", "-" * 60 + "\n", "muted")
        short = sql if len(sql) <= 600 else sql[:600] + " ..."
        t.insert("end", f"Query: {short}\n\n")
        for line in lines:
            t.insert("end", line + "\n", "error" if error else ())
        t.insert("end", "\n")
        t.configure(state="disabled")
        t.see("end")


class QuerySession:
    def __init__(self, app, parent, name, profile, conn):
        self.app = app
        self.name = name
        self.profile = profile
        self.conn = conn
        self.running = False
        self.lock = threading.Lock()  # one user of this connection at a time
        self._keepalive_job = None
        self.closed = False           # tab closed: never connect again
        self.dialogs = []             # windows with their own connection (Process List)
        self._schema = {}
        self.current_db = default_database(profile)
        self.databases = []           # for the toolbar database drop-down
        self.st_msg = ""
        self.queries = {}             # key -> QueryTab
        self.q = None                 # active QueryTab
        self._numbers = 0

        # ----- layout: browser | blue frame (query tabs, editor/results, info bar) -----
        self.frame = tk.Frame(parent, bg=theme.c("win"))
        hpaned = tk.PanedWindow(self.frame, orient="horizontal", bg=theme.c("win"), sashwidth=5,
                                bd=0, opaqueresize=False, proxybackground=theme.c("tree_sel"),
                                proxyborderwidth=0, proxyrelief="flat")
        hpaned.pack(fill="both", expand=True)
        self.browser = SchemaBrowser(hpaned, on_open_table=self.open_table,
                                     on_insert_text=self.insert_into_editor,
                                     on_create_table=self.create_table,
                                     on_rename_table=self.rename_table,
                                     on_drop_table=self.drop_table,
                                     on_truncate_table=self.truncate_table,
                                     on_duplicate_table=self.duplicate_table,
                                     on_alter_table=self.alter_table)
        hpaned.add(self.browser, minsize=160, width=300, stretch="never")
        self._hpaned = hpaned
        work = tk.Frame(hpaned, bg=theme.c("strip"))
        hpaned.add(work, minsize=300, stretch="always")
        self.qstrip = BlueTabStrip(work, on_select=self.select_query, on_close=self.close_query,
                                   on_add=self.new_query, font_size=9)
        self.qstrip.pack(fill="x")
        self.qcontent = tk.Frame(work, bg=theme.c("strip"))
        self.qcontent.pack(fill="both", expand=True)
        self.qcontent.rowconfigure(0, weight=1)
        self.qcontent.columnconfigure(0, weight=1)
        self.new_query()

        # ----- start background work for this connection -----
        db = self.current_db
        self.set_status(f"Connected to {profile['user']}@{profile['host']}:{profile['port']}"
                        + (f" / {db}" if db else ""))
        self._schedule_keepalive()
        self.browser.connect(name, profile, lambda p=profile: open_connection(p))
        self._load_schema()
        self._load_databases()

    # ---------------- active query tab (used by the main window) ----------------
    @property
    def editor(self):
        return self.q.editor

    @property
    def grid(self):
        return self.q.grid

    @property
    def st_db(self):
        return self.q.st_db if self.q else ""

    @property
    def st_table(self):
        return self.q.st_table if self.q else ""

    @property
    def st_records(self):
        return self.q.st_records if self.q else ""

    # ---------------- query tabs ----------------
    def new_query(self):
        self._numbers += 1
        q = QueryTab(self, self.qcontent, self._numbers)
        q.frame.grid(row=0, column=0, sticky="nsew")
        q.editor.set_schema(self._schema)
        q.apply_panels(self.app.panels)
        self.queries[q.key] = q
        self.qstrip.add(q.key, q.title, icon="query", closable=True)
        self.select_query(q.key)
        return q

    def apply_panels(self, panels):
        """Window menu: show/hide the table list (Table Panel), editor and results."""
        self._hpaned.paneconfigure(self.browser, hide=not panels.get("table", True))
        for q in self.queries.values():
            q.apply_panels(panels)

    def select_query(self, key):
        q = self.queries.get(key)
        if not q:
            return
        self.q = q
        self.qstrip.select(key)
        q.frame.tkraise()
        self._refresh_info()
        self.app.refresh_status(self)
        q.editor.text.focus_set()

    def close_query(self, key):
        q = self.queries.get(key)
        if not q:
            return
        if self.running and getattr(self, "_running_q", None) is q:
            messagebox.showinfo("Busy", f"A query is still running in '{q.title}'.")
            return
        if not self.confirm_unsaved([q]):
            return
        order = list(self.qstrip.order)
        i = order.index(key)
        self.qstrip.remove(key)
        del self.queries[key]
        q.frame.destroy()
        if not self.queries:
            self._numbers = 0
            self.new_query()       # always keep one query tab
        else:
            rest = [k for k in order if k != key]
            self.select_query(rest[min(i, len(rest) - 1)])

    # ---------------- .sql files ----------------
    FILETYPES = [("SQL files", "*.sql"), ("Text files", "*.txt"), ("All files", "*.*")]
    MAX_OPEN = 20 * 1024 * 1024

    def query_changed(self, q):
        dirty = q.path is not None and q.editor.text.get("1.0", "end-1c") != q.saved_text
        if dirty != q.dirty:
            q.dirty = dirty
            self._show_query_title(q)

    def _show_query_title(self, q):
        name = q.title if len(q.title) <= 32 else q.title[:29] + "..."
        if q.key in self.queries:
            self.qstrip.rename(q.key, name + (" *" if q.dirty else ""))

    def open_sql_file(self, path=None):
        """File > Open SQL File (Ctrl+O): show a .sql file in a query tab named after it."""
        path = path or filedialog.askopenfilename(
            parent=self.frame, title="Open SQL file", filetypes=self.FILETYPES,
            initialdir=self.app.last_sql_dir)
        if not path:
            return None
        path = os.path.normpath(os.path.abspath(path))
        self.app.last_sql_dir = os.path.dirname(path)
        for q in self.queries.values():  # already open: just show it
            if q.path and os.path.normcase(q.path) == os.path.normcase(path):
                self.select_query(q.key)
                return q
        try:
            if os.path.getsize(path) > self.MAX_OPEN:
                messagebox.showwarning("Open SQL file", f"{os.path.basename(path)} is larger "
                                       "than 20 MB - too big for the query editor.")
                return None
            with open(path, "rb") as f:
                raw = f.read()
        except OSError as ex:
            messagebox.showerror("Open SQL file", f"Could not open the file:\n\n{ex}")
            return None
        bom = raw.startswith(b"\xef\xbb\xbf")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")  # older ANSI files
        newline = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        q = self.q
        reuse = q and not q.path and not q.editor.text.get("1.0", "end-1c").strip()
        if not reuse:
            q = self.new_query()
        ed = q.editor
        ed.text.delete("1.0", "end")
        ed.text.insert("1.0", text)
        ed.text.edit_reset()           # Ctrl+Z does not go back past the opened file
        ed.text.mark_set("insert", "1.0")
        ed.text.see("1.0")
        ed.highlight()
        q.path, q.saved_text, q.newline, q.bom = path, text, newline, bom
        q.title, q.dirty = os.path.basename(path), False
        self._show_query_title(q)
        self.select_query(q.key)
        self.set_status(f"Opened {path}")
        return q

    def save_query(self, q=None, save_as=False):
        """Ctrl+S: save the query tab to its .sql file (asks for a name the first time).
        Ctrl+Shift+S / Save As: always ask. Returns True when saved."""
        q = q or self.q
        if not q:
            return False
        path = q.path
        if save_as or not path:
            base = q.title if q.path else re.sub(r'[\\/:*?"<>|]', "_", q.title)
            path = filedialog.asksaveasfilename(
                parent=self.frame, title="Save query as", defaultextension=".sql",
                filetypes=self.FILETYPES,
                initialdir=os.path.dirname(q.path) if q.path else self.app.last_sql_dir,
                initialfile=base if base.lower().endswith(".sql") else base + ".sql")
            if not path:
                return False
            path = os.path.normpath(os.path.abspath(path))
        text = q.editor.text.get("1.0", "end-1c")
        data = text.replace("\n", q.newline).encode("utf-8")
        if q.bom:
            data = b"\xef\xbb\xbf" + data
        tmp = path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except OSError as ex:
            try:
                os.remove(tmp)
            except OSError:
                pass
            messagebox.showerror("Save query", f"Could not save the file:\n\n{ex}")
            return False
        self.app.last_sql_dir = os.path.dirname(path)
        q.path, q.saved_text, q.title, q.dirty = path, text, os.path.basename(path), False
        self._show_query_title(q)
        self.set_status(f"Saved {path}")
        return True

    def confirm_unsaved(self, tabs=None):
        """Ask to save each tab whose .sql file has unsaved changes.
        Returns False when the user pressed Cancel."""
        for q in list(tabs if tabs is not None else self.queries.values()):
            if not q.dirty:
                continue
            if self.app.active is not self and self in self.app.sessions:
                self.app.activate(self)
            self.select_query(q.key)
            ans = messagebox.askyesnocancel(
                "Unsaved changes", f"Save changes to {q.title}?\n\n{q.path}",
                parent=self.frame)
            if ans is None:
                return False
            if ans and not self.save_query(q):
                return False
        return True

    def close_active_query(self):
        if self.q:
            self.close_query(self.q.key)

    def _refresh_info(self):
        """Database / table of the active query tab, shown in the status bar."""
        q = self.q
        if q and self.app.active is self:
            self.app.show_db_table(q.st_db or self.current_db or "", q.st_table or "")

    # ---------------- helpers ----------------
    def post(self, fn, *args):
        """Run fn on the Tk thread (worker threads must not touch widgets)."""
        self.app.ui_queue.put((fn, args))

    def set_status(self, msg):
        self.st_msg = msg
        self.app.refresh_status(self)

    def _set_running(self, running, msg=None):
        self.running = running
        if msg is not None:
            self.st_msg = msg
        self._refresh_info()
        self.app.session_state_changed(self)

    def _new_connection(self):
        """Reconnect and return to the database the user had selected."""
        if self.closed:
            raise pymysql.err.InterfaceError(0, "The tab was closed.")
        conn = open_connection(self.profile)
        if self.current_db:
            try:
                with conn.cursor() as cur:
                    cur.execute("USE " + qid_raw(self.current_db))
            except Exception:
                pass
        return conn

    def show_record_count(self, q, shown, total):
        if shown is None:
            q.st_records = ""
        elif shown != total:
            q.st_records = f"{shown:,} of {total:,} row(s) (filtered)"
        else:
            q.st_records = f"{shown:,} row(s)"
        if q is self.q:
            self.app.refresh_status(self)

    # ---------------- databases / schema ----------------
    def _load_databases(self):
        wanted = [d.strip() for d in self.profile.get("databases", "").split(";") if d.strip()]

        def work():
            try:
                conn = open_connection(self.profile)
                try:
                    with conn.cursor() as cur:
                        cur.execute("SHOW DATABASES")
                        names = [r[0] for r in cur.fetchall()]
                finally:
                    conn.close()
            except Exception:
                return
            if wanted:
                lower = {n.lower(): n for n in names}
                names = [lower.get(w.lower(), w) for w in wanted]
            self.post(self._databases_loaded, names)
        threading.Thread(target=work, daemon=True).start()

    def _open_databases(self, current=None):
        """Databases this connection has open (sidebar / toolbar list), current one first
        if missing. Used for the Referenced Database list of foreign keys."""
        dbs = list(self.databases)
        if not dbs:
            dbs = [d.strip() for d in self.profile.get("databases", "").split(";") if d.strip()]
        if current and current not in dbs:
            dbs.insert(0, current)
        return dbs

    def _databases_loaded(self, names):
        self.databases = names
        self.app.refresh_db_combo(self)

    def _load_schema(self):
        """Table/column names of the current database, for autocomplete."""
        db = self.current_db

        def work():
            tables = {}
            try:
                conn = open_connection(self.profile)
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS"
                                    " WHERE TABLE_SCHEMA = COALESCE(%s, DATABASE())"
                                    " ORDER BY TABLE_NAME, ORDINAL_POSITION", (db,))
                        for tbl, col in cur.fetchall():
                            tables.setdefault(tbl, []).append(col)
                finally:
                    conn.close()
            except Exception:
                return
            self.post(self._set_schema, tables)
        threading.Thread(target=work, daemon=True).start()

    def _set_schema(self, tables):
        self._schema = tables
        for q in self.queries.values():
            q.editor.set_schema(tables)

    def use_database(self, db):
        """Toolbar drop-down: switch this connection to another database."""
        if not self.conn or self.running or not db or db == self.current_db:
            return
        self._set_running(True, f"Switching to {db}...")

        def work():
            err = None
            with self.lock:
                try:
                    self.conn.ping(reconnect=True)
                    with self.conn.cursor() as cur:
                        cur.execute("USE " + qid_raw(db))
                except Exception as ex:
                    err = str(ex)
            self.post(self._db_switched, db, err)
        threading.Thread(target=work, daemon=True).start()

    def _db_switched(self, db, err):
        if err:
            self._set_running(False, "Could not change database")
            messagebox.showerror("Change database", err)
        else:
            self.current_db = db
            for q in self.queries.values():
                q.st_db = db
            self._set_running(False, f"Database changed to {db}")
            self._load_schema()
        self.app.refresh_db_combo(self)

    # ---------------- create table ----------------
    def create_table(self, db):
        """Browser: right-click Tables > Create Table..."""
        if not self.app.license_ok():
            return
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.")
            return
        from create_table import CreateTableDialog
        dbs = list(self.databases) or ([db] if db else [])
        if db and db not in dbs:
            dbs.insert(0, db)

        def created(database, table):
            self.browser.reload_db(database)
            if database == self.current_db:
                self._load_schema()
            self.set_status(f"Table {database}.{table} created")
        CreateTableDialog(self.frame.winfo_toplevel(), self.profile,
                          lambda p=self.profile: open_connection(p), dbs, db,
                          on_created=created, ref_databases=self._open_databases(db))

    def alter_table(self, db, table):
        """Browser: right-click a table > Alter Table..."""
        if not self.app.license_ok():
            return
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.")
            return
        from create_table import CreateTableDialog

        def altered(database, new_name):
            self.browser.reload_db(database)
            self.browser.select_table(database, new_name)
            if database == self.current_db:
                self._load_schema()
            self.set_status(f"Table {database}.{new_name} altered")
        CreateTableDialog(self.frame.winfo_toplevel(), self.profile,
                          lambda p=self.profile: open_connection(p), [db], db,
                          on_created=altered, alter_table=table,
                          ref_databases=self._open_databases(db))

    def rename_table(self, db, table):
        """Browser: right-click a table > Rename Table... (or F2)."""
        if not self.app.license_ok():
            return
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.")
            return
        new = simpledialog.askstring("Rename Table", f"New name for table `{table}`\n"
                                     f"(database {db}):", initialvalue=table,
                                     parent=self.frame.winfo_toplevel())
        if new is None:
            return
        new = new.strip()
        if not new or new == table:
            return
        if len(new) > 64:
            messagebox.showwarning("Rename Table", "A table name can be at most 64 characters.")
            return
        if new.endswith(" ") or "/" in new or "\\" in new or "." in new:
            messagebox.showwarning("Rename Table", "The name cannot contain '/', '\\' or '.'.")
            return
        sql = f"RENAME TABLE {qid_raw(db)}.{qid_raw(table)} TO {qid_raw(db)}.{qid_raw(new)}"
        self.set_status(f"Renaming {table} to {new}...")

        def work():
            err = None
            try:
                conn = open_connection(self.profile)
                try:
                    with conn.cursor() as cur:
                        cur.execute(sql)
                finally:
                    conn.close()
            except Exception as ex:
                err = ex
            self.post(self._table_renamed, db, table, new, err)
        threading.Thread(target=work, daemon=True).start()

    def _table_renamed(self, db, old, new, err):
        if err:
            code = err.args[0] if getattr(err, "args", None) else ""
            msg = err.args[1] if len(getattr(err, "args", ())) > 1 else str(err)
            self.set_status("Rename failed")
            messagebox.showerror("Rename Table", f"Could not rename `{old}`:\n\n"
                                 f"Error {code}: {msg}")
            return
        self.browser.reload_db(db)
        self.browser.select_table(db, new)
        if db == self.current_db:
            self._load_schema()
        self.set_status(f"Table {db}.{old} renamed to {new}")

    def drop_table(self, db, table, is_view=False):
        """Browser: right-click a table > Delete Table From Database (or Del)."""
        if not self.app.license_ok():
            return
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.")
            return
        what = "view" if is_view else "table"
        detail = ("The view definition will be removed." if is_view else
                  "The table and ALL of its data will be permanently deleted.")
        if not messagebox.askyesno(
                "Delete Table From Database",
                f"Do you really want to delete the {what} `{table}` from database "
                f"`{db}`?\n\n{detail}\nThis cannot be undone.",
                icon="warning", default="no", parent=self.frame.winfo_toplevel()):
            return
        sql = f"DROP {'VIEW' if is_view else 'TABLE'} {qid_raw(db)}.{qid_raw(table)}"
        self.set_status(f"Deleting {what} {table}...")

        def work():
            err = None
            try:
                conn = open_connection(self.profile)
                try:
                    with conn.cursor() as cur:
                        cur.execute(sql)
                finally:
                    conn.close()
            except Exception as ex:
                err = ex
            self.post(self._table_dropped, db, table, what, err)
        threading.Thread(target=work, daemon=True).start()

    def duplicate_table(self, db, table):
        """Browser: right-click a table > Duplicate Table Structure/Data..."""
        if not self.app.license_ok():
            return
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.")
            return
        from duplicate_table import DuplicateTableDialog

        def done(database, new):
            self.browser.reload_db(database)
            self.browser.select_table(database, new)
            if database == self.current_db:
                self._load_schema()
            self.set_status(f"Table {database}.{table} copied to {new}")
        DuplicateTableDialog(self.frame.winfo_toplevel(), lambda p=self.profile:
                             open_connection(p), db, table, on_done=done)

    def truncate_table(self, db, table):
        """Browser: right-click a table > Truncate Table."""
        if not self.app.license_ok():
            return
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.")
            return
        if not messagebox.askyesno(
                "Truncate Table",
                f"Do you really want to truncate the table `{table}` in database `{db}`?\n\n"
                "ALL rows will be permanently deleted. The table structure is kept and "
                "AUTO_INCREMENT starts again from 1.\nThis cannot be undone.",
                icon="warning", default="no", parent=self.frame.winfo_toplevel()):
            return
        sql = f"TRUNCATE TABLE {qid_raw(db)}.{qid_raw(table)}"
        self.set_status(f"Truncating {table}...")

        def work():
            err = None
            try:
                conn = open_connection(self.profile)
                try:
                    with conn.cursor() as cur:
                        cur.execute(sql)
                finally:
                    conn.close()
            except Exception as ex:
                err = ex
            self.post(self._table_truncated, db, table, err)
        threading.Thread(target=work, daemon=True).start()

    def _table_truncated(self, db, table, err):
        if err:
            code = err.args[0] if getattr(err, "args", None) else ""
            msg = err.args[1] if len(getattr(err, "args", ())) > 1 else str(err)
            self.set_status(f"Could not truncate {table}")
            hint = ("\n\nAnother table has a foreign key that references this table, so "
                    "MySQL does not allow TRUNCATE. Delete the rows with DELETE FROM instead, "
                    "or remove the foreign key first.") if code in (1701,) else ""
            messagebox.showerror("Truncate Table",
                                 f"Could not truncate `{table}`:\n\nError {code}: {msg}{hint}")
            return
        self.set_status(f"Table {db}.{table} truncated - all rows deleted")
        # a result grid still showing rows of this table is now out of date: refresh it
        for q in self.queries.values():
            info = q.edit_info
            if isinstance(info, dict) and info["db"] == db and info["table"] == table \
                    and q.last_sql and not self.running:
                self._start(q, q.last_sql)
                break

    def _table_dropped(self, db, table, what, err):
        if err:
            code = err.args[0] if getattr(err, "args", None) else ""
            msg = err.args[1] if len(getattr(err, "args", ())) > 1 else str(err)
            self.set_status(f"Could not delete {what} {table}")
            hint = ("\n\nAnother table has a foreign key that references this table. "
                    "Delete that foreign key (or that table) first.") if code in (1217, 1451, 3730) else ""
            messagebox.showerror("Delete Table From Database",
                                 f"Could not delete `{table}`:\n\nError {code}: {msg}{hint}")
            return
        self.browser.reload_db(db)
        if db == self.current_db:
            self._load_schema()
        for q in self.queries.values():  # result of the deleted table can no longer be edited
            info = q.edit_info
            if isinstance(info, dict) and info["db"] == db and info["table"] == table:
                q.edit_info = None
                q.grid.set_editable(False, f"{table} was deleted")
        self.set_status(f"{what.capitalize()} {db}.{table} deleted")

    # ---------------- editor helpers ----------------
    def open_table(self, db, table):
        """Double-click on a table in the browser: add SELECT * and run it."""
        sql = f"SELECT * FROM `{db.replace('`', '``')}`.`{table.replace('`', '``')}`;"
        t = self.editor.text
        if t.get("end-2c", "end-1c") not in ("", "\n"):
            t.insert("end-1c", "\n")
        t.insert("end-1c", sql)
        t.mark_set("insert", "end-2c")
        t.see("insert")
        self.editor.highlight()
        self.run_query()

    def insert_into_editor(self, text):
        self.editor.text.insert("insert", text)
        self.editor.text.focus_set()
        self.editor.highlight()

    # ---------------- keep-alive ----------------
    def _schedule_keepalive(self):
        if self._keepalive_job:
            self.frame.after_cancel(self._keepalive_job)
            self._keepalive_job = None
        interval = self.profile.get("keepalive")
        if self.conn and interval:
            self._keepalive_job = self.frame.after(int(interval) * 1000, self._keepalive_tick)

    def _keepalive_tick(self):
        self._keepalive_job = None
        conn = self.conn
        if conn and not self.running:
            def ping():
                if self.lock.acquire(blocking=False):  # skip if a query is using it
                    try:
                        if self.closed or self.conn is not conn:
                            return  # tab closed meanwhile: don't reconnect it
                        conn.ping(reconnect=True)
                    except Exception:
                        pass
                    finally:
                        self.lock.release()
            threading.Thread(target=ping, daemon=True).start()
        self._schedule_keepalive()

    # ---------------- running queries ----------------
    def _can_run(self):
        if self.running:
            return False
        if not self.app.license_ok():
            return False
        if not self.conn:
            messagebox.showwarning("Disconnected", "This tab is disconnected.\n\n"
                                   "Open a new connection with File > New Connection (+).")
            return False
        return True

    def run_query(self):
        if not self._can_run():
            return
        q = self.q
        sql = q.editor.statement_to_run().strip()  # selection or statement at cursor
        if not sql:
            return
        q.last_sql = sql
        q.grid.v_first.set("0")  # a new statement starts at the first row
        self._start(q, sql)

    def page_changed(self, q):
        """Grid toolbar: previous / next page, refresh, # of rows, Limit rows."""
        if not q.last_sql or not self._can_run():
            return
        self._start(q, q.last_sql)

    def _start(self, q, base_sql):
        enabled, offset, count = q.grid.page_params()
        sql, q.paged = add_limit(base_sql, offset, count, enabled)
        q.offset = offset if q.paged else 0
        q.limit = count if q.paged else None
        self._running_q = q
        self._set_running(True, "Executing query...")
        threading.Thread(target=self._execute, args=(q, sql), daemon=True).start()

    def _run_once(self, q, sql):
        try:
            self.conn.ping(reconnect=True)
        except Exception:
            self.conn = self._new_connection()
        with self.conn.cursor() as cur:
            cur.execute(sql)
            if cur.description:  # query returned rows (SELECT, SHOW, ...)
                cols = [d[0] for d in cur.description]
                numeric = [d[1] in NUMERIC_TYPES for d in cur.description]
                fields = [(_s(f.db), _s(f.org_table), _s(f.org_name))
                          for f in getattr(getattr(cur, "_result", None), "fields", []) or []]
                if q.limit:
                    rows = cur.fetchmany(q.limit)
                    more = cur.fetchone() is not None
                else:
                    rows, more = cur.fetchall(), False
                edit = self._edit_info(cur, fields)
                result = ("rows", cols, rows, more, numeric, edit)
            else:
                result = ("affected", cur.rowcount)
            try:
                cur.execute("SELECT DATABASE()")
                result = result + (cur.fetchone()[0],)
            except Exception:
                result = result + (self.current_db,)
        return result

    def _execute(self, q, sql):
        with self.lock:
            start = time.perf_counter()
            try:
                try:
                    result = self._run_once(q, sql)
                except pymysql.err.OperationalError as ex:
                    # Connection dropped: reconnect and retry once, but only for
                    # read-only queries (a write might already have been applied).
                    if ex.args and ex.args[0] in CONNECTION_LOST and is_read_only(sql):
                        try:
                            self.conn.close()
                        except Exception:
                            pass
                        self.conn = self._new_connection()
                        result = self._run_once(q, sql)
                    else:
                        raise
            except Exception as ex:
                code = ex.args[0] if isinstance(ex, pymysql.err.MySQLError) and ex.args \
                    and isinstance(ex.args[0], int) else None
                msg = ex.args[1] if code is not None and len(ex.args) > 1 else str(ex)
                lines = ([f"Error Code: {code}"] if code is not None else []) + [str(msg)]
                if code in CONNECTION_LOST:
                    lines += ["", "The connection to the server was dropped. Possible causes:",
                              "  - Firewall, antivirus or VPN closing the connection",
                              "  - Query ran longer than the server's timeouts",
                              "  - Result or statement larger than max_allowed_packet",
                              "  - The server restarted or killed the session"]
                    if not is_read_only(sql):
                        lines += ["", "This was not a read-only query, so it was NOT retried.",
                                  "Check whether it was applied before running it again."]
                result = ("error", lines)
            elapsed = time.perf_counter() - start
        self.post(self._show_result, q, sql, result, elapsed)

    @staticmethod
    def _edit_info(cur, fields):
        """Can rows of this result be deleted/cloned? Returns a dict with the
        table and primary key, or a string saying why not."""
        tables = {(d, t) for d, t, _ in fields if t}
        if len(tables) != 1:
            return "Read only: result must come from one table"
        db, table = tables.pop()
        try:
            cur.execute("SELECT TABLE_TYPE FROM information_schema.TABLES "
                        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (db, table))
            row = cur.fetchone()
            if not row:
                return "Read only: table not found"
            if row[0] != "BASE TABLE":
                return "Read only: not available for views"
            cur.execute("SELECT COLUMN_NAME, COLUMN_KEY, EXTRA FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                        (db, table))
            cols = cur.fetchall()
        except Exception:
            return "Read only: could not read table structure"
        pk = [c for c, key, _ in cols if key == "PRI"]
        if not pk:
            return f"Read only: {table} has no primary key"
        where = {}
        for i, (d, t, org) in enumerate(fields):
            if t == table:
                where.setdefault(org.lower(), i)
        pk_idx = [where.get(p.lower()) for p in pk]
        if None in pk_idx:
            missing = ", ".join(p for p, i in zip(pk, pk_idx) if i is None)
            return f"Read only: add primary key column ({missing}) to the SELECT"
        auto = {c for c, _, extra in cols if "auto_increment" in (extra or "").lower()}
        generated = {c for c, _, extra in cols
                     if re.search(r"\b(VIRTUAL|STORED) GENERATED\b", (extra or "").upper())}
        insert_cols = [c for c, _, _ in cols if c not in auto and c not in generated]
        need_new = [] if any(p in auto for p in pk) else list(pk)
        real = {c.lower(): c for c, _, _ in cols}
        gen_l = {c.lower() for c in generated}
        # per result column: the table column it edits, or None (expression, generated)
        col_names = [real.get(org.lower()) if t == table and d == db and org and
                     org.lower() not in gen_l else None for d, t, org in fields]
        return {"db": db, "table": table, "pk": pk, "pk_idx": pk_idx,
                "insert_cols": insert_cols, "need_new": need_new, "col_names": col_names}

    def _show_result(self, q, sql, result, elapsed):
        kind = result[0]
        timing = f"Execution Time : {elapsed:.3f} sec"
        if q.paged and q.last_sql:  # show the page size, not our internal +1 row
            sql = q.last_sql.strip().rstrip(";").rstrip() + f"\nLIMIT {q.offset}, {q.limit}"
        if kind == "error":
            q.log(sql, result[1] + ["", timing], error=True)
            q.show_page("messages")
            self._set_running(False, "Error - see Messages")
            return
        new_db = result[-1]
        if new_db != self.current_db:  # e.g. a USE statement
            self.current_db = new_db
            self._load_schema()
            self.app.refresh_db_combo(self)
        db, table = detect_table(q.last_sql or "")
        q.st_db = db or self.current_db or ""
        q.st_table = table or ""
        note, q.note = q.note, ""
        if kind == "affected":
            q.edit_info = None
            q.grid.show_message(f"{result[1]} row(s) affected")
            q.grid.set_paging(pageable=False, has_more=False)
            q.st_records = ""
            q.log(sql, [f"{result[1]} row(s) affected", "", timing])
            q.show_page("messages")
            self._set_running(False, f"{result[1]} row(s) affected  |  {elapsed:.3f} s")
            return
        _, cols, rows, more, numeric, edit, _db = result
        q.grid.set_result(cols, rows, numeric)
        q.grid.export_name = _result_table(sql, edit, _db)
        q.edit_info = edit if isinstance(edit, dict) else None
        if isinstance(edit, dict):
            q.grid.set_editable(True, "", edit["table"],
                                [n is not None for n in edit["col_names"]])
        else:
            q.grid.set_editable(False, edit)
        q.grid.set_paging(pageable=q.paged, has_more=more)
        if q.paged and rows:
            span = f"rows {q.offset + 1:,}-{q.offset + len(rows):,}"
            span += "  (more rows: ▶)" if more else ""
        elif q.paged:
            span = "no rows on this page" if q.offset else "0 rows"
        else:
            span = f"{len(rows):,} row(s)"
        q.log(sql, [f"{len(rows):,} row(s) returned", "", timing])
        q.show_page("result")
        self._set_running(False, (f"{note}  |  " if note else "") + f"{span}  |  {elapsed:.3f} s")

    # ---------------- delete / clone rows ----------------
    def _edit_ready(self, q):
        return isinstance(q.edit_info, dict) and self._can_run()

    def delete_rows(self, q, raw_idx):
        if not self._edit_ready(q):
            return
        info = q.edit_info
        keys = [[q.grid.rows[i][j] for j in info["pk_idx"]] for i in raw_idx]
        name = f"{info['db']}.{info['table']}"
        preview = "\n".join("  " + ", ".join(f"{p} = {v}" for p, v in zip(info["pk"], k))
                            for k in keys[:5])
        more = f"\n  ... and {len(keys) - 5} more" if len(keys) > 5 else ""
        if not messagebox.askyesno(
                "Delete rows", f"Delete {len(keys)} row(s) from {name}?\n\n{preview}{more}"
                "\n\nThis cannot be undone.", icon="warning", default="no"):
            return
        where = " AND ".join(f"{qid(p)} = %s" for p in info["pk"])
        sql = f"DELETE FROM {qid(info['db'])}.{qid(info['table'])} WHERE {where} LIMIT 1"
        self._modify(q, "delete", [(sql, k) for k in keys], name)

    def clone_rows(self, q, raw_idx):
        if not self._edit_ready(q):
            return
        info = q.edit_info
        name = f"{info['db']}.{info['table']}"
        if len(raw_idx) > 1 and not messagebox.askyesno(
                "Clone rows", f"Clone {len(raw_idx)} rows in {name}?"):
            return
        cols = info["insert_cols"]
        need = set(info["need_new"])
        col_sql = ", ".join(qid(c) for c in cols)
        sel_sql = ", ".join("%s" if c in need else qid(c) for c in cols)
        where = " AND ".join(f"{qid(p)} = %s" for p in info["pk"])
        t = f"{qid(info['db'])}.{qid(info['table'])}"
        sql = f"INSERT INTO {t} ({col_sql}) SELECT {sel_sql} FROM {t} WHERE {where} LIMIT 1"
        statements = []
        for i in raw_idx:
            key = [q.grid.rows[i][j] for j in info["pk_idx"]]
            new_vals = {}
            for p, old in zip(info["pk"], key):  # key is not auto-increment: ask for it
                if p in need:
                    v = simpledialog.askstring(
                        "Clone row", f"The primary key is not auto-increment.\n\n"
                        f"New value for {p} (copied from {old}):", initialvalue=str(old),
                        parent=self.frame)
                    if v is None:
                        return
                    new_vals[p] = v
            params = [new_vals[c] for c in cols if c in need] + key
            statements.append((sql, params))
        self._modify(q, "clone", statements, name)

    def update_cell(self, q, raw, col, value):
        """Save one edited cell: UPDATE table SET col = value WHERE <primary key>."""
        if not self._edit_ready(q) or q.grid.v_mode.get() == "(Read Only)":
            return
        info = q.edit_info
        column = info["col_names"][col]
        if column is None:
            return
        old_row = q.grid.rows[raw]
        key = [old_row[j] for j in info["pk_idx"]]
        name = f"{info['db']}.{info['table']}"
        where = " AND ".join(f"{qid(p)} = %s" for p in info["pk"])
        sql = (f"UPDATE {qid(info['db'])}.{qid(info['table'])} SET {qid(column)} = %s "
               f"WHERE {where} LIMIT 1")
        self._set_running(True, f"Saving {column}...")

        def work():
            err, count, saved = None, 0, value
            with self.lock:
                try:
                    self.conn.ping(reconnect=True)
                    with self.conn.cursor() as cur:
                        count = cur.execute(sql, [value] + key)
                        # read back what MySQL stored (type conversion, truncation...)
                        cur.execute(f"SELECT {qid(column)} FROM {qid(info['db'])}."
                                    f"{qid(info['table'])} WHERE {where} LIMIT 1",
                                    [value if qid(p) == qid(column) else k
                                     for p, k in zip(info["pk"], key)])
                        row = cur.fetchone()
                        saved = row[0] if row else value
                except Exception as ex:
                    err = ex
            self.post(self._cell_saved, q, raw, col, column, saved, count, err, name)
        threading.Thread(target=work, daemon=True).start()

    def _cell_saved(self, q, raw, col, column, saved, count, err, name):
        if err:
            args = getattr(err, "args", ())
            msg = f"Error {args[0]}: {args[1]}" if len(args) > 1 else str(err)
            q.log(f"Update {column} in {name}", [msg, "", "Nothing was changed."], error=True)
            self._set_running(False, "Error - cell not saved")
            messagebox.showerror("Edit cell", f"{msg}\n\nThe cell was not changed.")
            return
        if raw < len(q.grid.rows):
            q.grid.update_cell(raw, col, saved)
        note = f"{column} saved in {name}" if count else \
            f"{column}: no row changed in {name} (same value, or the row was deleted)"
        q.log(f"Update {column} in {name}", [note])
        self._set_running(False, note)

    def _modify(self, q, kind, statements, name):
        """Run DELETE/INSERT statements as one transaction in the background."""
        self._running_q = q
        self._set_running(True, "Deleting..." if kind == "delete" else "Cloning...")

        def work():
            with self.lock:
                done, new_ids, err = 0, [], None
                try:
                    self.conn.ping(reconnect=True)
                    self.conn.begin()
                    with self.conn.cursor() as cur:
                        for sql, params in statements:
                            done += cur.execute(sql, params)
                            if kind == "clone" and cur.lastrowid:
                                new_ids.append(cur.lastrowid)
                    self.conn.commit()
                except Exception as ex:
                    try:
                        self.conn.rollback()
                    except Exception:
                        pass
                    err, done, new_ids = str(ex), 0, []
            self.post(self._after_modify, q, kind, len(statements), done, new_ids, err, name)
        threading.Thread(target=work, daemon=True).start()

    def _after_modify(self, q, kind, wanted, done, new_ids, err, name):
        title = "Delete rows" if kind == "delete" else "Clone row"
        if err:
            q.log(f"{title} in {name}", [err, "", "Nothing was changed (rolled back)."],
                  error=True)
            self._set_running(False, "Error - nothing was changed")
            messagebox.showerror(title, f"{err}\n\nNothing was changed (rolled back).")
            return
        if kind == "delete":
            note = f"{done} row(s) deleted from {name}"
            if done < wanted:
                note += f" ({wanted - done} not found - already deleted?)"
        else:
            note = f"{done} row(s) cloned in {name}"
            if new_ids:
                note += " - new id: " + ", ".join(str(i) for i in new_ids[:10])
        q.log(f"{title} in {name}", [note])
        q.grid.checked.clear()
        q.note = note
        self._set_running(False, note)
        if q.last_sql:
            self._start(q, q.last_sql)  # refresh the current page

    # ---------------- closing ----------------
    def disconnect(self):
        """Close the connection but keep the tab (and the editor text)."""
        if self._keepalive_job:
            self.frame.after_cancel(self._keepalive_job)
            self._keepalive_job = None
        # wait briefly for a keep-alive ping / query to let go of the connection
        got = self.lock.acquire(timeout=1)
        try:
            conn, self.conn = self.conn, None
            close_connection(conn)
        finally:
            if got:
                self.lock.release()
        self._set_schema({})
        self.browser.clear()
        for q in self.queries.values():
            q.grid.set_editable(False, "Disconnected")
        self.st_msg = "Disconnected"
        self.app.session_state_changed(self)

    def close(self):
        """Close every MySQL connection of this tab and destroy its widgets."""
        self.closed = True
        for d in self.dialogs:  # Process List windows opened for this tab
            try:
                d.destroy()     # closes their own connection
            except Exception:
                pass
        self.dialogs = []
        self.disconnect()
        self.browser.disconnect()
        self.frame.destroy()


def close_connection(conn):
    """Close a pymysql connection; if a clean close fails, drop the socket anyway."""
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        try:
            conn._force_close()
        except Exception:
            pass


def _result_table(sql, edit, db):
    """'db.table' a result came from (for Export Data), or '' if unknown."""
    if isinstance(edit, dict):
        return f"{edit['db']}.{edit['table']}"
    tdb, table = detect_table(sql or "")
    if not table:
        return ""
    tdb = tdb or db
    return f"{tdb}.{table}" if tdb else table
