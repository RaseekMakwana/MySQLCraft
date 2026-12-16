"""Duplicate Table window (right-click a table > Duplicate Table Structure/Data).

    [icon] Copy 'testing' to new table
           [testing_copy        ]
    [x] With all fields  [x] With indexes  [ ] With triggers
    ( ) Structure only   (o) Structure and data
    +---------------------------+
    | [x] id                    |
    | [x] heading   ...         |
    +---------------------------+
                        [Copy] [Cancel]

How the copy is made (build_steps):
  with indexes    : CREATE TABLE new LIKE old  (keeps keys, defaults, AUTO_INCREMENT)
                    ALTER TABLE new DROP COLUMN ...   (fields that are not ticked)
                    INSERT INTO new (...) SELECT ... FROM old      (structure and data)
  without indexes : CREATE TABLE new AS SELECT <fields> FROM old [WHERE 1 = 0]
  with triggers   : CREATE TRIGGER ... ON new  (one per trigger of the old table)
Foreign keys are not copied (MySQL's CREATE TABLE ... LIKE does not copy them).
If a step fails, the half-made new table is dropped again.
"""
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import icons
import theme


def qi(name):
    return "`" + str(name).replace("`", "``") + "`"


def validate_name(new, old):
    new = new.strip()
    if not new:
        return "Enter a name for the new table."
    if new == old:
        return "The new table needs a different name."
    if len(new) > 64:
        return "A table name can be at most 64 characters."
    if any(ch in new for ch in "/\\."):
        return "The name cannot contain '/', '\\' or '.'."
    return None


def build_steps(db, old, new, columns, selected, generated=(), with_indexes=True,
                with_data=True, triggers=()):
    """Return the list of SQL statements that make the copy.
    columns: all columns in order; selected: ticked columns; generated: computed columns;
    triggers: [(name, timing, event, statement)]."""
    if not selected:
        raise ValueError("Tick at least one field.")
    sel = [c for c in columns if c in set(selected)]
    src, dst = f"{qi(db)}.{qi(old)}", f"{qi(db)}.{qi(new)}"
    steps = []
    if with_indexes:
        steps.append(f"CREATE TABLE {dst} LIKE {src}")
        dropped = [c for c in columns if c not in set(sel)]
        if dropped:
            steps.append(f"ALTER TABLE {dst} " + ", ".join(f"DROP COLUMN {qi(c)}" for c in dropped))
        if with_data:
            ins = [c for c in sel if c not in set(generated)]  # computed values are not inserted
            if ins:
                cols = ", ".join(qi(c) for c in ins)
                steps.append(f"INSERT INTO {dst} ({cols}) SELECT {cols} FROM {src}")
    else:
        cols = ", ".join(qi(c) for c in sel)
        steps.append(f"CREATE TABLE {dst} AS SELECT {cols} FROM {src}"
                     + ("" if with_data else " WHERE 1 = 0"))
    for name, timing, event, statement in triggers:
        tname = name.replace(old, new) if old in name and name.replace(old, new) != name \
            else f"{name}_{new}"
        steps.append(f"CREATE TRIGGER {qi(db)}.{qi(tname[:64])} {timing} {event} ON {dst} "
                     f"FOR EACH ROW {statement}")
    return steps


class DuplicateTableDialog(tk.Toplevel):
    """on_done(db, new_table) is called after the copy was made."""

    def __init__(self, master, connect_fn, db, table, on_done=None):
        super().__init__(master)
        self.title("Duplicate Table")
        self.resizable(False, True)
        self.transient(master)
        self.configure(bg=theme.c("win"))
        self.connect_fn, self.db, self.table, self.on_done = connect_fn, db, table, on_done
        self.columns, self.generated, self.triggers = [], set(), []
        self.col_vars = {}
        self._jobs = queue.Queue()
        self._busy = False

        frm = ttk.Frame(self, padding=(14, 12, 14, 10))
        frm.pack(fill="both", expand=True)

        head = ttk.Frame(frm)
        head.pack(fill="x")
        ttk.Label(head, image=icons.tk("folder_tables", 40)).pack(side="left", anchor="n",
                                                                   padx=(0, 12))
        right = ttk.Frame(head)
        right.pack(side="left", fill="x", expand=True)
        ttk.Label(right, text=f"Copy '{table}' to new table").pack(anchor="w")
        self.v_name = tk.StringVar(value=f"{table}_copy"[:64])
        self.e_name = ttk.Entry(right, textvariable=self.v_name, width=44)
        self.e_name.pack(fill="x", pady=(4, 0))

        opts = ttk.Frame(frm)
        opts.pack(fill="x", pady=(12, 0))
        self.v_all = tk.BooleanVar(value=True)
        self.v_indexes = tk.BooleanVar(value=True)
        self.v_triggers = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="With all fields", variable=self.v_all,
                        command=self._all_toggled).pack(side="left")
        ttk.Checkbutton(opts, text="With indexes", variable=self.v_indexes).pack(
            side="left", padx=(16, 0))
        self.cb_triggers = ttk.Checkbutton(opts, text="With triggers", variable=self.v_triggers)
        self.cb_triggers.pack(side="left", padx=(16, 0))

        mode = ttk.Frame(frm)
        mode.pack(fill="x", pady=(10, 0))
        self.v_data = tk.BooleanVar(value=True)
        ttk.Radiobutton(mode, text="Structure only", value=False, variable=self.v_data).pack(
            side="left")
        ttk.Radiobutton(mode, text="Structure and data", value=True, variable=self.v_data).pack(
            side="left", padx=(16, 0))

        # ----- field list -----
        box = tk.Frame(frm, bg=theme.c("border"), padx=1, pady=1)
        box.pack(fill="both", expand=True, pady=(10, 0))
        inner_bg = theme.c("tree_bg")
        self.canvas = tk.Canvas(box, bg=inner_bg, highlightthickness=0, bd=0, height=250,
                                width=420)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.fields = tk.Frame(self.canvas, bg=inner_bg)
        self.canvas.create_window(0, 0, window=self.fields, anchor="nw")
        self.fields.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        for w in (self.canvas, self.fields):
            w.bind("<MouseWheel>", self._wheel)
        ttk.Style(self).configure("Field.TCheckbutton", background=inner_bg,
                                  foreground=theme.c("tree_fg"))
        self.loading = tk.Label(self.fields, text="Loading fields...", bg=inner_bg,
                                fg=theme.c("muted"), font=("Segoe UI", 9))
        self.loading.pack(anchor="w", padx=8, pady=6)

        ttk.Separator(frm).pack(fill="x", pady=(10, 0))
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        self.status = ttk.Label(btns, text="", foreground=theme.c("muted"))
        self.status.pack(side="left")
        ttk.Button(btns, text="Cancel", width=11, command=self.destroy).pack(side="right")
        self.copy_btn = ttk.Button(btns, text="Copy", width=11, default="active",
                                   command=self.copy)
        self.copy_btn.pack(side="right", padx=(0, 8))
        self.copy_btn.state(["disabled"])
        self.bind("<Return>", lambda e: self.copy())
        self.bind("<Escape>", lambda e: self.destroy())

        self.update_idletasks()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - self.winfo_width()) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - self.winfo_height()) // 3)
        self.geometry(f"+{x}+{y}")
        self.e_name.focus_set()
        self.e_name.select_range(0, "end")
        self.grab_set()
        self._load()
        self._poll()

    # ----- background -----
    def _run(self, work, done):
        def target():
            try:
                res, err = work(), None
            except Exception as ex:
                res, err = None, ex
            self._jobs.put((done, res, err))
        threading.Thread(target=target, daemon=True).start()

    def _poll(self):
        try:
            while True:
                done, res, err = self._jobs.get_nowait()
                done(res, err)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            self.after(80, self._poll)
        except tk.TclError:
            pass

    def _load(self):
        db, table = self.db, self.table

        def work():
            conn = self.connect_fn()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT COLUMN_NAME, EXTRA FROM information_schema.COLUMNS "
                                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                                "ORDER BY ORDINAL_POSITION", (db, table))
                    cols = cur.fetchall()
                    cur.execute("SELECT TRIGGER_NAME, ACTION_TIMING, EVENT_MANIPULATION, "
                                "ACTION_STATEMENT FROM information_schema.TRIGGERS "
                                "WHERE EVENT_OBJECT_SCHEMA=%s AND EVENT_OBJECT_TABLE=%s "
                                "ORDER BY ACTION_TIMING, EVENT_MANIPULATION", (db, table))
                    trig = cur.fetchall()
            finally:
                conn.close()
            return cols, trig

        def done(res, err):
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            if err:
                self.loading.configure(text=f"Could not read the fields: {err}",
                                       fg=theme.c("err"))
                return
            cols, trig = res
            self.loading.destroy()
            self.columns = [c for c, _ in cols]
            self.generated = {c for c, extra in cols if "GENERATED" in (extra or "").upper()}
            self.triggers = list(trig)
            if not self.triggers:
                self.v_triggers.set(False)
                self.cb_triggers.configure(text="With triggers (none)")
                self.cb_triggers.state(["disabled"])
            else:
                self.cb_triggers.configure(text=f"With triggers ({len(self.triggers)})")
            for c in self.columns:
                v = tk.BooleanVar(value=True)
                cb = ttk.Checkbutton(self.fields, text=c, variable=v, style="Field.TCheckbutton",
                                     command=self._field_toggled)
                cb.pack(anchor="w", padx=8, pady=1)
                cb.bind("<MouseWheel>", self._wheel)
                self.col_vars[c] = v
            self.copy_btn.state(["!disabled"])
        self._run(work, done)

    # ----- events -----
    def _all_toggled(self):
        for v in self.col_vars.values():
            v.set(self.v_all.get())

    def _field_toggled(self):
        self.v_all.set(all(v.get() for v in self.col_vars.values()))

    def _wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120), "units")
        return "break"

    def selected(self):
        return [c for c in self.columns if self.col_vars[c].get()]

    def copy(self):
        if self._busy or not self.columns:
            return
        new = self.v_name.get().strip()
        problem = validate_name(new, self.table)
        if problem:
            messagebox.showwarning("Duplicate Table", problem, parent=self)
            self.e_name.focus_set()
            return
        try:
            steps = build_steps(self.db, self.table, new, self.columns, self.selected(),
                                self.generated, self.v_indexes.get(), self.v_data.get(),
                                self.triggers if self.v_triggers.get() else ())
        except ValueError as ex:
            messagebox.showwarning("Duplicate Table", str(ex), parent=self)
            return
        db = self.db
        self._busy = True
        self.copy_btn.state(["disabled"])
        self.status.configure(text="Copying..." if self.v_data.get() else "Creating...")

        def work():
            conn = self.connect_fn()
            created = False
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 FROM information_schema.TABLES "
                                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (db, new))
                    if cur.fetchone():
                        raise RuntimeError(f"A table named `{new}` already exists in `{db}`.")
                    try:
                        for i, sql in enumerate(steps):
                            cur.execute(sql)
                            created = True
                        conn.commit()
                    except Exception:
                        if created:  # undo the half-made copy
                            try:
                                cur.execute(f"DROP TABLE IF EXISTS {qi(db)}.{qi(new)}")
                            except Exception:
                                pass
                        raise
            finally:
                conn.close()

        def done(_, err):
            self._busy = False
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            self.copy_btn.state(["!disabled"])
            if err:
                self.status.configure(text="Not copied")
                args = getattr(err, "args", ())
                code = args[0] if len(args) > 1 else None
                msg = args[1] if len(args) > 1 else str(err)
                hint = ""
                if code == 1786:
                    hint = ("\n\nThis server does not allow CREATE TABLE ... SELECT. "
                            "Tick 'With indexes' and try again.")
                messagebox.showerror("Duplicate Table",
                                     (f"Error {code}: " if code else "") + f"{msg}{hint}\n\n"
                                     "Nothing was copied.", parent=self)
                return
            if self.on_done:
                self.on_done(db, new)
            self.destroy()
        self._run(work, done)
