"""Create Table window (right-click "Tables" in the database browser).

    Table Name [      ]      Engine        [default v]
    Database   [db   v]      Character Set [default v]
                             Collation     [default v]
    == 1 Columns | 2 Indexes | 3 Foreign Keys | 4 Check Constraint | 5 Advanced | 6 SQL Preview ==
    (+) (-) ^ v                                           [ ] Hide language options
    [ ] Column Name | Data Type | Length | Default | PK? | Not Null? | Unsigned? | ...
                                                                    [Save] [Revert]

build_create_sql(spec) turns the form into CREATE TABLE ...; Save runs it on a
new connection in a background thread.
"""
import queue
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

import icons
import theme
from ui_tabs import CODE_FONT, BlueTabStrip

DEFAULT = "[default]"
DATA_TYPES = [
    "INT", "TINYINT", "SMALLINT", "MEDIUMINT", "BIGINT", "DECIMAL", "FLOAT", "DOUBLE", "BIT",
    "BOOLEAN", "CHAR", "VARCHAR", "TINYTEXT", "TEXT", "MEDIUMTEXT", "LONGTEXT", "BINARY",
    "VARBINARY", "TINYBLOB", "BLOB", "MEDIUMBLOB", "LONGBLOB", "DATE", "DATETIME",
    "TIMESTAMP", "TIME", "YEAR", "ENUM", "SET", "JSON", "GEOMETRY", "POINT", "LINESTRING",
    "POLYGON",
]
DEFAULT_LENGTH = {"VARCHAR": "255", "CHAR": "10", "DECIMAL": "10,2", "VARBINARY": "255",
                  "BINARY": "10", "BIT": "1"}
NUMERIC = {"INT", "TINYINT", "SMALLINT", "MEDIUMINT", "BIGINT", "DECIMAL", "FLOAT", "DOUBLE",
           "BIT", "BOOLEAN", "YEAR"}
TEXTUAL = {"CHAR", "VARCHAR", "TINYTEXT", "TEXT", "MEDIUMTEXT", "LONGTEXT", "ENUM", "SET"}
RAW_DEFAULTS = {"NULL", "CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP()", "NOW()", "CURRENT_DATE",
                "CURRENT_DATE()", "CURRENT_TIME", "CURRENT_TIME()", "LOCALTIMESTAMP",
                "UUID()", "TRUE", "FALSE"}
INDEX_TYPES = ["INDEX", "UNIQUE", "FULLTEXT", "SPATIAL"]
FK_ACTIONS = ["", "RESTRICT", "CASCADE", "SET NULL", "NO ACTION"]
ROW_FORMATS = [DEFAULT, "DYNAMIC", "COMPACT", "REDUNDANT", "COMPRESSED", "FIXED"]

COLUMN_FIELDS = [  # key, title, kind, width (chars)
    ("name", "Column Name", "text", 20), ("type", "Data Type", "combo", 13),
    ("length", "Length", "text", 8), ("default", "Default", "text", 14),
    ("pk", "PK?", "check", 5), ("notnull", "Not Null?", "check", 8),
    ("unsigned", "Unsigned?", "check", 8), ("ai", "Auto Incr?", "check", 9),
    ("zerofill", "Zerofill?", "check", 8), ("charset", "Charset", "combo", 12),
    ("collation", "Collation", "combo", 20), ("onupdate", "On Update", "check", 9),
    ("comment", "Comment", "text", 24),
]
INDEX_FIELDS = [("name", "Index Name", "text", 22), ("columns", "Columns", "pick", 34),
                ("type", "Index Type", "combo", 12), ("comment", "Comment", "text", 28)]
FK_FIELDS = [("name", "Constraint Name", "text", 20), ("columns", "Columns", "pick", 20),
             ("ref_db", "Referenced Database", "combo", 16),
             ("ref_table", "Referenced Table", "combo", 18),
             ("ref_columns", "Referenced Columns", "pick", 20),
             ("on_update", "On Update", "combo", 11), ("on_delete", "On Delete", "combo", 11)]
CHECK_FIELDS = [("name", "Constraint Name", "text", 22), ("expr", "Check Expression", "text", 60)]


# ======================= SQL generation =======================
def qi(name):
    return "`" + str(name).replace("`", "``") + "`"


def qs(text):
    return "'" + str(text).replace("\\", "\\\\").replace("'", "''") + "'"


def _col_list(text):
    """'a, b(10)' -> '`a`, `b`(10)'  (a prefix length is kept)."""
    out = []
    for part in [p.strip() for p in str(text).split(",") if p.strip()]:
        m = re.fullmatch(r"`?([^`(]+?)`?\s*(\(\s*\d+\s*\))?\s*(ASC|DESC)?", part, re.I)
        if not m:
            raise ValueError(f"Invalid column list: {text}")
        out.append(qi(m.group(1).strip()) + (m.group(2) or "").replace(" ", "")
                   + (" " + m.group(3).upper() if m.group(3) else ""))
    if not out:
        raise ValueError("Column list is empty")
    return ", ".join(out)


def _default_sql(value, dtype):
    v = value.strip()
    up = v.upper()
    if up in RAW_DEFAULTS or v.startswith("(") or up.startswith("CURRENT_TIMESTAMP("):
        return v
    if dtype in NUMERIC and re.fullmatch(r"[-+]?\d+(\.\d+)?|b'[01]+'", v):
        return v
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v  # already quoted
    return qs(v)


def column_sql(c):
    dtype = c["type"].strip().upper() or "VARCHAR"
    if not re.fullmatch(r"[A-Z ]+", dtype):
        raise ValueError(f"Column {c['name']}: invalid data type '{c['type']}'")
    s = f"{qi(c['name'].strip())} {dtype}"
    length = c.get("length", "").strip()
    if length:
        if dtype in ("ENUM", "SET"):
            s += f"({length})"
        elif re.fullmatch(r"\d+(\s*,\s*\d+)?", length):
            s += "(" + length.replace(" ", "") + ")"
        else:
            raise ValueError(f"Column {c['name']}: length must be a number like 255 or 10,2")
    elif dtype in ("ENUM", "SET"):
        raise ValueError(f"Column {c['name']}: enter the values in Length, e.g. 'a','b'")
    if c.get("unsigned") and dtype in NUMERIC:
        s += " UNSIGNED"
    if c.get("zerofill") and dtype in NUMERIC:
        s += " ZEROFILL"
    cs = c.get("charset", "").strip()
    co = c.get("collation", "").strip()
    if dtype in TEXTUAL:
        if cs and cs != DEFAULT:
            s += f" CHARACTER SET {cs}"
        if co and co != DEFAULT:
            s += f" COLLATE {co}"
    if c.get("gen_expr"):  # computed column: keep its expression
        kind = "STORED" if c.get("gen_kind") == "STORED" else "VIRTUAL"
        s += f" GENERATED ALWAYS AS ({c['gen_expr']}) {kind}"
        if c.get("notnull") or c.get("pk"):
            s += " NOT NULL"
        if c.get("comment", "").strip():
            s += " COMMENT " + qs(c["comment"].strip())
        return s
    s += " NOT NULL" if (c.get("notnull") or c.get("pk")) else " NULL"
    default = c.get("default", "")
    if default.strip():
        s += " DEFAULT " + _default_sql(default, dtype)
    if c.get("ai"):
        s += " AUTO_INCREMENT"
    if c.get("onupdate"):
        s += " ON UPDATE CURRENT_TIMESTAMP"
    if c.get("comment", "").strip():
        s += " COMMENT " + qs(c["comment"].strip())
    return s


def index_sql(ix):
    kind = (ix.get("type") or "INDEX").upper()
    prefix = {"INDEX": "KEY", "UNIQUE": "UNIQUE KEY", "FULLTEXT": "FULLTEXT KEY",
              "SPATIAL": "SPATIAL KEY"}.get(kind, "KEY")
    nm = f" {qi(ix['name'].strip())}" if ix.get("name", "").strip() else ""
    s = f"{prefix}{nm} ({_col_list(ix['columns'])})"
    if ix.get("comment", "").strip():
        s += " COMMENT " + qs(ix["comment"].strip())
    return s


def fk_sql(fk, db):
    if not (fk.get("columns", "").strip() and fk.get("ref_table", "").strip()
            and fk.get("ref_columns", "").strip()):
        raise ValueError("Foreign key: fill in Columns, Referenced Table and "
                         "Referenced Columns.")
    nm = f"CONSTRAINT {qi(fk['name'].strip())} " if fk.get("name", "").strip() else ""
    ref_db = fk.get("ref_db", "").strip() or db  # default: the table's own database
    ref = qi(ref_db) + "." + qi(fk["ref_table"].strip())
    s = (f"{nm}FOREIGN KEY ({_col_list(fk['columns'])}) REFERENCES {ref} "
         f"({_col_list(fk['ref_columns'])})")
    if fk.get("on_delete", "").strip():
        s += f" ON DELETE {fk['on_delete'].strip().upper()}"
    if fk.get("on_update", "").strip():
        s += f" ON UPDATE {fk['on_update'].strip().upper()}"
    return s


def check_sql(ck):
    nm = f"CONSTRAINT {qi(ck['name'].strip())} " if ck.get("name", "").strip() else ""
    return f"{nm}CHECK ({ck['expr'].strip()})"


def _used_indexes(spec):
    return [ix for ix in spec.get("indexes", []) if ix.get("columns", "").strip()]


def _used_fks(spec):
    return [fk for fk in spec.get("fks", [])
            if fk.get("columns", "").strip() or fk.get("ref_table", "").strip()]


def _used_checks(spec):
    return [ck for ck in spec.get("checks", []) if ck.get("expr", "").strip()]


def _named_columns(spec):
    cols = [c for c in spec.get("columns", []) if c.get("name", "").strip()]
    if not cols:
        raise ValueError("Add at least one column (Column Name).")
    seen = set()
    for c in cols:
        key = c["name"].strip().lower()
        if key in seen:
            raise ValueError(f"Column name '{c['name'].strip()}' is used twice.")
        seen.add(key)
    return cols


def table_options(spec, before=None):
    """ENGINE=..., COMMENT=... ; with before: only the options that changed."""
    opts = []
    for key, label in (("engine", "ENGINE"), ("charset", "DEFAULT CHARSET"),
                       ("collation", "COLLATE"), ("row_format", "ROW_FORMAT")):
        v = spec.get(key, "").strip()
        if before is not None and v == before.get(key, "").strip():
            continue
        if v and v != DEFAULT:
            if not re.fullmatch(r"\w+", v):
                raise ValueError(f"Invalid {label}: {v}")
            opts.append(f"{label}={v}")
    ai = str(spec.get("auto_increment", "")).strip()
    if ai and (before is None or ai != str(before.get("auto_increment", "")).strip()):
        if not ai.isdigit():
            raise ValueError("Auto increment must be a whole number.")
        opts.append(f"AUTO_INCREMENT={ai}")
    comment = spec.get("comment", "").strip()
    if before is None:
        if comment:
            opts.append("COMMENT=" + qs(comment))
    elif comment != before.get("comment", "").strip():
        opts.append("COMMENT=" + qs(comment))
    return opts


def build_create_sql(spec):
    """spec: name, database, engine, charset, collation, columns, indexes, fks, checks,
    comment, auto_increment, row_format. Raises ValueError for invalid input."""
    name = spec.get("name", "").strip()
    if not name:
        raise ValueError("Enter a table name.")
    db = spec.get("database", "").strip()
    if not db:
        raise ValueError("Select a database.")
    cols = _named_columns(spec)
    lines = [column_sql(c) for c in cols]
    pk = [qi(c["name"].strip()) for c in cols if c.get("pk")]
    if pk:
        lines.append(f"PRIMARY KEY ({', '.join(pk)})")
    lines += [index_sql(ix) for ix in _used_indexes(spec)]
    lines += [fk_sql(fk, db) for fk in _used_fks(spec)]
    lines += [check_sql(ck) for ck in _used_checks(spec)]
    opts = table_options(spec)
    body = ",\n  ".join(lines)
    return (f"CREATE TABLE {qi(db)}.{qi(name)} (\n  {body}\n)"
            + ("\n" + " ".join(opts) if opts else "") + ";")


def _longest_ordered(names, rank):
    """Largest set of names that are already in their original relative order."""
    tails, links = [], []   # patience sorting: index of each run's tail, back-links
    for name in names:
        r = rank[name]
        lo, hi = 0, len(tails)
        while lo < hi:
            mid = (lo + hi) // 2
            if rank[names[tails[mid]]] < r:
                lo = mid + 1
            else:
                hi = mid
        i = len(links)
        links.append(tails[lo - 1] if lo else None)
        if lo == len(tails):
            tails.append(i)
        else:
            tails[lo] = i
    keep, k = set(), tails[-1] if tails else None
    while k is not None:
        keep.add(names[k])
        k = links[k]
    return keep


def build_alter_sql(before, after):
    """ALTER statements that turn table `before` (as loaded) into `after` (the form).
    Columns loaded from the server carry "_orig" (their original name).
    Returns a list of statements; empty when nothing changed."""
    db = before["database"]
    old_name = before["name"]
    new_name = after.get("name", "").strip()
    if not new_name:
        raise ValueError("Enter a table name.")
    t = f"{qi(db)}.{qi(old_name)}"
    cols = _named_columns(after)
    orig_cols = before["columns"]
    orig_by_name = {c["name"]: c for c in orig_cols}
    kept = {c.get("_orig") for c in cols if c.get("_orig") in orig_by_name}

    # ----- foreign keys / checks: drop first (separate statement) -----
    def keyed(items, fn):
        return {i["name"].strip(): fn(i) for i in items if i.get("name", "").strip()}
    fk_before = keyed(_used_fks(before), lambda f: fk_sql(f, db))
    fk_after_items = _used_fks(after)
    fk_after = {f.get("name", "").strip(): fk_sql(f, db) for f in fk_after_items}
    ck_before = keyed(_used_checks(before), check_sql)
    ck_after_items = _used_checks(after)
    ck_after = {c.get("name", "").strip(): check_sql(c) for c in ck_after_items}
    first = [f"DROP FOREIGN KEY {qi(n)}" for n, sql in fk_before.items()
             if fk_after.get(n) != sql]
    first += [f"DROP CHECK {qi(n)}" for n, sql in ck_before.items() if ck_after.get(n) != sql]

    # ----- main statement -----
    main = []
    ix_before = {i["name"].strip(): index_sql(i) for i in _used_indexes(before)
                 if i.get("name", "").strip()}
    ix_after_items = _used_indexes(after)
    ix_after = {i.get("name", "").strip(): index_sql(i) for i in ix_after_items}
    main += [f"DROP INDEX {qi(n)}" for n, sql in ix_before.items() if ix_after.get(n) != sql]
    main += [f"DROP COLUMN {qi(c['name'])}" for c in orig_cols if c["name"] not in kept]

    pk_before = [c["name"] for c in orig_cols if c.get("pk")]
    pk_after_orig = [c.get("_orig") for c in cols if c.get("pk")]
    pk_after = [c["name"].strip() for c in cols if c.get("pk")]
    pk_changed = pk_before != pk_after_orig
    if pk_changed and pk_before:
        main.append("DROP PRIMARY KEY")

    # columns that must move = those outside the longest run that kept its order
    survivors_orig = [c["name"] for c in orig_cols if c["name"] in kept]
    survivors_now = [c["_orig"] for c in cols if c.get("_orig") in kept]
    stay = _longest_ordered(survivors_now, {n: i for i, n in enumerate(survivors_orig)})
    prev = None
    for c in cols:
        pos = f" AFTER {qi(prev)}" if prev else " FIRST"
        orig = c.get("_orig")
        if orig in kept:
            changed = column_sql(c) != column_sql(orig_by_name[orig])
            moved = orig not in stay
            if changed or moved:
                main.append(f"CHANGE COLUMN {qi(orig)} {column_sql(c)}{pos if moved else ''}")
        else:
            main.append(f"ADD COLUMN {column_sql(c)}{pos}")
        prev = c["name"].strip()
    if pk_changed and pk_after:
        main.append(f"ADD PRIMARY KEY ({', '.join(qi(p) for p in pk_after)})")
    for ix in ix_after_items:
        n = ix.get("name", "").strip()
        if not n or ix_before.get(n) != index_sql(ix):
            main.append("ADD " + index_sql(ix))
    for ck in ck_after_items:
        n = ck.get("name", "").strip()
        if not n or ck_before.get(n) != check_sql(ck):
            main.append("ADD " + check_sql(ck))
    main += table_options(after, before)

    last = []
    for fk in fk_after_items:
        n = fk.get("name", "").strip()
        if not n or fk_before.get(n) != fk_sql(fk, db):
            last.append("ADD " + fk_sql(fk, db))

    out = []
    for part in (first, main, last):
        if part:
            out.append(f"ALTER TABLE {t}\n  " + ",\n  ".join(part) + ";")
    if new_name != old_name:
        out.append(f"RENAME TABLE {t} TO {qi(db)}.{qi(new_name)};")
    return out


def spec_from_server(db, table, tinfo, cols, stats, fks, checks):
    """Turn information_schema rows into the form's spec (see CreateTableDialog)."""
    engine, collation, auto_inc, comment = tinfo
    charset = collation.split("_", 1)[0] if collation else ""
    pk = [r[3] for r in sorted((r for r in stats if r[0] == "PRIMARY"), key=lambda r: r[2])]
    columns = []
    for (name, data_type, column_type, default, nullable, key, extra, cs, co, ccomment,
         gen) in cols:
        extra_l = (extra or "").lower()
        m = re.search(r"\((.*)\)", column_type or "")
        dflt = "" if default is None else str(default)
        if dflt and "default_generated" in extra_l and \
                not dflt.upper().startswith(("CURRENT_TIMESTAMP", "NOW(")):
            dflt = f"({dflt})"
        c = {"_orig": name, "name": name, "type": (data_type or "").upper(),
             "length": m.group(1) if m else "", "default": dflt,
             "pk": name in pk, "notnull": nullable == "NO",
             "unsigned": "unsigned" in (column_type or "").lower(),
             "ai": "auto_increment" in extra_l,
             "zerofill": "zerofill" in (column_type or "").lower(),
             "charset": cs or "", "collation": co or "",
             "onupdate": "on update current_timestamp" in extra_l,
             "comment": ccomment or ""}
        if gen:
            c["gen_expr"] = gen
            c["gen_kind"] = "STORED" if "stored" in extra_l else "VIRTUAL"
            c["default"] = ""
        columns.append(c)
    indexes = {}
    for name, non_unique, seq, col, sub_part, itype, icomment in sorted(
            stats, key=lambda r: (r[0], r[2])):
        if name == "PRIMARY":
            continue
        ix = indexes.setdefault(name, {
            "name": name, "parts": [], "comment": icomment or "",
            "type": "FULLTEXT" if itype == "FULLTEXT" else "SPATIAL" if itype == "SPATIAL"
            else "UNIQUE" if str(non_unique) == "0" else "INDEX"})
        ix["parts"].append(col + (f"({sub_part})" if sub_part else ""))
    fk_map = {}
    for cname, col, ref_db, ref_table, ref_col, upd, dele in fks:
        f = fk_map.setdefault(cname, {"name": cname, "cols": [], "refs": [], "ref_db": ref_db,
                                      "ref_table": ref_table, "on_update": upd or "",
                                      "on_delete": dele or ""})
        f["cols"].append(col)
        f["refs"].append(ref_col)
    return {
        "name": table, "database": db, "engine": engine or DEFAULT,
        "charset": charset or DEFAULT, "collation": collation or DEFAULT,
        "comment": comment or "", "auto_increment": "" if auto_inc is None else str(auto_inc),
        "row_format": DEFAULT, "columns": columns,
        "indexes": [{"name": i["name"], "columns": ", ".join(i["parts"]), "type": i["type"],
                     "comment": i["comment"]} for i in indexes.values()],
        "fks": [{"name": f["name"], "columns": ", ".join(f["cols"]), "ref_db": f["ref_db"],
                 "ref_table": f["ref_table"], "ref_columns": ", ".join(f["refs"]),
                 "on_update": f["on_update"], "on_delete": f["on_delete"]}
                for f in fk_map.values()],
        "checks": [{"name": n, "expr": e} for n, e in checks],
    }


def load_table_spec(conn, db, table):
    """Read a table's current structure from information_schema."""
    with conn.cursor() as cur:
        cur.execute("SELECT ENGINE, TABLE_COLLATION, AUTO_INCREMENT, TABLE_COMMENT "
                    "FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
                    (db, table))
        tinfo = cur.fetchone()
        if not tinfo:
            raise RuntimeError(f"Table {db}.{table} was not found.")
        cur.execute("SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, COLUMN_DEFAULT, IS_NULLABLE, "
                    "COLUMN_KEY, EXTRA, CHARACTER_SET_NAME, COLLATION_NAME, COLUMN_COMMENT, "
                    "GENERATION_EXPRESSION FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                    (db, table))
        cols = cur.fetchall()
        cur.execute("SELECT INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME, SUB_PART, "
                    "INDEX_TYPE, INDEX_COMMENT FROM information_schema.STATISTICS "
                    "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (db, table))
        stats = cur.fetchall()
        cur.execute("SELECT k.CONSTRAINT_NAME, k.COLUMN_NAME, k.REFERENCED_TABLE_SCHEMA, "
                    "k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME, r.UPDATE_RULE, "
                    "r.DELETE_RULE FROM information_schema.KEY_COLUMN_USAGE k "
                    "JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
                    "ON r.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA "
                    "AND r.CONSTRAINT_NAME = k.CONSTRAINT_NAME AND r.TABLE_NAME = k.TABLE_NAME "
                    "WHERE k.TABLE_SCHEMA=%s AND k.TABLE_NAME=%s "
                    "AND k.REFERENCED_TABLE_NAME IS NOT NULL "
                    "ORDER BY k.CONSTRAINT_NAME, k.ORDINAL_POSITION", (db, table))
        fks = cur.fetchall()
        try:  # MySQL 8.0.16+ / MariaDB 10.2+ only
            cur.execute("SELECT c.CONSTRAINT_NAME, c.CHECK_CLAUSE "
                        "FROM information_schema.CHECK_CONSTRAINTS c "
                        "JOIN information_schema.TABLE_CONSTRAINTS t "
                        "ON t.CONSTRAINT_SCHEMA = c.CONSTRAINT_SCHEMA "
                        "AND t.CONSTRAINT_NAME = c.CONSTRAINT_NAME "
                        "WHERE t.TABLE_SCHEMA=%s AND t.TABLE_NAME=%s "
                        "AND t.CONSTRAINT_TYPE='CHECK'", (db, table))
            checks = cur.fetchall()
        except Exception:
            checks = []
    return spec_from_server(db, table, tinfo, cols, stats, fks, checks)


# ======================= autocomplete for combo cells =======================
class ComboAutocomplete:
    """Type in a combobox cell: a list under it shows the matching values.
    Up/Down move, Enter/Tab pick, Esc closes, click picks."""
    NAV = {"Up", "Down", "Return", "KP_Enter", "Tab", "Escape", "Left", "Right", "Home",
           "End", "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Prior",
           "Next"}

    def __init__(self, combo, source, on_pick=None):
        self.combo, self.source, self.on_pick = combo, source, on_pick
        self.popup = self.listbox = None
        combo.bind("<KeyRelease>", self._typed, add="+")
        combo.bind("<Down>", lambda e: self._step(1), add="+")
        combo.bind("<Up>", lambda e: self._step(-1), add="+")
        combo.bind("<Return>", self._enter, add="+")
        combo.bind("<KP_Enter>", self._enter, add="+")
        combo.bind("<Tab>", self._tab, add="+")
        combo.bind("<Escape>", self._escape, add="+")
        combo.bind("<FocusOut>", lambda e: combo.after(150, self._maybe_close), add="+")
        combo.bind("<Destroy>", lambda e: self.close(), add="+")

    @staticmethod
    def matches(values, text):
        t = text.strip().lower()
        if not t:
            return list(values)
        starts = [v for v in values if v.lower().startswith(t)]
        contains = [v for v in values if t in v.lower() and v not in starts]
        return starts + contains

    # ----- popup -----
    def _typed(self, e):
        if e.keysym in self.NAV:
            return
        found = self.matches(self.source(), self.combo.get())
        if not found:
            self.close()
            return
        self._show(found)

    def _show(self, items):
        if not self.popup:
            self.popup = tk.Toplevel(self.combo)
            self.popup.wm_overrideredirect(True)
            self.popup.attributes("-topmost", True)
            frame = tk.Frame(self.popup, bg=theme.c("border"), padx=1, pady=1)
            frame.pack(fill="both", expand=True)
            self.listbox = tk.Listbox(
                frame, font=CODE_FONT, bd=0, highlightthickness=0, activestyle="none",
                bg=theme.c("content"), fg=theme.c("content_fg"),
                selectbackground=theme.c("sel_bg"), selectforeground=theme.c("sel_fg"),
                exportselection=False)
            sb = ttk.Scrollbar(frame, orient="vertical", command=self.listbox.yview)
            self.listbox.configure(yscrollcommand=sb.set)
            self.listbox.pack(side="left", fill="both", expand=True)
            self.sb = sb
            self.listbox.bind("<ButtonRelease-1>", lambda e: self._pick())
            self.listbox.bind("<Motion>", self._hover)
        lb = self.listbox
        lb.delete(0, "end")
        for v in items:
            lb.insert("end", v)
        rows = min(8, len(items))
        lb.configure(height=rows)
        if len(items) > rows:
            self.sb.pack(side="right", fill="y")
        else:
            self.sb.pack_forget()
        lb.selection_clear(0, "end")
        lb.selection_set(0)
        lb.see(0)
        c = self.combo
        self.popup.update_idletasks()
        w = max(c.winfo_width(), 140)
        h = self.popup.winfo_reqheight()
        x, y = c.winfo_rootx(), c.winfo_rooty() + c.winfo_height()
        if y + h > c.winfo_screenheight():
            y = c.winfo_rooty() - h  # not enough room below: open above the cell
        self.popup.geometry(f"{w}x{h}+{x}+{y}")
        self.popup.deiconify()

    def close(self):
        if self.popup:
            try:
                self.popup.destroy()
            except tk.TclError:
                pass
        self.popup = self.listbox = None

    def _maybe_close(self):
        try:
            if self.combo.focus_get() is not self.combo:
                self.close()
        except (tk.TclError, KeyError):
            self.close()

    # ----- keys -----
    def _step(self, d):
        if not self.popup:
            found = self.matches(self.source(), self.combo.get())
            if found:
                self._show(found)
            return "break"
        lb = self.listbox
        cur = lb.curselection()
        i = max(0, min(lb.size() - 1, (cur[0] if cur else -1) + d))
        lb.selection_clear(0, "end")
        lb.selection_set(i)
        lb.see(i)
        return "break"

    def _hover(self, e):
        i = self.listbox.nearest(e.y)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(i)

    def _pick(self):
        if not self.listbox:
            return
        cur = self.listbox.curselection()
        if cur:
            value = self.listbox.get(cur[0])
            self.combo.set(value)
            self.combo.icursor("end")
            self.combo.selection_clear()
            if self.on_pick:
                self.on_pick(value)
        self.close()
        self.combo.focus_set()

    def _enter(self, e):
        if self.popup:
            self._pick()
            return "break"

    def _tab(self, e):
        if self.popup:
            self._pick()  # pick, then let Tab move on to the next cell

    def _escape(self, e):
        if self.popup:
            self.close()
            return "break"


# ======================= editable grid =======================
# same metrics as the query result table (data_grid.py)
GRID_FONT = ("Courier New", 9)
GRID_ROW_H, GRID_HDR_H, GRID_CHK_W = 18, 20, 26


class EditGrid(ttk.Frame):
    """Rows of entry / combobox / checkbox cells with a select box per row."""

    def __init__(self, master, fields, rows=6, on_change=None, combo_values=None):
        super().__init__(master)
        self.fields = fields
        self.on_change = on_change
        self.combo_values = combo_values or {}   # key -> list or callable(row) -> list
        self.pickers = {}                        # key -> fn(row): "pick" cells open a window
        self.rows = []                           # [{"sel": var, key: var, "_w": {key: widget}}]
        self.current = None                      # focused row index
        self.hidden = set()
        self._loading = False                    # no auto-added rows while filling

        line = theme.c("grid_line")
        self.canvas = tk.Canvas(self, bg=theme.c("content"), highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        hsb = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.inner = tk.Frame(self.canvas, bg=line)
        self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.inner.bind("<MouseWheel>", self._wheel)

        hdr_bg, hdr_fg = theme.c("hdr_bg"), theme.c("hdr_fg")
        self.headers = {}
        self.all_var = tk.BooleanVar()
        st = ttk.Style(self)
        st.configure("Cell.TCheckbutton", background=theme.c("content"), padding=0)
        st.configure("Hdr.TCheckbutton", background=hdr_bg, padding=0)
        st.configure("Cell.TCombobox", padding=(2, 0), arrowsize=11)
        corner = tk.Frame(self.inner, bg=hdr_bg, width=GRID_CHK_W - 1, height=GRID_HDR_H - 1)
        corner.grid(row=0, column=0, sticky="nsew", padx=(0, 1), pady=(0, 1))
        ttk.Checkbutton(corner, variable=self.all_var, command=self._check_all,
                        style="Hdr.TCheckbutton").place(relx=0.5, rely=0.5, anchor="center")
        self._font = tkfont.Font(family=GRID_FONT[0], size=GRID_FONT[1])
        self.col_w = {}
        for i, (key, title, kind, width) in enumerate(fields, start=1):
            self.col_w[key] = max(self._cell_width(kind, width),
                                  self._font.measure(title) + 8)  # header fits
            h = tk.Frame(self.inner, bg=hdr_bg, height=GRID_HDR_H - 1, width=self.col_w[key])
            tk.Label(h, text=title, bg=hdr_bg, fg=hdr_fg, font=GRID_FONT, anchor="w",
                     padx=3, pady=0).place(x=0, y=0, relwidth=1, relheight=1)
            h.grid(row=0, column=i, sticky="nsew", padx=(0, 1), pady=(0, 1))
            self.headers[key] = h
        for _ in range(rows):
            self.add_row(focus=False)

    def _cell_width(self, kind, width):
        """Pixel width of a column: `width` characters, like the old entry widths."""
        if kind == "check":
            return max(self._font.measure("0") * width, 30)
        extra = 20 if kind == "combo" else 8   # drop-down arrow / cell padding
        return self._font.measure("0") * width + extra

    def _holder(self, r, i, key, bg):
        """Fixed-height cell (one result-table row) holding the widget."""
        h = tk.Frame(self.inner, bg=bg, height=GRID_ROW_H - 1,
                     width=GRID_CHK_W - 1 if i == 0 else self.col_w[key])
        h.grid(row=r + 1, column=i, sticky="nsew", padx=(0, 1), pady=(0, 1))
        h.bind("<MouseWheel>", self._wheel)
        return h

    # ----- rows -----
    def add_row(self, values=None, focus=True):
        r = len(self.rows)
        row = {"sel": tk.BooleanVar(), "_w": {}, "_extra": {}}
        bg, fg = theme.c("content"), theme.c("content_fg")
        row["_h"] = {}
        hc = self._holder(r, 0, "sel", bg)
        cb = ttk.Checkbutton(hc, variable=row["sel"], style="Cell.TCheckbutton")
        cb.place(relx=0.5, rely=0.5, anchor="center")
        row["_w"]["sel"] = cb
        row["_h"]["sel"] = hc
        for i, (key, title, kind, width) in enumerate(self.fields, start=1):
            hold = self._holder(r, i, key, bg)
            if kind == "check":
                var = tk.BooleanVar()
                w = hold
                ttk.Checkbutton(w, variable=var, style="Cell.TCheckbutton",
                                command=lambda k=key, rr=row: self._changed(rr, k)).place(
                    relx=0.5, rely=0.5, anchor="center")
            else:
                var = tk.StringVar()
                if kind == "combo":
                    w = ttk.Combobox(hold, textvariable=var, width=width,
                                     font=GRID_FONT, style="Cell.TCombobox",
                                     postcommand=lambda k=key, rr=row: self._fill_combo(rr, k))
                    w.bind("<<ComboboxSelected>>", lambda e, k=key, rr=row: self._changed(rr, k))
                    ComboAutocomplete(w, lambda k=key, rr=row: self._values_for(rr, k),
                                      on_pick=lambda v, k=key, rr=row: self._changed(rr, k))
                elif kind == "pick":  # click opens a window (e.g. the Columns picker)
                    w = tk.Entry(hold, textvariable=var, width=width, font=GRID_FONT,
                                 bd=0, bg=bg, fg=fg, readonlybackground=bg, state="readonly",
                                 highlightthickness=0, cursor="hand2")
                    for seq in ("<ButtonRelease-1>", "<Return>", "<space>", "<F2>"):
                        w.bind(seq, lambda e, k=key, rr=row: self._open_picker(rr, k))
                else:
                    w = tk.Entry(hold, textvariable=var, width=width, font=GRID_FONT,
                                 bd=0, bg=bg, fg=fg, insertbackground=fg,
                                 highlightthickness=0)
                var.trace_add("write", lambda *a, k=key, rr=row: self._changed(rr, k, typed=True))
            if w is not hold:
                w.place(x=0, y=0, relwidth=1, relheight=1)
            if key in self.hidden:
                hold.grid_remove()
            row["_h"][key] = hold
            w.bind("<FocusIn>", lambda e, rr=row: self._focus_row(rr), add="+")
            if kind in ("text", "pick"):  # focused cell: the result table's cell colour
                w.bind("<FocusIn>", lambda e, ww=w: self._paint(ww, theme.c("cell_sel")),
                       add="+")
                w.bind("<FocusOut>", lambda e, ww=w, rr=row: self._paint(
                    ww, theme.c("row_sel") if self._is_current(rr) else theme.c("content")),
                    add="+")
            w.bind("<MouseWheel>", self._wheel, add="+")
            row[key] = var
            row["_w"][key] = w
        self.rows.append(row)
        if values:
            self.set_values(row, values)
        if focus:
            self._focus_row(row)
            first = row["_w"][self.fields[0][0]]
            first.focus_set()
            self.after_idle(lambda: self.canvas.yview_moveto(1.0))
        return row

    def remove_rows(self):
        """Remove the checked rows (or the current row when none is checked)."""
        doomed = [r for r in self.rows if r["sel"].get()]
        if not doomed and self.current is not None and self.current < len(self.rows):
            doomed = [self.rows[self.current]]
        if not doomed:
            return
        keep = [self.get_values(r) for r in self.rows if r not in doomed]
        self._rebuild(keep)
        self.all_var.set(False)
        self.current = None
        self._notify()

    def move(self, step):
        i = self.current
        if i is None or not 0 <= i + step < len(self.rows):
            return
        a, b = self.get_values(self.rows[i]), self.get_values(self.rows[i + step])
        self.set_values(self.rows[i], b)
        self.set_values(self.rows[i + step], a)
        self._focus_row(self.rows[i + step])
        self.rows[i + step]["_w"][self.fields[0][0]].focus_set()
        self._notify()

    def _rebuild(self, values):
        for r in self.rows:
            for w in r["_h"].values():
                w.destroy()
        self.rows = []
        self._loading = True
        try:
            for v in values:
                self.add_row(v, focus=False)
        finally:
            self._loading = False
        while len(self.rows) < 6:
            self.add_row(focus=False)

    def clear(self):
        self._rebuild([])

    # ----- values -----
    def get_values(self, row):
        out = {k: row[k].get() for k, *_ in self.fields}
        out.update(row["_extra"])  # hidden values, e.g. the column's original name
        return out

    def set_values(self, row, values):
        keys = [k for k, *_ in self.fields]  # in column order (charset before collation)
        was_loading, self._loading = self._loading, True  # no auto-fill rules while filling
        try:
            for k in keys:
                if k in values:
                    row[k].set(values[k])
        finally:
            self._loading = was_loading
        row["_extra"] = {k: v for k, v in values.items() if k not in keys}

    def load(self, values):
        """Replace all rows with these values."""
        self._rebuild(values)

    def values(self):
        return [self.get_values(r) for r in self.rows]

    # ----- columns -----
    def show_field(self, key, show):
        if show:
            self.hidden.discard(key)
        else:
            self.hidden.add(key)
        widgets = [self.headers[key]] + [r["_h"][key] for r in self.rows]
        for w in widgets:
            w.grid() if show else w.grid_remove()

    # ----- events -----
    def _values_for(self, row, key):
        src = self.combo_values.get(key, [])
        return [v for v in (src(row) if callable(src) else src) if v]

    def _fill_combo(self, row, key):
        row["_w"][key]["values"] = self._values_for(row, key)

    def _focus_row(self, row):
        if row not in self.rows:
            return
        self.current = self.rows.index(row)
        sel_bg, bg = theme.c("row_sel"), theme.c("content")
        for r in self.rows:
            color = sel_bg if r is row else bg
            for k, kind in ((k, kind) for k, _, kind, _ in self.fields):
                w = r["_w"][k]
                r["_h"][k].configure(bg=color)
                if kind in ("text", "pick"):
                    self._paint(w, theme.c("cell_sel") if w is self._focused() else color)

    @staticmethod
    def _paint(w, color):
        try:
            w.configure(bg=color, readonlybackground=color)
        except tk.TclError:
            pass

    def _focused(self):
        try:
            return self.focus_get()
        except (KeyError, tk.TclError):  # focus in a drop-down list
            return None

    def _is_current(self, row):
        return self.current is not None and self.current < len(self.rows) \
            and self.rows[self.current] is row

    def _open_picker(self, row, key):
        fn = self.pickers.get(key)
        if fn and row in self.rows:
            self._focus_row(row)
            fn(row)
        return "break"

    def _changed(self, row, key, typed=False):
        if row not in self.rows:
            return
        cb = getattr(self, "on_cell_change", None)
        if cb and not self._loading:
            cb(row, key)
        # typing in the last row adds a fresh empty row
        if typed and not self._loading and row is self.rows[-1] \
                and row[self.fields[0][0]].get().strip():
            self.add_row(focus=False)
        self._notify()

    def _notify(self):
        if self.on_change:
            self.on_change()

    def _check_all(self):
        for r in self.rows:
            r["sel"].set(self.all_var.get())

    def _wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120), "units")
        return "break"


# ======================= dialog =======================
class CreateTableDialog(tk.Toplevel):
    """on_created(db, table) is called after the table was created."""

    def __init__(self, master, profile, connect_fn, databases, database, on_created=None,
                 alter_table=None, ref_databases=None):
        super().__init__(master)
        self.alter_table = alter_table   # None = create a new table
        self.before = None               # loaded structure (alter mode)
        self.title(f"Alter Table - {database}.{alter_table}" if alter_table else "Create Table")
        self.geometry("1180x660")
        self.minsize(820, 480)
        self.transient(master)
        self.configure(bg=theme.c("win"))
        self.profile, self.connect_fn, self.on_created = profile, connect_fn, on_created
        self.collations = {}          # charset -> [collations]
        # foreign key lists, loaded from the server when needed
        # Referenced Database drop-down: only the databases this connection has open
        self.ref_dbs = list(ref_databases or databases)
        if database and database not in self.ref_dbs:
            self.ref_dbs.insert(0, database)
        self.ref_tables = {}                 # db -> [tables]
        self.ref_cols = {}                   # (db, table) -> [(name, type, length, is_pk)]
        self._ref_loading = set()
        self._jobs = queue.Queue()
        self._busy = False

        top = ttk.Frame(self, padding=(8, 6, 8, 4))
        top.pack(fill="x")
        self.v_name = tk.StringVar()
        self.v_db = tk.StringVar(value=database or (databases[0] if databases else ""))
        self.v_engine = tk.StringVar(value=DEFAULT)
        self.v_charset = tk.StringVar(value=DEFAULT)
        self.v_collation = tk.StringVar(value=DEFAULT)
        ttk.Label(top, text="Table Name").grid(row=0, column=0, sticky="w")
        self.e_name = ttk.Entry(top, textvariable=self.v_name, width=30)
        self.e_name.grid(row=0, column=1, sticky="w", padx=(10, 40), pady=3)
        ttk.Label(top, text="Database").grid(row=1, column=0, sticky="w")
        self.c_db = ttk.Combobox(top, textvariable=self.v_db, values=databases, width=28,
                                 state="readonly")
        self.c_db.grid(row=1, column=1, sticky="w", padx=(10, 40), pady=3)
        if alter_table:
            self.c_db.state(["disabled"])  # a table is altered in its own database
        self.c_engine = self._combo(top, "Engine", self.v_engine, 0)
        self.c_charset = self._combo(top, "Character Set", self.v_charset, 1)
        self.c_collation = self._combo(top, "Collation", self.v_collation, 2)
        self.c_collation.configure(postcommand=lambda: self.c_collation.configure(
            values=[DEFAULT] + self._collations_for(self.v_charset.get())))
        self.c_charset.bind("<<ComboboxSelected>>", lambda e: (self.v_collation.set(DEFAULT),
                                                               self._preview()))

        # ----- buttons (packed first so they always stay visible) -----
        btns = ttk.Frame(self, padding=(8, 6))
        btns.pack(fill="x", side="bottom")

        # ----- tabs -----
        body = tk.Frame(self, bg=theme.c("strip"), padx=1, pady=1)
        body.pack(fill="both", expand=True, padx=8)
        self.strip = BlueTabStrip(body, on_select=self._show_tab)
        self.strip.pack(fill="x")
        self.pages_holder = tk.Frame(body, bg=theme.c("win"))
        self.pages_holder.pack(fill="both", expand=True)
        self.pages_holder.rowconfigure(0, weight=1)
        self.pages_holder.columnconfigure(0, weight=1)
        self.pages = {}
        col_vals = {"type": DATA_TYPES, "charset": lambda r: [DEFAULT] + sorted(self.collations),
                    "collation": lambda r: [DEFAULT] + self._collations_for(r["charset"].get())}
        self.g_cols = self._grid_page("columns", "1 Columns", "result", COLUMN_FIELDS, col_vals,
                                      lang_toggle=True)
        self.g_cols.on_cell_change = self._column_changed
        self.g_idx = self._grid_page("indexes", "2 Indexes", "table", INDEX_FIELDS,
                                     {"type": INDEX_TYPES})
        self.g_fk = self._grid_page("fks", "3 Foreign Keys", "key", FK_FIELDS,
                                    {"on_update": FK_ACTIONS, "on_delete": FK_ACTIONS,
                                     "ref_db": lambda r: self.ref_dbs,
                                     "ref_table": self._ref_tables_for})
        self.g_fk.pickers["ref_columns"] = self._pick_ref_columns
        self.g_fk.on_cell_change = self._fk_changed
        for g in (self.g_idx, self.g_fk):  # Columns cell: pick from the table's columns
            g.pickers["columns"] = lambda row, g=g: self._pick_columns(g, row)
        self.g_ck = self._grid_page("checks", "4 Check Constraint", "index", CHECK_FIELDS, {})
        self._advanced_page()
        self._preview_page()
        self._show_tab("columns")

        self.status = ttk.Label(btns, text="", foreground=theme.c("muted"))
        self.status.pack(side="left")
        ttk.Button(btns, text="Revert", underline=0, width=10, command=self.revert).pack(
            side="right")
        self.save_btn = ttk.Button(btns, text="Save", underline=0, width=10, command=self.save)
        self.save_btn.pack(side="right", padx=(0, 6))
        ttk.Button(btns, text="Close", width=10, command=self.destroy).pack(
            side="right", padx=(0, 18))
        self.bind("<Control-s>", lambda e: self.save())
        self.bind("<Alt-s>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        for v in (self.v_name, self.v_db, self.v_engine, self.v_collation):
            v.trace_add("write", lambda *a: self._preview())

        self.update_idletasks()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - self.winfo_width()) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - self.winfo_height()) // 3)
        self.geometry(f"+{x}+{y}")
        self.e_name.focus_set()
        self._load_server_lists()
        if database:
            self._load_ref_tables(database)  # most foreign keys point into the same database
        if alter_table:
            self.save_btn.state(["disabled"])
            self.status.configure(text=f"Loading structure of {alter_table}...")
            self._load_structure()
        self._poll()

    # ----- layout helpers -----
    @staticmethod
    def _combo(parent, label, var, row):
        ttk.Label(parent, text=label).grid(row=row, column=2, sticky="w")
        c = ttk.Combobox(parent, textvariable=var, values=[DEFAULT], width=30)
        c.grid(row=row, column=3, sticky="w", padx=(10, 0), pady=3)
        return c

    def _page(self, key, title, icon):
        page = ttk.Frame(self.pages_holder)
        page.grid(row=0, column=0, sticky="nsew")
        self.pages[key] = page
        self.strip.add(key, title, icon=icon, select=False)
        return page

    def _pick_columns(self, grid, row):
        cols = [(c["name"].strip(), c.get("type", ""), c.get("length", ""))
                for c in self.g_cols.values() if c.get("name", "").strip()]
        if not cols:
            messagebox.showinfo("Columns", "Add the table's columns in 1 Columns first.",
                                parent=self)
            return
        dlg = ColumnPickerDialog(self, cols, row["columns"].get(),
                                 title="Columns" if grid is self.g_idx else "Columns (this table)")
        self.wait_window(dlg)
        if dlg.result is not None:
            row["columns"].set(dlg.result)

    # ----- foreign key lists (Referenced Database / Table / Columns) -----
    def _ref_db(self, row):
        return row["ref_db"].get().strip() or self.v_db.get().strip()

    def _ref_tables_for(self, row):
        db = self._ref_db(row)
        if not db:
            return []
        tables = self.ref_tables.get(db)
        if tables is None:
            self._load_ref_tables(db)
            return ["(loading...)"]
        own = self.v_name.get().strip()
        if own and db == self.v_db.get().strip() and own not in tables:
            tables = [own] + tables  # a table may reference itself
        return tables

    def _fk_changed(self, row, key):
        if key == "ref_db" and row["ref_db"].get().strip() in self.ref_dbs:
            self._load_ref_tables(row["ref_db"].get().strip())
        if key == "ref_table" and row["ref_table"].get() == "(loading...)":
            row["ref_table"].set("")

    def _load_ref_tables(self, db):
        if db in self.ref_tables or ("t", db) in self._ref_loading:
            return
        self._ref_loading.add(("t", db))

        def work():
            conn = self.connect_fn()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT TABLE_NAME FROM information_schema.TABLES "
                                "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE' "
                                "ORDER BY TABLE_NAME", (db,))
                    return [r[0] for r in cur.fetchall()]
            finally:
                conn.close()

        def done(tables, err):
            self._ref_loading.discard(("t", db))
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            self.ref_tables[db] = [] if err else tables
            for r in self.g_fk.rows:  # refresh open drop-downs of that database
                if self._ref_db(r) == db:
                    r["_w"]["ref_table"].configure(values=self._ref_tables_for(r))
        self._run(work, done)

    def _pick_ref_columns(self, row):
        db, table = self._ref_db(row), row["ref_table"].get().strip()
        if not table or table == "(loading...)":
            messagebox.showinfo("Referenced Columns", "Choose the Referenced Table first.",
                                parent=self)
            return
        if db == self.v_db.get().strip() and table == self.v_name.get().strip():
            cols = [(c["name"].strip(), c.get("type", ""), c.get("length", ""), bool(c.get("pk")))
                    for c in self.g_cols.values() if c.get("name", "").strip()]
            return self._open_ref_picker(row, cols, table)
        if (db, table) in self.ref_cols:
            return self._open_ref_picker(row, self.ref_cols[(db, table)], table)
        if ("c", db, table) in self._ref_loading:
            return
        self._ref_loading.add(("c", db, table))
        self.status.configure(text=f"Loading columns of {db}.{table}...")

        def work():
            conn = self.connect_fn()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, COLUMN_KEY "
                                "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s "
                                "AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (db, table))
                    out = []
                    for name, dtype, ctype, key in cur.fetchall():
                        m = re.search(r"\((.*)\)", ctype or "")
                        out.append((name, (dtype or "").upper(), m.group(1) if m else "",
                                    key == "PRI"))
                    return out
            finally:
                conn.close()

        def done(cols, err):
            self._ref_loading.discard(("c", db, table))
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            self.status.configure(text="")
            if err or not cols:
                messagebox.showwarning("Referenced Columns",
                                       f"Could not read the columns of {db}.{table}."
                                       + (f"\n\n{err}" if err else ""), parent=self)
                return
            self.ref_cols[(db, table)] = cols
            self._open_ref_picker(row, cols, table)
        self._run(work, done)

    def _open_ref_picker(self, row, cols, table):
        if not cols:
            messagebox.showinfo("Referenced Columns", f"{table} has no columns yet.",
                                parent=self)
            return
        current = row["ref_columns"].get()
        if not current.strip():  # usually the referenced table's primary key
            current = ", ".join(n for n, _, _, pk in cols if pk)
        dlg = ColumnPickerDialog(self, [(n, t, l) for n, t, l, _ in cols], current,
                                 title=f"Referenced Columns - {table}")
        self.wait_window(dlg)
        if dlg.result is not None:
            row["ref_columns"].set(dlg.result)

    def _grid_page(self, key, title, icon, fields, combos, lang_toggle=False):
        page = self._page(key, title, icon)
        bar = ttk.Frame(page, padding=(4, 3))
        bar.pack(fill="x")
        grid = EditGrid(page, fields, combo_values=combos, on_change=self._preview)
        for img, tip, cmd in ((icons.tk("add_row", 16), "Add row", lambda: grid.add_row()),
                              (icons.tk("remove_row", 16), "Remove checked / current row",
                               grid.remove_rows),
                              (icons.tk("up", 16), "Move up", lambda: grid.move(-1)),
                              (icons.tk("down", 16), "Move down", lambda: grid.move(1))):
            b = ttk.Button(bar, image=img, style="Toolbutton", command=cmd)
            b.pack(side="left", padx=1)
            _tip(b, tip)
        if lang_toggle:
            v = tk.BooleanVar()
            ttk.Checkbutton(bar, text="Hide language options", variable=v, command=lambda: [
                grid.show_field(k, not v.get()) for k in ("charset", "collation")]).pack(
                side="right")
        grid.pack(fill="both", expand=True)
        return grid

    def _advanced_page(self):
        page = self._page("advanced", "5 Advanced", "settings")
        frm = ttk.Frame(page, padding=10)
        frm.pack(fill="both", expand=True)
        self.v_comment = tk.StringVar()
        self.v_ai = tk.StringVar()
        self.v_rowfmt = tk.StringVar(value=DEFAULT)
        ttk.Label(frm, text="Comment").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=self.v_comment, width=60).grid(row=0, column=1, sticky="w",
                                                                  padx=10)
        ttk.Label(frm, text="Auto Increment").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=self.v_ai, width=14).grid(row=1, column=1, sticky="w",
                                                             padx=10)
        ttk.Label(frm, text="Row Format").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(frm, textvariable=self.v_rowfmt, values=ROW_FORMATS, width=16,
                     state="readonly").grid(row=2, column=1, sticky="w", padx=10)
        for v in (self.v_comment, self.v_ai, self.v_rowfmt):
            v.trace_add("write", lambda *a: self._preview())

    def _preview_page(self):
        page = self._page("preview", "6 SQL Preview", "query")
        self.preview = tk.Text(page, font=CODE_FONT, wrap="none", bd=0, padx=8, pady=6,
                               bg=theme.c("content"), fg=theme.c("content_fg"),
                               highlightthickness=0, state="disabled")
        sb = ttk.Scrollbar(page, orient="vertical", command=self.preview.yview)
        self.preview.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.preview.pack(fill="both", expand=True)
        self.preview.tag_configure("error", foreground=theme.c("msg_err"))

    def _show_tab(self, key):
        self.strip.select(key)
        self.pages[key].tkraise()
        if key == "preview":
            self._preview()

    # ----- form -> SQL -----
    def spec(self):
        return {"name": self.v_name.get(), "database": self.v_db.get(),
                "engine": self.v_engine.get(), "charset": self.v_charset.get(),
                "collation": self.v_collation.get(), "columns": self.g_cols.values(),
                "indexes": self.g_idx.values(), "fks": self.g_fk.values(),
                "checks": self.g_ck.values(), "comment": self.v_comment.get(),
                "auto_increment": self.v_ai.get(), "row_format": self.v_rowfmt.get()}

    def build_sql(self):
        """Statements Save will run (CREATE TABLE, or ALTER TABLE ... in alter mode)."""
        if self.alter_table:
            if self.before is None:
                raise ValueError("The table structure is still loading.")
            return build_alter_sql(self.before, self.spec())
        return [build_create_sql(self.spec())]

    def _preview(self):
        if not hasattr(self, "preview") or self.strip.current != "preview":
            return
        try:
            stmts = self.build_sql()
            text, tag = ("\n\n".join(stmts) if stmts else "-- No changes"), ()
        except ValueError as ex:
            text, tag = f"-- {ex}", ("error",)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text, tag)
        self.preview.configure(state="disabled")

    def _column_changed(self, row, key):
        if key == "type":
            t = row["type"].get().strip().upper()
            if t in DEFAULT_LENGTH and not row["length"].get().strip():
                row["length"].set(DEFAULT_LENGTH[t])
        elif key == "pk" and row["pk"].get():
            row["notnull"].set(True)
        elif key == "ai" and row["ai"].get():
            row["notnull"].set(True)
            if not any(r["pk"].get() for r in self.g_cols.rows):
                row["pk"].set(True)
        elif key == "charset":
            row["collation"].set("")

    def _collations_for(self, charset):
        if charset and charset != DEFAULT:
            return self.collations.get(charset, [])
        return sorted({c for v in self.collations.values() for c in v})

    # ----- background work -----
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
        if self.winfo_exists():
            self.after(80, self._poll)

    def _load_server_lists(self):
        def work():
            conn = self.connect_fn()
            try:
                with conn.cursor() as cur:
                    cur.execute("SHOW ENGINES")
                    engines = [r[0] for r in cur.fetchall()
                               if str(r[1]).upper() in ("YES", "DEFAULT")]
                    cur.execute("SELECT COLLATION_NAME, CHARACTER_SET_NAME "
                                "FROM information_schema.COLLATIONS ORDER BY 1")
                    colls = cur.fetchall()
            finally:
                conn.close()
            return engines, colls

        def done(res, err):
            if err or not self.winfo_exists():
                return
            engines, colls = res
            self.collations = {}
            for co, cs in colls:
                self.collations.setdefault(cs, []).append(co)
            self.c_engine.configure(values=[DEFAULT] + sorted(engines))
            self.c_charset.configure(values=[DEFAULT] + sorted(self.collations))
        self._run(work, done)

    # ----- alter mode -----
    def _load_structure(self):
        db, table = self.v_db.get(), self.alter_table

        def work():
            conn = self.connect_fn()
            try:
                return load_table_spec(conn, db, table)
            finally:
                conn.close()

        def done(spec, err):
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            if err:
                self.status.configure(text="Could not load the table")
                messagebox.showerror("Alter Table", f"Could not read {db}.{table}:\n\n{err}",
                                     parent=self)
                return
            self._apply_spec(spec)
            self.before = self.spec()          # exactly what the form shows now
            self.before["name"], self.before["database"] = table, db
            self.status.configure(text="")
            self.save_btn.state(["!disabled"])
        self._run(work, done)

    def _apply_spec(self, spec):
        self.v_name.set(spec["name"])
        for var, key in ((self.v_engine, "engine"), (self.v_charset, "charset"),
                         (self.v_collation, "collation"), (self.v_rowfmt, "row_format")):
            var.set(spec.get(key) or DEFAULT)
        self.v_comment.set(spec.get("comment", ""))
        self.v_ai.set(spec.get("auto_increment", ""))
        self.g_cols.load(spec["columns"])
        self.g_idx.load(spec["indexes"])
        self.g_fk.load(spec["fks"])
        self.g_ck.load(spec["checks"])
        self._preview()

    # ----- buttons -----
    def save(self):
        if self._busy:
            return
        title = "Alter Table" if self.alter_table else "Create Table"
        try:
            stmts = self.build_sql()
        except ValueError as ex:
            messagebox.showwarning(title, str(ex), parent=self)
            return
        if not stmts:
            messagebox.showinfo(title, "Nothing was changed.", parent=self)
            return
        sql = "\n\n".join(stmts)
        db, name = self.v_db.get().strip(), self.v_name.get().strip()
        self._busy = True
        self.save_btn.state(["disabled"])
        self.status.configure(text="Altering table..." if self.alter_table else
                              "Creating table...")
        done_count = []

        def work():
            conn = self.connect_fn()
            try:
                with conn.cursor() as cur:
                    for st in stmts:
                        cur.execute(st)
                        done_count.append(st)
            finally:
                conn.close()

        def done(_, err):
            self._busy = False
            if not self.winfo_exists():
                return
            self.save_btn.state(["!disabled"])
            if err:
                self.status.configure(text="Error - table not changed" if self.alter_table
                                      else "Error - table not created")
                msg = err.args[1] if len(getattr(err, "args", ())) > 1 else str(err)
                code = err.args[0] if getattr(err, "args", None) else ""
                partly = ""
                if self.alter_table and done_count:  # earlier statements were applied
                    partly = (f"\n\n{len(done_count)} of {len(stmts)} statement(s) were "
                              "already applied. Reopen Alter Table to see the current "
                              "structure.")
                messagebox.showerror(title, f"Error {code}: {msg}{partly}\n\n{sql}",
                                     parent=self)
                if partly and self.on_created:
                    self.on_created(db, self.alter_table)
                return
            if self.on_created:
                self.on_created(db, name)
            verb = "altered" if self.alter_table else "created"
            self.status.configure(text=f"Table {db}.{name} {verb}")
            messagebox.showinfo(title, f"Table `{name}` {verb} in `{db}`.", parent=self)
            self.destroy()
        self._run(work, done)

    def revert(self):
        if not messagebox.askyesno("Revert", "Undo all changes in this window?", parent=self):
            return
        if self.alter_table:
            if self.before is not None:
                self._apply_spec(self.before)
            return
        self.v_name.set("")
        for v in (self.v_engine, self.v_charset, self.v_collation, self.v_rowfmt):
            v.set(DEFAULT)
        self.v_comment.set("")
        self.v_ai.set("")
        for g in (self.g_cols, self.g_idx, self.g_fk, self.g_ck):
            g.clear()
        self._show_tab("columns")
        self.e_name.focus_set()


def _tip(widget, text):
    win = {}

    def show(_):
        if win:
            return
        t = tk.Toplevel(widget)
        t.wm_overrideredirect(True)
        t.geometry(f"+{widget.winfo_rootx() + 4}+{widget.winfo_rooty() + widget.winfo_height() + 4}")
        tk.Label(t, text=text, bg="#ffffe1", fg="#000000", relief="solid", bd=1,
                 font=("Segoe UI", 9), padx=4).pack()
        win["t"] = t

    def hide(_):
        if win:
            win.pop("t").destroy()
    widget.bind("<Enter>", show, add="+")
    widget.bind("<Leave>", hide, add="+")


# ======================= Columns picker =======================
_PART_RE = re.compile(r"^\s*`?(?P<name>[^`(]+?)`?\s*(?P<rest>(\(\s*\d+\s*\))?\s*(ASC|DESC)?)\s*$",
                      re.I)


def parse_column_list(text):
    """'a, `b`(20) DESC' -> [("a", ""), ("b", "(20) DESC")]: name and what follows it."""
    out = []
    for part in (text or "").split(","):
        m = _PART_RE.match(part)
        if m and m.group("name").strip():
            rest = re.sub(r"\s+", " ", m.group("rest").strip())
            out.append((m.group("name").strip(), (" " + rest if rest.upper() in ("ASC", "DESC")
                                                  else rest)))
    return out


class ColumnPickerDialog(tk.Toplevel):
    """Tick the columns for an index / foreign key; Up/Down set their order.
    result: 'a, b(20), c DESC' after OK, None after Cancel."""

    def __init__(self, master, columns, current="", title="Columns"):
        super().__init__(master)
        self.withdraw()
        self.title(title)
        self.transient(master)
        self.configure(bg=theme.c("win"))
        self.minsize(420, 360)
        self.result = None
        info = {n.lower(): (n, t, l) for n, t, l in columns}
        chosen = [(info[n.lower()][0], rest) for n, rest in parse_column_list(current)
                  if n.lower() in info]
        self.suffix = {n: rest for n, rest in chosen}  # keep prefix length / DESC
        picked = [n for n, _ in chosen]
        order = picked + [n for n, _, _ in columns if n not in picked]
        self.order = order
        self.info = info

        frm = ttk.Frame(self, padding=(8, 6, 8, 8))
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Select the required column(s). Use the up/down buttons to "
                  "reorder.").pack(anchor="w")
        # same table as the query result panel; row order = column order (no sorting)
        from data_grid import DataGrid
        self.grid = DataGrid(frm, toolbar=False, sortable=False, on_menu=lambda e: None,
                             on_state=self._update)
        self.grid.pack(fill="both", expand=True, pady=(6, 8))
        self.grid.set_result(["Column", "Data Type", "Length"], self._rows())
        self.grid.checked = {i for i, n in enumerate(order) if n in picked}
        c = self.grid.canvas
        c.bind("<Alt-Up>", lambda e: (self.move(-1), "break")[1])
        c.bind("<Alt-Down>", lambda e: (self.move(1), "break")[1])
        c.bind("<Return>", lambda e: (self.ok(), "break")[1])

        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        self.up_btn = ttk.Button(btns, text="Up", underline=0, width=8,
                                 command=lambda: self.move(-1))
        self.up_btn.pack(side="left")
        self.down_btn = ttk.Button(btns, text="Down", underline=0, width=8,
                                   command=lambda: self.move(1))
        self.down_btn.pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Cancel", width=10, command=self.destroy).pack(side="right")
        ttk.Button(btns, text="OK", underline=0, width=10, command=self.ok).pack(
            side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Alt-u>", lambda e: self.move(-1))
        self.bind("<Alt-d>", lambda e: self.move(1))
        self.bind("<Alt-o>", lambda e: self.ok())

        self.update_idletasks()
        w, h = max(self.winfo_reqwidth(), 470), max(self.winfo_reqheight(), 480)
        x = master.winfo_rootx() + max((master.winfo_width() - w) // 2, 0)
        y = master.winfo_rooty() + max((master.winfo_height() - h) // 3, 0)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.grab_set()
        self.grid.canvas.focus_set()
        self.grid.redraw()

    def _rows(self):
        return [(n, (self.info[n.lower()][1] or "").lower(), self.info[n.lower()][2] or "")
                for n in self.order]

    def _flip(self, name, value=None):
        """Tick / untick a column by name."""
        i = self.order.index(name)
        on = (i not in self.grid.checked) if value is None else value
        (self.grid.checked.add if on else self.grid.checked.discard)(i)
        self.grid.redraw()

    def select(self, name):
        """Make a column the selected row (the one Up/Down move)."""
        g = self.grid
        g.sel = (g.view.index(self.order.index(name)), g.sel[1] if g.sel else 0)
        g.redraw()

    def checked_names(self):
        return [n for i, n in enumerate(self.order) if i in self.grid.checked]

    def move(self, step):
        g = self.grid
        i = g.selected_raw()
        j = None if i is None else i + step
        if j is None or not 0 <= j < len(self.order):
            return
        o = self.order
        o[i], o[j] = o[j], o[i]
        swap = {i: j, j: i}
        g.checked = {swap.get(k, k) for k in g.checked}
        g.rows = self._rows()
        g._rebuild_view()
        g.sel = (j, g.sel[1])
        g._ensure_visible(j, g.sel[1])
        g.redraw()

    def _update(self):
        if not hasattr(self, "down_btn"):
            return
        i = self.grid.selected_raw()
        i = -1 if i is None else i
        self.up_btn.state(["!disabled"] if i > 0 else ["disabled"])
        self.down_btn.state(["!disabled"] if 0 <= i < len(self.order) - 1 else ["disabled"])

    def ok(self):
        names = self.checked_names()
        self.result = ", ".join(n + self.suffix.get(n, "") for n in names)
        self.destroy()
