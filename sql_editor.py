"""SQL code editor widget for Tkinter.

Features: syntax highlighting, line numbers, current-line highlight,
auto-indent, Tab / Shift+Tab indent, Ctrl+/ comment toggle, Ctrl+D duplicate
line, Ctrl+F find, keywords uppercased as you type (and Ctrl+Shift+U for a
selection or the whole query), Ctrl+wheel zoom,
autocomplete (keywords, functions, tables, columns) and "statement under
cursor" detection for running one query out of many.
"""
import re
import tkinter as tk
from tkinter import ttk

import theme

KEYWORDS = """
ADD ALL ALTER ANALYZE AND AS ASC AUTO_INCREMENT BEGIN BETWEEN BIGINT BINARY BLOB
BOTH BY CALL CASCADE CASE CHANGE CHAR CHARACTER CHECK COLLATE COLUMN COLUMNS
COMMIT CONSTRAINT CREATE CROSS DATABASE DATABASES DATE DATETIME DECIMAL DEFAULT
DELETE DESC DESCRIBE DISTINCT DIV DOUBLE DROP DUPLICATE ELSE ELSEIF END ENGINE
ENUM ESCAPE EXISTS EXPLAIN FALSE FLOAT FOR FOREIGN FROM FULL FULLTEXT FUNCTION
GRANT GROUP HAVING IF IGNORE IN INDEX INNER INSERT INT INTEGER INTERVAL INTO IS
JOIN JSON KEY KEYS KILL LEADING LEFT LIKE LIMIT LOCK LONGTEXT MEDIUMINT
MEDIUMTEXT MOD MODIFY NATURAL NOT NULL OFFSET ON OR ORDER OUTER PARTITION
PRIMARY PROCEDURE PROCESSLIST REFERENCES REGEXP RENAME REPLACE RESTRICT RETURN
REVOKE RIGHT ROLLBACK ROW ROWS SCHEMA SELECT SET SHOW SMALLINT STATUS TABLE
TABLES TEMPORARY TEXT THEN TIME TIMESTAMP TINYINT TINYTEXT TO TRAILING
TRANSACTION TRIGGER TRUE TRUNCATE UNION UNIQUE UNSIGNED UPDATE USE USING VALUES
VARCHAR VARIABLES VIEW WHEN WHERE WHILE WITH XOR
""".split()

FUNCTIONS = """
ABS ACOS ADDDATE ADDTIME AES_DECRYPT AES_ENCRYPT ANY_VALUE ASCII ASIN ATAN ATAN2 AVG
BENCHMARK BIN BIT_AND BIT_COUNT BIT_LENGTH BIT_OR BIT_XOR CAST CEIL CEILING CHAR_LENGTH
CHARACTER_LENGTH CHARSET COALESCE COLLATION COMPRESS CONCAT CONCAT_WS CONNECTION_ID CONV
CONVERT CONVERT_TZ COS COT COUNT CRC32 CUME_DIST CURDATE CURRENT_DATE CURRENT_TIME
CURRENT_TIMESTAMP CURRENT_USER CURTIME DATE DATE_ADD DATE_FORMAT DATE_SUB DATEDIFF DAY
DAYNAME DAYOFMONTH DAYOFWEEK DAYOFYEAR DEGREES DENSE_RANK ELT EXP EXPORT_SET EXTRACT FIELD
FIND_IN_SET FIRST_VALUE FLOOR FORMAT FOUND_ROWS FROM_BASE64 FROM_DAYS FROM_UNIXTIME
GET_FORMAT GET_LOCK GREATEST GROUP_CONCAT HEX HOUR IF IFNULL INET_ATON INET_NTOA INSTR
IS_FREE_LOCK ISNULL JSON_ARRAY JSON_ARRAYAGG JSON_CONTAINS JSON_CONTAINS_PATH JSON_EXTRACT
JSON_INSERT JSON_KEYS JSON_LENGTH JSON_MERGE_PATCH JSON_OBJECT JSON_OBJECTAGG JSON_QUOTE
JSON_REMOVE JSON_REPLACE JSON_SEARCH JSON_SET JSON_TYPE JSON_UNQUOTE JSON_VALID LAG LAST_DAY
LAST_INSERT_ID LAST_VALUE LCASE LEAD LEAST LEFT LENGTH LN LOCALTIME LOCALTIMESTAMP LOCATE LOG
LOG10 LOG2 LOWER LPAD LTRIM MAKEDATE MAKETIME MAX MD5 MICROSECOND MID MIN MINUTE MOD MONTH
MONTHNAME NOW NTH_VALUE NTILE NULLIF OCT OCTET_LENGTH ORD PERCENT_RANK PERIOD_ADD PERIOD_DIFF
PI POSITION POW POWER QUARTER QUOTE RADIANS RAND RANK REGEXP_INSTR REGEXP_LIKE REGEXP_REPLACE
REGEXP_SUBSTR RELEASE_LOCK REPEAT REPLACE REVERSE RIGHT ROUND ROW_COUNT ROW_NUMBER RPAD RTRIM
SEC_TO_TIME SECOND SESSION_USER SHA1 SHA2 SIGN SIN SLEEP SOUNDEX SPACE SQRT STD STDDEV
STR_TO_DATE STRCMP SUBDATE SUBSTR SUBSTRING SUBSTRING_INDEX SUBTIME SUM SYSDATE SYSTEM_USER
TAN TIME TIME_FORMAT TIME_TO_SEC TIMEDIFF TIMESTAMP TIMESTAMPADD TIMESTAMPDIFF TO_BASE64
TO_DAYS TO_SECONDS TRIM TRUNCATE UCASE UNCOMPRESS UNHEX UNIX_TIMESTAMP UPPER USER UTC_DATE
UTC_TIME UTC_TIMESTAMP UUID UUID_SHORT VAR_POP VAR_SAMP VARIANCE VERSION WEEK WEEKDAY
WEEKOFYEAR YEAR YEARWEEK
""".split()

AUTO_UPPER = True  # uppercase keywords while typing (Tools > Preferences)

_KW = set(KEYWORDS)
_FN = set(FUNCTIONS)

# One pass tokenizer: comments, strings, backtick names, numbers, words
TOKEN_RE = re.compile(
    r"(?P<comment>--[^\n]*|#[^\n]*|/\*.*?(?:\*/|$))"
    r"|(?P<string>'(?:[^'\\]|\\.|'')*'?|\"(?:[^\"\\]|\\.|\"\")*\"?)"
    r"|(?P<ident>`[^`]*`?)"
    r"|(?P<number>\b\d+(?:\.\d+)?\b)"
    r"|(?P<word>\b[A-Za-z_][A-Za-z0-9_]*\b)",
    re.S,
)

# ---------------- keyword capitalization ----------------
# Words uppercased wherever they appear as a word: MySQL's reserved words (they cannot be
# unquoted table/column names) plus a few clause words that are almost never names.
# Words often used as names (status, name, date, time, text, type, user, year, value...)
# are not here, so `select name, status from t` keeps them as written.
CASE_KEYWORDS = set("""
ACCESSIBLE ADD ALL ALTER ANALYZE AND AS ASC ASENSITIVE BEFORE BETWEEN BIGINT BINARY BLOB
BOTH BY CALL CASCADE CASE CHANGE CHAR CHARACTER CHECK COLLATE COLUMN CONDITION CONSTRAINT
CONTINUE CONVERT CREATE CROSS CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP CURRENT_USER CURSOR
DATABASE DATABASES DAY_HOUR DAY_MICROSECOND DAY_MINUTE DAY_SECOND DEC DECIMAL DECLARE DEFAULT
DELAYED DELETE DESC DESCRIBE DETERMINISTIC DISTINCT DISTINCTROW DIV DOUBLE DROP DUAL EACH
ELSE ELSEIF ENCLOSED ESCAPED EXCEPT EXISTS EXIT EXPLAIN FALSE FETCH FLOAT FOR FORCE FOREIGN
FROM FULLTEXT FUNCTION GENERATED GRANT GROUP HAVING HIGH_PRIORITY HOUR_MICROSECOND
HOUR_MINUTE HOUR_SECOND IF IGNORE IN INDEX INFILE INNER INOUT INSENSITIVE INSERT INT INTEGER
INTERSECT INTERVAL INTO IS ITERATE JOIN JSON_TABLE KEY KEYS KILL LATERAL LEADING LEAVE LEFT
LIKE LIMIT LINEAR LINES LOAD LOCALTIME LOCALTIMESTAMP LOCK LONGBLOB LONGTEXT LOOP
LOW_PRIORITY MATCH MAXVALUE MEDIUMBLOB MEDIUMINT MEDIUMTEXT MINUTE_MICROSECOND MINUTE_SECOND
MOD MODIFIES NATURAL NOT NO_WRITE_TO_BINLOG NULL NUMERIC OF ON OPTIMIZE OPTION OPTIONALLY OR
ORDER OUT OUTER OUTFILE OVER PARTITION PRECISION PRIMARY PROCEDURE PURGE RANGE READ READS
REAL RECURSIVE REFERENCES REGEXP RELEASE RENAME REPEAT REPLACE REQUIRE RESIGNAL RESTRICT
RETURN REVOKE RIGHT RLIKE SCHEMA SCHEMAS SECOND_MICROSECOND SELECT SENSITIVE SEPARATOR SET
SHOW SIGNAL SMALLINT SPATIAL SPECIFIC SQL SQLEXCEPTION SQLSTATE SQLWARNING SQL_BIG_RESULT
SQL_CALC_FOUND_ROWS SQL_SMALL_RESULT STARTING STORED STRAIGHT_JOIN TABLE TERMINATED THEN
TINYBLOB TINYINT TINYTEXT TO TRAILING TRIGGER TRUE UNDO UNION UNIQUE UNLOCK UNSIGNED UPDATE
USAGE USE USING UTC_DATE UTC_TIME UTC_TIMESTAMP VALUES VARBINARY VARCHAR VARYING VIRTUAL
WHEN WHERE WHILE WINDOW WITH WRITE XOR YEAR_MONTH ZEROFILL
AFTER AUTO_INCREMENT BEGIN CHARSET COLUMNS COMMIT DATETIME DUPLICATE ENGINE ENUM ESCAPE
END FULL OFFSET PROCESSLIST ROLLBACK START TABLES TEMPORARY TRANSACTION TRUNCATE VARIABLES
VIEW
""".split())
# Words that are uppercased only as a call, written directly before "(": count( date( year(
CASE_FUNCTIONS = set(FUNCTIONS) | CASE_KEYWORDS
# After these a table name follows: never uppercase it (table names can be case-sensitive)
_TABLE_CTX = {"FROM", "JOIN", "INTO", "UPDATE", "TABLE", "REFERENCES", "STRAIGHT_JOIN"}
_AFTER_TABLE_CTX_OK = {"IF", "NOT", "EXISTS", "IGNORE", "SELECT", "LATERAL", "DUAL",
                       "TABLE", "OUTFILE", "DUMPFILE"}


def keyword_case_edits(text, start=0, end=None):
    """[(offset, end_offset, UPPER)] for every keyword in text[start:end] that is not
    already uppercase. Skips strings, comments, `backtick names`, @variables, names after
    a dot (t.order), table names after FROM/JOIN/INTO/UPDATE/TABLE, and unfinished words
    at the very end of text (still being typed)."""
    end = len(text) if end is None else end
    edits, prev = [], None
    for m in TOKEN_RE.finditer(text):
        if m.start() >= end:
            break
        if m.lastgroup != "word":
            if m.lastgroup not in ("comment",):
                prev = None if m.lastgroup != "number" else prev
            continue
        word, a, b = m.group(), m.start(), m.end()
        up = word.upper()
        before = text[a - 1] if a else ""
        after = text[b] if b < len(text) else ""
        if b == len(text):          # word still being typed
            break
        call = after == "("
        is_kw = up in CASE_KEYWORDS or (call and up in CASE_FUNCTIONS)
        skip = ((before != "" and before in ".@$") or (after != "" and after in ".$") or
                (prev in _TABLE_CTX and up not in _AFTER_TABLE_CTX_OK))
        if a >= start and is_kw and not skip and word != up:
            edits.append((a, b, up))
        prev = up
    return edits


THEME = {
    "bg": "#ffffff", "fg": "#000000", "gutter_bg": "#ffffff", "gutter_fg": "#808080",
    "gutter_cur": "#333333", "insert": "#000000",
    "current_line": "#f5f9ff", "selection": "#cce4ff",
    "keyword": "#0000ff", "function": "#a000a0", "string": "#c41a16",
    "number": "#098658", "comment": "#008000", "ident": "#000000",
    "find": "#ffe066", "flash": "#e6f4ea",
}


def _load_theme():
    """Copy the current app theme (light/dark) into THEME."""
    try:
        import theme
    except Exception:
        return
    c = theme.c
    THEME.update({
        "bg": c("content"), "fg": c("content_fg"), "gutter_bg": c("gutter_bg"),
        "gutter_fg": c("gutter_fg"), "gutter_cur": c("gutter_cur"),
        "current_line": c("current_line"), "selection": c("selection"), "insert": c("insert"),
        "keyword": c("kw"), "function": c("func"), "string": c("str"), "number": c("num"),
        "comment": c("comment"), "ident": c("ident"), "find": c("find"), "flash": c("flash"),
    })


def split_statements(text):
    """Return [(start, end)] character spans of ';'-separated statements,
    ignoring ';' inside strings, comments and backticks."""
    spans, start, pos = [], 0, 0
    skip = re.compile(r"--[^\n]*|#[^\n]*|/\*.*?(?:\*/|$)|'(?:[^'\\]|\\.|'')*'?"
                      r"|\"(?:[^\"\\]|\\.|\"\")*\"?|`[^`]*`?|;", re.S)
    for m in skip.finditer(text):
        if m.group() == ";":
            spans.append((start, m.end()))
            start = m.end()
    spans.append((start, len(text)))
    return spans


class SQLEditor(ttk.Frame):
    def __init__(self, master, font_size=10, **kw):
        super().__init__(master, **kw)
        _load_theme()
        self.font_size = font_size
        self.tables = {}  # table name -> [columns]
        self._hl_job = None
        self._popup = None

        self.gutter = tk.Canvas(self, width=40, bg=THEME["gutter_bg"],
                                highlightthickness=0, bd=0)
        self.text = tk.Text(
            self, undo=True, wrap="none", bd=0, padx=6, pady=4, height=12,
            bg=THEME["bg"], fg=THEME["fg"], insertbackground=THEME["insert"],
            selectbackground=THEME["selection"], selectforeground=THEME["fg"],
            inactiveselectbackground=THEME["selection"], tabs=("1c",),
        )
        ysb = ttk.Scrollbar(self, orient="vertical", command=self._yview)
        xsb = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=lambda *a: (ysb.set(*a), self._draw_gutter()),
                            xscrollcommand=theme.autohide(xsb))
        self.gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        ysb.grid(row=0, column=2, sticky="ns")
        xsb.grid(row=1, column=1, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        self._find_bar = None
        self._apply_font()
        for tag in ("keyword", "function", "string", "number", "comment", "ident"):
            self.text.tag_configure(tag, foreground=THEME[tag])
        self.text.tag_configure("current_line", background=THEME["current_line"])
        self.text.tag_configure("find", background=THEME["find"])
        self.text.tag_configure("flash", background=THEME["flash"])
        self.text.tag_lower("current_line")
        self.text.tag_raise("sel")

        t = self.text
        t.bind("<<Modified>>", self._on_modified)
        t.bind("<KeyRelease>", self._on_key_release)
        t.bind("<ButtonRelease-1>", lambda e: (self._hide_popup(), self._update_cursor()))
        t.bind("<Configure>", self._on_resize)
        t.bind("<Return>", self._on_return)
        t.bind("<Tab>", self._on_tab)
        t.bind("<Shift-Tab>", self._on_shift_tab)
        t.bind("<ISO_Left_Tab>", self._on_shift_tab)
        t.bind("<Control-slash>", self._toggle_comment)
        t.bind("<Control-d>", self._duplicate_line)
        t.bind("<Control-a>", self._select_all)
        t.bind("<Control-f>", self.show_find)
        t.bind("<Control-U>", self.uppercase_keywords)  # Ctrl+Shift+U
        t.bind("<Control-space>", lambda e: (self._show_completions(force=True), "break")[1])
        t.bind("<Control-MouseWheel>", self._zoom)
        t.bind("<Up>", self._popup_nav)
        t.bind("<Down>", self._popup_nav)
        t.bind("<Escape>", lambda e: self._hide_popup())
        t.bind("<FocusOut>", lambda e: self.after(150, self._hide_if_unfocused))
        t.bind("<MouseWheel>", lambda e: self._hide_popup(), add="+")

    # ---------------- public API ----------------
    def get(self, *a):
        return self.text.get(*a)

    def insert(self, *a):
        self.text.insert(*a)
        self.highlight()

    def set_schema(self, tables):
        """tables: {table_name: [column, ...]} used for autocomplete."""
        self.tables = tables or {}

    def statement_to_run(self):
        """Selected text, else the statement under the cursor."""
        try:
            return self.text.get("sel.first", "sel.last")
        except tk.TclError:
            pass
        text = self.text.get("1.0", "end-1c")
        cursor = len(self.text.get("1.0", "insert"))
        spans = split_statements(text)
        chosen = None
        for s, e in spans:
            if s <= cursor <= e and text[s:e].strip(" \t\r\n;"):
                chosen = (s, e)
                break
        if chosen is None:  # cursor on blank space: take nearest statement before it
            before = [(s, e) for s, e in spans if e <= cursor and text[s:e].strip(" \t\r\n;")]
            chosen = before[-1] if before else None
        if chosen is None:
            return ""
        s, e = chosen
        self._flash(s, e)
        return text[s:e]

    # ---------------- font / zoom ----------------
    def _apply_font(self):
        self.font = ("Courier New", self.font_size)
        self.text.configure(font=self.font)
        self._draw_gutter()

    def _zoom(self, event):
        self.font_size = max(7, min(32, self.font_size + (1 if event.delta > 0 else -1)))
        self._apply_font()
        return "break"

    # ---------------- gutter ----------------
    def _yview(self, *a):
        self.text.yview(*a)
        self._draw_gutter()

    def _on_resize(self, e):
        """Line numbers: while resizing, redraw at most every 40 ms, only on a height change."""
        if e.height == getattr(self, "_height", None):
            return
        self._height = e.height
        if not getattr(self, "_resize_job", None):  # at most one redraw per 40 ms
            self._resize_job = self.after(40, self._resized)

    def _resized(self):
        self._resize_job = None
        self._draw_gutter()

    def _draw_gutter(self):
        g = self.gutter
        g.delete("all")
        last = int(self.text.index("end-1c").split(".")[0])
        width = 14 + 8 * len(str(last)) * self.font_size // 11
        if int(g["width"]) != width:
            g.configure(width=width)
        cur = self.text.index("insert").split(".")[0]
        idx = self.text.index("@0,0")
        while True:
            info = self.text.dlineinfo(idx)
            if info is None:
                break
            line = idx.split(".")[0]
            g.create_text(width - 6, info[1] + 4, anchor="ne", text=line,
                          font=("Courier New", self.font_size),
                          fill=THEME["gutter_cur"] if line == cur else THEME["gutter_fg"])
            nxt = self.text.index(f"{idx}+1line")
            if nxt == idx:
                break
            idx = nxt

    # ---------------- highlighting ----------------
    on_change = None  # callback after the text changed (used for the unsaved mark)

    def _on_modified(self, _=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            if self.on_change:
                self.on_change()
            if self._hl_job:
                self.after_cancel(self._hl_job)
            self._hl_job = self.after(120, self.highlight)

    def highlight(self):
        self._hl_job = None
        t = self.text
        content = t.get("1.0", "end-1c")
        for tag in ("keyword", "function", "string", "number", "comment", "ident"):
            t.tag_remove(tag, "1.0", "end")
        # Map char offsets to line.col quickly
        line_starts = [0]
        for m in re.finditer("\n", content):
            line_starts.append(m.end())

        def idx(off):
            lo, hi = 0, len(line_starts) - 1
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if line_starts[mid] <= off:
                    lo = mid
                else:
                    hi = mid - 1
            return f"{lo + 1}.{off - line_starts[lo]}"

        for m in TOKEN_RE.finditer(content):
            kind = m.lastgroup
            if kind == "word":
                w = m.group().upper()
                after = content[m.end():m.end() + 1]
                if w in _FN and after == "(":
                    kind = "function"
                elif w in _KW:
                    kind = "keyword"
                else:
                    continue
            t.tag_add(kind, idx(m.start()), idx(m.end()))
        self._update_cursor()

    def _update_cursor(self):
        self.text.tag_remove("current_line", "1.0", "end")
        self.text.tag_add("current_line", "insert linestart", "insert lineend+1c")
        self._draw_gutter()

    def _flash(self, start, end):
        a, b = f"1.0+{start}c", f"1.0+{end}c"
        self.text.tag_add("flash", a, b)
        self.after(600, lambda: self.text.tag_remove("flash", "1.0", "end"))

    # ---------------- editing helpers ----------------
    def _on_return(self, _):
        if self._popup:
            self._accept_completion()
            return "break"
        line = self.text.get("insert linestart", "insert")
        indent = re.match(r"[ \t]*", line).group()
        if line.rstrip().endswith("("):
            indent += "    "
        self.text.insert("insert", "\n" + indent)
        self.text.see("insert")
        self._update_cursor()
        return "break"

    def _selected_lines(self):
        try:
            first = int(self.text.index("sel.first").split(".")[0])
            last_idx = self.text.index("sel.last")
            last = int(last_idx.split(".")[0])
            if last_idx.endswith(".0") and last > first:
                last -= 1
            return first, last
        except tk.TclError:
            return None

    def _on_tab(self, _):
        if self._popup:
            self._accept_completion()
            return "break"
        rng = self._selected_lines()
        if rng and rng[0] != rng[1]:
            for ln in range(rng[0], rng[1] + 1):
                self.text.insert(f"{ln}.0", "    ")
        else:
            self.text.insert("insert", "    ")
        return "break"

    def _on_shift_tab(self, _):
        rng = self._selected_lines() or (int(self.text.index("insert").split(".")[0]),) * 2
        for ln in range(rng[0], rng[1] + 1):
            lead = re.match(r" {1,4}|\t", self.text.get(f"{ln}.0", f"{ln}.end"))
            if lead:
                self.text.delete(f"{ln}.0", f"{ln}.{lead.end()}")
        return "break"

    def _toggle_comment(self, _=None):
        rng = self._selected_lines() or (int(self.text.index("insert").split(".")[0]),) * 2
        lines = [self.text.get(f"{ln}.0", f"{ln}.end") for ln in range(rng[0], rng[1] + 1)]
        all_commented = all(l.lstrip().startswith("--") for l in lines if l.strip())
        self.text.edit_separator()
        for ln, l in zip(range(rng[0], rng[1] + 1), lines):
            if not l.strip():
                continue
            if all_commented:
                m = re.match(r"(\s*)-- ?", l)
                self.text.delete(f"{ln}.{len(m.group(1))}", f"{ln}.{m.end()}")
            else:
                self.text.insert(f"{ln}.0", "-- ")
        self.text.edit_separator()
        return "break"

    def _duplicate_line(self, _=None):
        line = self.text.get("insert linestart", "insert lineend")
        self.text.insert("insert lineend", "\n" + line)
        return "break"

    def _select_all(self, _=None):
        self.text.tag_add("sel", "1.0", "end-1c")
        self.text.mark_set("insert", "end-1c")
        return "break"

    def uppercase_keywords(self, _=None):
        """Ctrl+Shift+U: uppercase the keywords of the selection (or the whole query).
        Keeps the cursor, selection and scroll position."""
        t = self.text
        content = t.get("1.0", "end-1c")
        if t.tag_ranges("sel"):
            a = len(t.get("1.0", "sel.first"))
            b = len(t.get("1.0", "sel.last"))
        else:
            a, b = 0, len(content)
        self._apply_case(keyword_case_edits(content + "\n", a, b))
        return "break"

    def _apply_case(self, edits):
        """Replace words with their uppercase form (same length, so the cursor, the
        selection and the scroll position stay where they are)."""
        if not edits:
            return
        t = self.text
        y = t.yview()[0]
        cursor = t.index("insert")
        t.edit_separator()  # Ctrl+Z undoes the capitalization on its own
        for a, b, up in reversed(edits):
            i, j = f"1.0+{a}c", f"1.0+{b}c"
            tags = tuple(x for x in t.tag_names(i) if x == "sel")
            t.replace(i, j, up, tags)
        t.edit_separator()
        t.mark_set("insert", cursor)
        t.yview_moveto(y)

    def _auto_case(self):
        """While typing: uppercase finished keywords on the current and previous line."""
        if not AUTO_UPPER:
            return
        t = self.text
        prefix = t.get("1.0", "insert")
        line_start = len(t.get("1.0", "insert -1 lines linestart"))
        self._apply_case(keyword_case_edits(prefix, line_start))

    # ---------------- find ----------------
    def show_find(self, _=None):
        if self._find_bar:
            self._find_entry.focus_set()
            self._find_entry.select_range(0, "end")
            return "break"
        bar = ttk.Frame(self, padding=(4, 2))
        bar.grid(row=2, column=0, columnspan=3, sticky="ew")
        ttk.Label(bar, text="Find:").pack(side="left")
        self._find_entry = ttk.Entry(bar, width=30)
        self._find_entry.pack(side="left", padx=4)
        self._find_info = ttk.Label(bar, text="")
        ttk.Button(bar, text="Next", command=self._find_next).pack(side="left")
        ttk.Button(bar, text="✕", width=3, command=self._close_find).pack(side="right")
        self._find_info.pack(side="left", padx=8)
        self._find_entry.bind("<Return>", lambda e: self._find_next())
        self._find_entry.bind("<Escape>", lambda e: self._close_find())
        self._find_entry.bind("<KeyRelease>", lambda e: self._mark_all())
        try:
            self._find_entry.insert(0, self.text.get("sel.first", "sel.last"))
        except tk.TclError:
            pass
        self._find_bar = bar
        self._find_entry.focus_set()
        self._mark_all()
        return "break"

    def _mark_all(self):
        self.text.tag_remove("find", "1.0", "end")
        q = self._find_entry.get()
        count, start = 0, "1.0"
        while q:
            pos = self.text.search(q, start, "end", nocase=True)
            if not pos:
                break
            end = f"{pos}+{len(q)}c"
            self.text.tag_add("find", pos, end)
            start, count = end, count + 1
        self._find_info.config(text=f"{count} match(es)" if q else "")

    def _find_next(self):
        q = self._find_entry.get()
        if not q:
            return
        pos = self.text.search(q, "insert+1c", "end", nocase=True) or \
            self.text.search(q, "1.0", "end", nocase=True)
        if pos:
            end = f"{pos}+{len(q)}c"
            self.text.tag_remove("sel", "1.0", "end")
            self.text.tag_add("sel", pos, end)
            self.text.mark_set("insert", pos)
            self.text.see(pos)
            self._update_cursor()

    def _close_find(self):
        self.text.tag_remove("find", "1.0", "end")
        self._find_bar.destroy()
        self._find_bar = None
        self.text.focus_set()

    # ---------------- autocomplete ----------------
    def _on_key_release(self, event):
        self._update_cursor()
        if (event.char and not (event.char.isalnum() or event.char in "_$@`'\"") and
                event.char.isprintable()) or event.keysym in ("Return", "KP_Enter", "Tab"):
            self._auto_case()  # a word was finished (space, comma, bracket, Enter...)
        if event.keysym in ("Up", "Down", "Return", "Tab", "Escape", "Left", "Right",
                            "Home", "End", "Prior", "Next") or event.state & 0x4:
            if event.keysym in ("Left", "Right", "Home", "End"):
                self._hide_popup()
            return
        if event.char and (event.char.isalnum() or event.char in "_.") or \
                (event.keysym == "BackSpace" and self._popup):
            self._show_completions()
        else:
            self._hide_popup()

    def _current_word(self):
        before = self.text.get("insert linestart", "insert")
        m = re.search(r"([A-Za-z_][\w]*\.)?([\w]*)$", before)
        return (m.group(1) or "")[:-1], m.group(2)

    def _candidates(self, table, prefix):
        p = prefix.lower()
        if table:  # table.column
            cols = next((c for t, c in self.tables.items() if t.lower() == table.lower()), [])
            return [c for c in cols if c.lower().startswith(p)]
        words = list(self.tables) + sorted({c for cs in self.tables.values() for c in cs}) \
            + KEYWORDS + FUNCTIONS
        seen, out = set(), []
        for w in words:
            if w.lower().startswith(p) and w.lower() != p and w.lower() not in seen:
                seen.add(w.lower())
                out.append(w)
        return out[:50]

    def _show_completions(self, force=False):
        table, prefix = self._current_word()
        if not force and not table and len(prefix) < 2:
            self._hide_popup()
            return
        items = self._candidates(table, prefix)
        if not items:
            self._hide_popup()
            return
        bbox = self.text.bbox("insert")
        if not bbox:
            return
        x = self.text.winfo_rootx() + bbox[0]
        y = self.text.winfo_rooty() + bbox[1] + bbox[3] + 2
        if not self._popup:
            self._popup = tk.Toplevel(self)
            self._popup.wm_overrideredirect(True)
            self._popup.attributes("-topmost", True)
            self._list = tk.Listbox(self._popup, font=("Consolas", 10), height=8,
                                    activestyle="none", exportselection=False,
                                    selectbackground="#0078d7", selectforeground="white")
            self._list.pack(fill="both", expand=True)
            self._list.bind("<Double-Button-1>", lambda e: self._accept_completion())
            self._list.bind("<ButtonRelease-1>", lambda e: self.text.focus_set())
        self._list.delete(0, "end")
        for it in items:
            kind = "T" if it in self.tables else ("ƒ" if it in _FN else
                                                 ("K" if it in _KW else "c"))
            self._list.insert("end", f"{kind}  {it}")
        self._list.configure(height=min(8, len(items)),
                             width=max(20, max(len(i) for i in items) + 4))
        self._list.selection_clear(0, "end")
        self._list.selection_set(0)
        self._list.see(0)
        self._popup.geometry(f"+{x}+{y}")

    def _popup_nav(self, event):
        if not self._popup:
            return None
        cur = self._list.curselection()
        i = cur[0] if cur else 0
        i = max(0, min(self._list.size() - 1, i + (1 if event.keysym == "Down" else -1)))
        self._list.selection_clear(0, "end")
        self._list.selection_set(i)
        self._list.see(i)
        return "break"

    def _accept_completion(self):
        cur = self._list.curselection()
        if not cur:
            self._hide_popup()
            return
        word = self._list.get(cur[0]).split("  ", 1)[1]
        _, prefix = self._current_word()
        self.text.delete(f"insert-{len(prefix)}c", "insert")
        self.text.insert("insert", word)
        self._hide_popup()
        self.text.focus_set()

    def _hide_if_unfocused(self):
        try:
            f = self.focus_get()
        except (KeyError, tk.TclError):
            f = None
        if self._popup and f not in (self.text, getattr(self, "_list", None)):
            self._hide_popup()

    def _hide_popup(self):
        if self._popup:
            self._popup.destroy()
            self._popup = None
