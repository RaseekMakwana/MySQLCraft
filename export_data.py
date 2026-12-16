"""Export Data window (right-click the result grid > Export Data...).

Formats: CSV, JSON, HTML, XML (MySQL's --xml layout), Excel (.xlsx, written directly,
no extra package), SQL (INSERT statements).
Rows: all rows in the grid (as filtered/sorted), the checked rows, or the selected row.
The writers are plain functions: write_<fmt>(path, columns, rows, opts).
"""
import csv
import datetime as dt
import decimal
import html
import json
import os
import queue
import re
import threading
import tkinter as tk
import zipfile
from tkinter import filedialog, messagebox, ttk
from xml.sax.saxutils import escape as xml_escape, quoteattr

import theme

FORMATS = [("csv", "CSV", ".csv"), ("json", "JSON", ".json"), ("html", "HTML", ".html"),
           ("xml", "XML", ".xml"), ("xlsx", "Excel", ".xlsx"), ("sql", "SQL", ".sql")]
EXT = {k: e for k, _, e in FORMATS}
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
NUMBER = (int, float, decimal.Decimal)


# ======================= value helpers =======================
def as_text(v, null="NULL"):
    if v is None:
        return null
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, float):
        return repr(v)
    return str(v)


def _xml_text(v):
    return xml_escape(_BAD_XML.sub("", as_text(v, "")))


def sql_literal(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, NUMBER):
        return repr(v) if isinstance(v, float) else str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        return "0x" + b.hex() if b else "''"
    s = str(v)
    for a, b in (("\\", "\\\\"), ("'", "\\'"), ("\n", "\\n"), ("\r", "\\r"),
                 ("\x00", "\\0"), ("\x1a", "\\Z")):
        s = s.replace(a, b)
    return f"'{s}'"


def sql_ident(name):
    return "`" + str(name).replace("`", "``") + "`"


def json_value(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, decimal.Decimal):
        f = float(v)
        return int(v) if v == v.to_integral_value() and abs(v) < 2 ** 53 else \
            (f if decimal.Decimal(repr(f)) == v else str(v))
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    return str(v)


# ======================= writers =======================
def write_csv(path, columns, rows, opts):
    delim = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}[
        opts.get("delimiter", "comma")]
    quoting = csv.QUOTE_ALL if opts.get("quote_all") else csv.QUOTE_MINIMAL
    null = opts.get("null", "")
    enc = "utf-8-sig" if opts.get("bom", True) else "utf-8"
    with open(path, "w", encoding=enc, newline="") as f:
        w = csv.writer(f, delimiter=delim, quoting=quoting, lineterminator="\r\n")
        if opts.get("header", True):
            w.writerow(columns)
        for r in rows:
            w.writerow([as_text(v, null) for v in r])


def write_json(path, columns, rows, opts):
    data = [{c: json_value(v) for c, v in zip(columns, r)} for r in rows]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2 if opts.get("pretty", True) else None)
        f.write("\n")


def write_xml(path, columns, rows, opts):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        f.write('<resultset statement=%s xmlns:xsi="http://www.w3.org/2001/'
                'XMLSchema-instance">\n' % quoteattr(_BAD_XML.sub("", opts.get("title", ""))))
        for r in rows:
            f.write("  <row>\n")
            for c, v in zip(columns, r):
                name = quoteattr(_BAD_XML.sub("", str(c)))
                if v is None:
                    f.write(f'    <field name={name} xsi:nil="true" />\n')
                else:
                    f.write(f"    <field name={name}>{_xml_text(v)}</field>\n")
            f.write("  </row>\n")
        f.write("</resultset>\n")


def write_html(path, columns, rows, opts):
    title = html.escape(opts.get("title") or "Export")
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
           f"<title>{title}</title>", "<style>",
           "body{font-family:Segoe UI,Arial,sans-serif;font-size:13px;margin:20px;color:#222}",
           "h1{font-size:18px;font-weight:600;margin:0 0 4px}",
           ".meta{color:#777;margin-bottom:12px}",
           "table{border-collapse:collapse}",
           "th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top}",
           "th{background:#4b6eaf;color:#fff;font-weight:600;position:sticky;top:0}",
           "tr:nth-child(even) td{background:#f4f6fa}",
           "td.n{text-align:right}td.null{color:#999;font-style:italic}",
           "</style></head><body>",
           f"<h1>{title}</h1>",
           f'<div class="meta">{len(rows):,} row(s) &middot; exported '
           f'{dt.datetime.now():%Y-%m-%d %H:%M} from MySQLCraft</div>',
           "<table><thead><tr>" + "".join(f"<th>{html.escape(str(c))}</th>" for c in columns)
           + "</tr></thead><tbody>"]
    for r in rows:
        cells = []
        for v in r:
            if v is None:
                cells.append('<td class="null">NULL</td>')
            elif isinstance(v, NUMBER) and not isinstance(v, bool):
                cells.append(f'<td class="n">{html.escape(as_text(v))}</td>')
            else:
                cells.append("<td>" + html.escape(as_text(v)).replace("\n", "<br>") + "</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</tbody></table></body></html>")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")


def write_sql(path, columns, rows, opts):
    table = opts.get("table") or "export_table"
    target = ".".join(sql_ident(p) for p in table.split(".", 1)) if "." in table and \
        "`" not in table else sql_ident(table)
    batch = max(1, int(opts.get("batch") or 100))
    cols = ", ".join(sql_ident(c) for c in columns)
    verb = {"insert": "INSERT INTO", "ignore": "INSERT IGNORE INTO",
            "replace": "REPLACE INTO"}[opts.get("mode", "insert")]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"-- Exported from MySQLCraft on {dt.datetime.now():%Y-%m-%d %H:%M:%S}\n")
        f.write(f"-- {len(rows):,} row(s)\n\n")
        if opts.get("truncate"):
            f.write(f"TRUNCATE TABLE {target};\n\n")
        for i in range(0, len(rows), batch):
            chunk = rows[i:i + batch]
            values = ",\n  ".join("(" + ", ".join(sql_literal(v) for v in r) + ")"
                                  for r in chunk)
            f.write(f"{verb} {target} ({cols}) VALUES\n  {values};\n")


# ----- Excel (.xlsx) -----
_EPOCH = dt.datetime(1899, 12, 30)


def _col_letter(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _xlsx_cell(ref, v, header=False):
    if header:
        return f'<c r="{ref}" t="inlineStr" s="1"><is><t>{_xml_text(v)}</t></is></c>'
    if v is None:
        return ""
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b"><v>{int(v)}</v></c>'
    if isinstance(v, (int, float, decimal.Decimal)):
        if isinstance(v, int) and abs(v) >= 10 ** 15:  # Excel keeps 15 digits: text
            return f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'
        return f'<c r="{ref}"><v>{v}</v></c>'
    if isinstance(v, dt.datetime):
        serial = (v.replace(tzinfo=None) - _EPOCH).total_seconds() / 86400
        return f'<c r="{ref}" s="2"><v>{serial!r}</v></c>'
    if isinstance(v, dt.date):
        return f'<c r="{ref}" s="3"><v>{(v - _EPOCH.date()).days}</v></c>'
    text = as_text(v, "")[:32767]  # Excel's cell limit
    text = _xml_text(text) if not isinstance(v, str) else xml_escape(_BAD_XML.sub("", text))
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def write_xlsx(path, columns, rows, opts):
    if len(rows) + 1 > 1048576:
        raise ValueError("Excel allows at most 1,048,576 rows per sheet.")
    sheet_name = re.sub(r"[\\/?*\[\]:]", "_", opts.get("title") or "Sheet1")[:31] or "Sheet1"
    widths = []
    for i, c in enumerate(columns):
        n = max([len(str(c))] + [len(as_text(r[i], "")) for r in rows[:500]])
        widths.append(min(max(n + 2, 8), 60))
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
             "<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>'
                                for i, w in enumerate(widths)) + "</cols>",
             "<sheetData>"]
    letters = [_col_letter(i) for i in range(len(columns))]
    parts.append('<row r="1">' + "".join(_xlsx_cell(f"{letters[i]}1", c, True)
                                         for i, c in enumerate(columns)) + "</row>")
    for n, r in enumerate(rows, start=2):
        parts.append(f'<row r="{n}">' + "".join(_xlsx_cell(f"{letters[i]}{n}", v)
                                               for i, v in enumerate(r)) + "</row>")
    parts.append("</sheetData>")
    parts.append("</worksheet>")
    files = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats'
            '-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets><sheet name={quoteattr(sheet_name)} sheetId="1" r:id="rId1"/></sheets>'
            + '</workbook>',
        "xl/_rels/workbook.xml.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<numFmts count="2"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd\\ hh:mm:ss"/>'
            '<numFmt numFmtId="165" formatCode="yyyy\\-mm\\-dd"/></numFmts>'
            '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
            '</cellStyleXfs><cellXfs count="4">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" '
            'applyNumberFormat="1"/>'
            '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" '
            'applyNumberFormat="1"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
            '</cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": "".join(parts),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)


WRITERS = {"csv": write_csv, "json": write_json, "html": write_html, "xml": write_xml,
           "xlsx": write_xlsx, "sql": write_sql}


def export(fmt, path, columns, rows, opts=None):
    WRITERS[fmt](path, list(columns), [tuple(r) for r in rows], opts or {})


# ======================= window =======================
class ExportDataDialog(tk.Toplevel):
    """grid: the DataGrid; table: 'db.table' or a name for SQL INSERTs / titles."""

    def __init__(self, master, grid, table=""):
        super().__init__(master)
        self.withdraw()
        self.title("Export Data")
        self.transient(master)
        self.resizable(False, False)
        self.configure(bg=theme.c("win"))
        self.grid_ = grid
        self.table = table
        self._jobs = queue.Queue()
        self._busy = False
        name = (table.split(".")[-1] if table else "result") or "result"
        self.base = re.sub(r'[\\/:*?"<>|]', "_", name)

        frm = ttk.Frame(self, padding=(10, 8, 10, 8))
        frm.pack(fill="both", expand=True)
        top = ttk.Frame(frm)
        top.pack(fill="x")

        # ----- format -----
        fbox = ttk.LabelFrame(top, text=" Export As ", padding=(8, 4, 10, 6))
        fbox.pack(side="left", fill="y")
        self.v_fmt = tk.StringVar(value="csv")
        for key, label, ext in FORMATS:
            ttk.Radiobutton(fbox, text=f"{label}  ({ext})", value=key, variable=self.v_fmt,
                            command=self._fmt_changed).pack(anchor="w", pady=3)

        # ----- options (one frame per format) -----
        self.obox = ttk.LabelFrame(top, text=" Options ", padding=(8, 4, 8, 6))
        self.obox.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.opt_frames = {}
        self.v = {}
        self._build_options()

        # ----- rows / columns -----
        mid = ttk.Frame(frm)
        mid.pack(fill="x", pady=(10, 0))
        rbox = ttk.LabelFrame(mid, text=" Rows ", padding=(8, 4, 8, 6))
        rbox.pack(side="left", fill="y")
        self.v_rows = tk.StringVar(value="all")
        n_all, n_chk = len(grid.view), len(grid.checked)
        filtered = " - filtered" if grid.filter_text else ""
        ttk.Radiobutton(rbox, text=f"All rows in the grid ({n_all:,}{filtered})", value="all",
                        variable=self.v_rows).pack(anchor="w", pady=2)
        rb = ttk.Radiobutton(rbox, text=f"Checked rows ({n_chk:,})", value="checked",
                             variable=self.v_rows)
        rb.pack(anchor="w", pady=2)
        if not n_chk:
            rb.state(["disabled"])
        else:
            self.v_rows.set("checked")
        rb = ttk.Radiobutton(rbox, text="Selected row only", value="selected",
                             variable=self.v_rows)
        rb.pack(anchor="w", pady=2)
        if grid.sel is None:
            rb.state(["disabled"])
        ttk.Label(rbox, text="The grid holds the rows the query loaded\n"
                  "(row limit / current page).", foreground=theme.c("muted")).pack(
            anchor="w", pady=(6, 0))

        cbox = ttk.LabelFrame(mid, text=" Columns ", padding=(8, 4, 4, 6))
        cbox.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.v_allcols = tk.BooleanVar(value=True)
        ttk.Checkbutton(cbox, text="Select/Deselect All", variable=self.v_allcols,
                        command=self._all_cols).pack(anchor="w")
        wrap = tk.Frame(cbox, bg=theme.c("frame_border"), padx=1, pady=1)
        wrap.pack(fill="both", expand=True, pady=(4, 0))
        canvas = tk.Canvas(wrap, height=110, highlightthickness=0, bd=0,
                           bg=theme.c("content"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=theme.c("content"))
        canvas.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units"))
        st = ttk.Style(self)
        st.configure("ExpCol.TCheckbutton", background=theme.c("content"),
                     foreground=theme.c("content_fg"))
        st.map("ExpCol.TCheckbutton", background=[("active", theme.c("content"))])
        self.col_vars = []
        for c in grid.columns:
            var = tk.BooleanVar(value=True)
            cb = ttk.Checkbutton(inner, text=str(c), variable=var, style="ExpCol.TCheckbutton",
                                 command=self._col_toggled)
            cb.pack(anchor="w", padx=4)
            cb.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units"))
            self.col_vars.append(var)

        # ----- file -----
        row = ttk.Frame(frm)
        row.pack(fill="x", pady=(12, 0))
        ttk.Label(row, text="File name").pack(side="left")
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        folder = docs if os.path.isdir(docs) else os.path.expanduser("~")
        self.v_file = tk.StringVar(value=os.path.join(folder, self.base + ".csv"))
        self.e_file = ttk.Entry(row, textvariable=self.v_file)
        self.e_file.pack(side="left", fill="x", expand=True, padx=(12, 8))
        ttk.Button(row, text="...", width=4, command=self._browse).pack(side="left")

        bottom = ttk.Frame(frm)
        bottom.pack(fill="x", pady=(14, 0))
        self.v_open = tk.BooleanVar(value=True)
        ttk.Checkbutton(bottom, text="Open the file when done", variable=self.v_open).pack(
            side="left")
        self.status = ttk.Label(bottom, text="", foreground=theme.c("muted"))
        self.status.pack(side="left", padx=12)
        ttk.Button(bottom, text="Cancel", width=12, command=self.destroy).pack(side="right")
        self.ok_btn = ttk.Button(bottom, text="Export", width=12, command=self.do_export)
        self.ok_btn.pack(side="right", padx=(0, 8))

        self._fmt_changed()
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.do_export())
        self.update_idletasks()
        w, h = max(self.winfo_reqwidth(), 640), self.winfo_reqheight()
        x = master.winfo_rootx() + max((master.winfo_width() - w) // 2, 0)
        y = master.winfo_rooty() + max((master.winfo_height() - h) // 3, 0)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.grab_set()
        self.ok_btn.focus_set()
        self._poll()

    # ----- options -----
    def _build_options(self):
        def frame(key):
            f = ttk.Frame(self.obox)
            self.opt_frames[key] = f
            return f

        def check(f, key, text, value):
            self.v[key] = tk.BooleanVar(value=value)
            ttk.Checkbutton(f, text=text, variable=self.v[key]).pack(anchor="w", pady=2)

        def entry_row(f, key, label, value, width=30):
            r = ttk.Frame(f)
            r.pack(anchor="w", pady=3, fill="x")
            ttk.Label(r, text=label, width=16).pack(side="left")
            self.v[key] = tk.StringVar(value=value)
            ttk.Entry(r, textvariable=self.v[key], width=width).pack(side="left")

        def radio_row(f, key, label, choices, value):
            r = ttk.Frame(f)
            r.pack(anchor="w", pady=3)
            ttk.Label(r, text=label, width=16).pack(side="left")
            self.v[key] = tk.StringVar(value=value)
            for val, text in choices:
                ttk.Radiobutton(r, text=text, value=val, variable=self.v[key]).pack(
                    side="left", padx=(0, 10))

        title = self.table or "Result"
        f = frame("csv")
        radio_row(f, "csv_delim", "Fields separated by",
                  [("comma", "Comma ,"), ("semicolon", "Semicolon ;"), ("tab", "Tab"),
                   ("pipe", "Pipe |")], "comma")
        check(f, "csv_header", "Column names in the first row", True)
        check(f, "csv_quote_all", "Enclose every value in quotes", False)
        check(f, "csv_bom", "UTF-8 with BOM (Excel opens accents/Hindi correctly)", True)
        entry_row(f, "csv_null", "Write NULL as", "", 12)

        f = frame("json")
        check(f, "json_pretty", "Pretty print (indented)", True)
        ttk.Label(f, text="An array of objects: [{\"column\": value, ...}, ...]\n"
                  "NULL is written as null; binary values as hex.",
                  foreground=theme.c("muted")).pack(anchor="w", pady=(6, 0))

        f = frame("html")
        entry_row(f, "html_title", "Page title", title)
        ttk.Label(f, text="A styled table that opens in any browser and prints well.",
                  foreground=theme.c("muted")).pack(anchor="w", pady=(6, 0))

        f = frame("xml")
        ttk.Label(f, text="MySQL's XML layout (same as mysql --xml):\n"
                  "<resultset><row><field name=\"id\">1</field>...</row></resultset>\n"
                  "NULL is written as xsi:nil=\"true\".",
                  foreground=theme.c("muted")).pack(anchor="w")

        f = frame("xlsx")
        entry_row(f, "xlsx_sheet", "Sheet name", (self.table.split(".")[-1] or "Sheet1")[:31])
        ttk.Label(f, text="Header row in bold.\n"
                  "Numbers stay numbers; dates and times become Excel dates.\n"
                  "Excel itself is not needed to create the file.",
                  foreground=theme.c("muted")).pack(anchor="w", pady=(6, 0))

        f = frame("sql")
        entry_row(f, "sql_table", "Table name", self.table or "export_table")
        radio_row(f, "sql_mode", "Statement",
                  [("insert", "INSERT"), ("ignore", "INSERT IGNORE"), ("replace", "REPLACE")],
                  "insert")
        entry_row(f, "sql_batch", "Rows per INSERT", "100", 8)
        check(f, "sql_truncate", "Add TRUNCATE TABLE first (replaces the table's data)", False)

    def _fmt_changed(self):
        fmt = self.v_fmt.get()
        for k, f in self.opt_frames.items():
            if k == fmt:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()
        path = self.v_file.get().strip()
        if path:
            root, ext = os.path.splitext(path)
            if ext.lower() in EXT.values() or not ext:
                self.v_file.set(root + EXT[fmt])

    def _all_cols(self):
        for v in self.col_vars:
            v.set(self.v_allcols.get())

    def _col_toggled(self):
        self.v_allcols.set(all(v.get() for v in self.col_vars))

    def _browse(self):
        fmt = self.v_fmt.get()
        label = dict((k, l) for k, l, _ in FORMATS)[fmt]
        cur = self.v_file.get().strip()
        path = filedialog.asksaveasfilename(
            parent=self, title="Export data to", defaultextension=EXT[fmt],
            initialdir=os.path.dirname(cur) or None,
            initialfile=os.path.basename(cur) or self.base + EXT[fmt],
            filetypes=[(f"{label} files", "*" + EXT[fmt]), ("All files", "*.*")])
        if path:
            self.v_file.set(os.path.normpath(path))

    def options(self):
        g = lambda k: self.v[k].get()
        fmt = self.v_fmt.get()
        if fmt == "csv":
            return {"delimiter": g("csv_delim"), "header": g("csv_header"),
                    "quote_all": g("csv_quote_all"), "bom": g("csv_bom"),
                    "null": g("csv_null")}
        if fmt == "json":
            return {"pretty": g("json_pretty")}
        if fmt == "html":
            return {"title": g("html_title").strip()}
        if fmt == "xml":
            return {"title": self.table}
        if fmt == "xlsx":
            return {"title": g("xlsx_sheet").strip()}
        batch = g("sql_batch").strip()
        if not batch.isdigit() or int(batch) < 1:
            raise ValueError("Rows per INSERT must be a whole number, e.g. 100.")
        if not g("sql_table").strip():
            raise ValueError("Enter the table name for the INSERT statements.")
        return {"table": g("sql_table").strip(), "mode": g("sql_mode"), "batch": int(batch),
                "truncate": g("sql_truncate")}

    def selected_data(self):
        g = self.grid_
        which = self.v_rows.get()
        if which == "checked":
            idx = [i for i in g.view if i in g.checked]
            idx += sorted(i for i in g.checked if i not in set(g.view))
        elif which == "selected" and g.sel is not None:
            idx = [g.view[g.sel[0]]]
        else:
            idx = list(g.view)
        cols = [i for i, v in enumerate(self.col_vars) if v.get()]
        return ([g.columns[i] for i in cols],
                [tuple(g.rows[r][i] for i in cols) for r in idx])

    # ----- export -----
    def do_export(self):
        if self._busy:
            return
        fmt = self.v_fmt.get()
        try:
            opts = self.options()
        except ValueError as ex:
            messagebox.showwarning("Export Data", str(ex), parent=self)
            return
        columns, rows = self.selected_data()
        if not columns:
            messagebox.showwarning("Export Data", "Tick at least one column.", parent=self)
            return
        path = self.v_file.get().strip()
        if not path:
            messagebox.showwarning("Export Data", "Enter a file name.", parent=self)
            return
        if not os.path.splitext(path)[1]:
            path += EXT[fmt]
            self.v_file.set(path)
        folder = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(folder):
            messagebox.showwarning("Export Data", f"The folder does not exist:\n{folder}",
                                   parent=self)
            return
        if os.path.exists(path) and not messagebox.askyesno(
                "Export Data", f"{path}\n\nalready exists. Replace it?", parent=self):
            return
        self._busy = True
        self.ok_btn.state(["disabled"])
        self.status.configure(text=f"Exporting {len(rows):,} row(s)...")

        def work():
            tmp = path + ".part"
            try:
                export(fmt, tmp, columns, rows, opts)
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass

        def done(err):
            self._busy = False
            try:
                self.ok_btn.state(["!disabled"])
            except tk.TclError:
                return
            if err:
                self.status.configure(text="Export failed")
                messagebox.showerror("Export Data", f"Could not export:\n\n{err}", parent=self)
                return
            open_it = self.v_open.get()
            self.destroy()
            if open_it:
                try:
                    os.startfile(path)
                except OSError as ex:
                    messagebox.showinfo("Export Data", f"Exported to\n{path}\n\n"
                                        f"(Could not open it: {ex})")
            else:
                messagebox.showinfo("Export Data",
                                    f"{len(rows):,} row(s) exported to\n{path}")

        def target():
            try:
                work()
                err = None
            except Exception as ex:
                err = ex
            self._jobs.put((done, err))
        threading.Thread(target=target, daemon=True).start()

    def _poll(self):
        try:
            while True:
                fn, err = self._jobs.get_nowait()
                fn(err)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            self.after(80, self._poll)
        except tk.TclError:
            pass
