"""Results data table with a paging toolbar.

Toolbar:  [filter] [refresh]  [x] Limit rows   First row [<] [ 0 ] [>]   # of rows [100]
Grid:     row checkboxes, gridlines, monospace cells, numbers right-aligned,
          (NULL) in italics, selected row + cell + column header highlight,
          click header = sort, drag header border = resize, double-click border =
          auto-fit, double-click cell = view full value, right-click = copy menu.

Only the visible rows are drawn, so large results stay fast.
The grid does not run queries: paging changes call on_page(); the owner reads
page_params() and re-runs the query.
"""
import datetime
import decimal
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import icons
import theme

# colours
BG = "#ffffff"
GRID = "#d9d9d9"
HDR_BG = "#f3f3f3"
HDR_BORDER = "#c4c4c4"
HDR_SEL_BG = "#4ea7e8"
ROW_SEL_BG = "#cfe5fb"
CELL_SEL_BG = "#e3f0fd"
CELL_SEL_BORDER = "#2f7ed8"
TEXT = "#000000"
MUTED = "#555555"
CHK_BORDER, CHK_BG, CHK_MARK, FRAME = "#555555", "#ffffff", "#1a5fb4", "#c8c8c8"


def _load_theme():
    """Copy the current app theme (light/dark) into the drawing colours."""
    global BG, GRID, HDR_BG, HDR_BORDER, HDR_SEL_BG, ROW_SEL_BG, CELL_SEL_BG
    global CELL_SEL_BORDER, TEXT, MUTED, HDR_FG, HDR_SEL_FG, CHK_BORDER, CHK_BG, CHK_MARK, FRAME
    c = theme.c
    BG, GRID, HDR_BG, HDR_BORDER = c("content"), c("grid_line"), c("hdr_bg"), c("hdr_border")
    HDR_SEL_BG, ROW_SEL_BG, CELL_SEL_BG = c("hdr_sel_bg"), c("row_sel"), c("cell_sel")
    CELL_SEL_BORDER, TEXT, MUTED = c("cell_sel_border"), c("content_fg"), c("grid_muted")
    HDR_FG, HDR_SEL_FG = c("hdr_fg"), c("hdr_sel_fg")
    CHK_BORDER, CHK_BG, CHK_MARK, FRAME = c("chk_border"), c("chk_bg"), c("chk_mark"), \
        c("grid_frame")


HDR_FG, HDR_SEL_FG = "#000000", "#ffffff"

ROW_H = 18
HDR_H = 20
CHK_W = 26
MIN_COL_W = 40
MAX_AUTO_W = 420
READ_ONLY = "(Read Only)"


def display(value):
    if value is None:
        return "(NULL)"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"(Binary/{len(value)} bytes)"
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time,
                          datetime.timedelta, decimal.Decimal)):
        return str(value)
    s = str(value)
    if "\n" in s or "\r" in s or "\t" in s:
        s = s.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\t", " ")
    return s


def copy_text(value):
    if value is None:
        return "NULL"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


class DataGrid(ttk.Frame):
    def __init__(self, master, on_page=None, default_rows=1000, on_delete=None,
                 on_clone=None, on_update=None, toolbar=True, on_menu=None,
                 on_state=None, row_fg=None, sortable=True, **kw):
        """toolbar=False: just the table (same look), for lists in other windows.
        on_menu(event): replaces the right-click menu. on_state(): after every redraw
        (selection / ticks may have changed). row_fg(raw_index) -> text colour or None."""
        super().__init__(master, **kw)
        self.show_toolbar = toolbar
        self.on_menu = on_menu
        self.on_state = on_state
        self.row_fg = row_fg
        self.sortable = sortable
        _load_theme()
        self.on_page = on_page
        self.on_delete = on_delete    # (raw_row_indexes) -> None
        self.on_clone = on_clone      # (raw_row_indexes) -> None
        self.on_update = on_update    # (raw_row, col, new_value) -> None  (cell edit)
        self.can_edit = False         # result maps to one table with a primary key
        self.edit_table = ""          # its name, offered in the Read Only dropdown
        self.edit_cols = None         # per column: True if that cell can be edited
        self._editor = None           # in-place cell Entry while editing
        self.on_count = None          # (shown, total) -> None, after rows change
        self.export_name = ""         # "db.table" of the result, for Export Data
        self.editable = False
        self.edit_reason = "Run a query on a table first."
        self.columns, self.rows, self.numeric = [], [], []
        self.widths = []
        self.view = []            # indexes into self.rows (filtered + sorted)
        self.checked = set()      # indexes into self.rows
        self.sel = None           # (view_row, col)
        self.top = 0              # first visible view row
        self.xoff = 0             # horizontal scroll in pixels
        self.sort = None          # (col, descending)
        self.filter_text = ""
        self.message = "No results yet. Run a query (F5)."
        self._drag = None         # column resize state
        self._press = None

        self.font = tkfont.Font(family="Courier New", size=9)
        self.font_i = tkfont.Font(family="Courier New", size=9, slant="italic")
        self.font_h = tkfont.Font(family="Courier New", size=9)
        self.cw = self.font.measure("0")

        self._build_toolbar(default_rows)
        self._build_grid()

    # ================= toolbar =================
    def _build_toolbar(self, default_rows):
        tb = ttk.Frame(self, padding=(2, 3))
        if self.show_toolbar:
            tb.pack(fill="x")
        self.icon_filter = icons.tk("filter", 16)
        self.icon_clone, self.icon_delete = icons.tk("clone", 16), icons.tk("delete", 16)

        left = ttk.Frame(tb)
        left.pack(side="left")
        self.v_mode = tk.StringVar(value=READ_ONLY)
        self.mode_cb = ttk.Combobox(left, textvariable=self.v_mode, values=[READ_ONLY],
                                    state="readonly", width=24)
        self.mode_cb.pack(side="left", padx=(2, 8))
        self.mode_cb.bind("<<ComboboxSelected>>", lambda e: self._mode_changed())
        self.clone_btn = ttk.Button(left, image=self.icon_clone, text=" Clone row",
                                    compound="left", style="Toolbutton",
                                    command=self.clone_rows)
        self.clone_btn.pack(side="left")
        self.delete_btn = ttk.Button(left, image=self.icon_delete, text=" Delete",
                                     compound="left", style="Toolbutton",
                                     command=self.delete_rows)
        self.delete_btn.pack(side="left", padx=(2, 0))
        self.edit_note = ttk.Label(left, text="", foreground=theme.c("muted"))
        self.edit_note.pack(side="left", padx=(8, 0))

        right = ttk.Frame(tb)
        right.pack(side="right")
        self.filter_btn = ttk.Button(right, image=self.icon_filter, style="Toolbutton",
                                     command=self.toggle_filter)
        self.filter_btn.pack(side="left")
        self.refresh_btn = ttk.Button(right, image=icons.tk("refresh", 16), style="Toolbutton",
                                      command=self._page_refresh)
        self.refresh_btn.pack(side="left", padx=(2, 8))

        self.v_limit = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="Limit rows", variable=self.v_limit,
                        command=self._limit_toggled).pack(side="left", padx=(0, 10))
        self.lbl_first = ttk.Label(right, text="First row")
        self.lbl_first.pack(side="left", padx=(0, 4))
        self.prev_btn = ttk.Button(right, image=icons.tk("prev" + theme.c("icon_arrow"), 14), style="Toolbutton",
                                   command=self._page_prev)
        self.prev_btn.pack(side="left")
        self.v_first = tk.StringVar(value="0")
        self.e_first = ttk.Entry(right, textvariable=self.v_first, width=9, justify="right")
        self.e_first.pack(side="left", padx=2)
        self.next_btn = ttk.Button(right, image=icons.tk("next" + theme.c("icon_arrow"), 14), style="Toolbutton",
                                   command=self._page_next)
        self.next_btn.pack(side="left")
        self.lbl_count = ttk.Label(right, text="# of rows")
        self.lbl_count.pack(side="left", padx=(10, 4))
        self.v_count = tk.StringVar(value=str(default_rows))
        self.e_count = ttk.Entry(right, textvariable=self.v_count, width=8, justify="right")
        self.e_count.pack(side="left")
        for e in (self.e_first, self.e_count):
            e.bind("<Return>", lambda ev: self._page_refresh())

        # filter box (hidden until the funnel is clicked)
        self.filter_frame = ttk.Frame(tb)
        ttk.Label(self.filter_frame, text="Filter rows:").pack(side="left")
        self.v_filter = tk.StringVar()
        self.e_filter = ttk.Entry(self.filter_frame, textvariable=self.v_filter, width=28)
        self.e_filter.pack(side="left", padx=4)
        ttk.Button(self.filter_frame, image=icons.tk(theme.c("icon_close"), 12), style="Toolbutton",
                   command=self.toggle_filter).pack(side="left")
        self.v_filter.trace_add("write", lambda *a: self.set_filter(self.v_filter.get()))
        self.e_filter.bind("<Escape>", lambda e: self.toggle_filter())

        self.set_paging(pageable=False, has_more=False)
        self.set_editable(False, self.edit_reason)

    # ----- delete / clone -----
    def set_editable(self, editable, reason="", table="", edit_cols=None):
        """editable: the result maps to one table with its primary key (table = its
        name). The dropdown then offers (Read Only) and the table; editing (cells,
        Clone, Delete) is on only while the table is chosen. Default: (Read Only),
        kept on the table only when the same table is shown again (e.g. after a save)."""
        self._cancel_edit()
        keep = editable and table and table == self.edit_table and \
            self.v_mode.get() == table
        self.can_edit = bool(editable)
        self.edit_table = table if editable else ""
        self.edit_cols = edit_cols
        self.edit_reason = reason
        self.mode_cb.configure(values=[READ_ONLY] + ([table] if editable and table else []))
        self.v_mode.set(table if keep else READ_ONLY)
        self._mode_changed()

    def _mode_changed(self):
        self.editable = self.can_edit and self.v_mode.get() == self.edit_table != ""
        for b in (self.clone_btn, self.delete_btn):
            b.state(["!disabled"] if self.editable else ["disabled"])
        if self.editable:
            note = "Double-click a cell or press F2 to edit"
        elif self.can_edit:
            note = "Read only - choose the table in the list to edit"
        else:
            note = self.edit_reason
        self.edit_note.config(text=note)
        self.canvas.focus_set() if self.editable else None

    # ----- cell editing -----
    def cell_editable(self, col):
        return self.editable and self.on_update is not None and \
            (self.edit_cols is None or (col < len(self.edit_cols) and self.edit_cols[col]))

    def edit_cell(self):
        """Edit the selected cell in place (Enter/Tab save, Esc cancels)."""
        if not self.sel or not self.view:
            return "break"
        r, c = self.sel
        if not self.cell_editable(c):
            if self.editable:
                self.edit_note.config(text=f"{self.columns[c]} cannot be edited "
                                      "(not a column of the table, or generated)")
            return "break"
        raw = self.view[r]
        value = self.rows[raw][c]
        if isinstance(value, (bytes, bytearray, memoryview)):
            self.edit_note.config(text="Binary values cannot be edited here")
            return "break"
        text = "" if value is None else copy_text(value)
        if "\n" in text or "\r" in text or len(text) > 500:
            return self._edit_long(raw, c, text)
        self._ensure_visible(r, c)
        self.redraw()
        x = CHK_W - self.xoff + sum(self.widths[:c])
        y = HDR_H + (r - self.top) * ROW_H
        e = tk.Entry(self.canvas, font=self.font, bd=1, relief="solid",
                     bg=theme.c("entry_bg"), fg=theme.c("fg"),
                     insertbackground=theme.c("fg"), highlightthickness=0)
        e.insert(0, text)
        e.select_range(0, "end")
        win = self.canvas.create_window(x, y, window=e, anchor="nw",
                                        width=max(self.widths[c], 80), height=ROW_H)
        self._editor = (e, win, raw, c, text, value)
        e.focus_set()
        e.bind("<Return>", lambda ev: self._commit_edit())
        e.bind("<KP_Enter>", lambda ev: self._commit_edit())
        e.bind("<Tab>", lambda ev: (self._commit_edit(), self._move(0, 1), "break")[2])
        e.bind("<Escape>", lambda ev: (self._cancel_edit(), "break")[1])
        e.bind("<FocusOut>", lambda ev: self._commit_edit())
        return "break"

    def _commit_edit(self):
        if not self._editor:
            return "break"
        e, win, raw, c, old_text, old_value = self._editor
        new = e.get()
        self._cancel_edit()
        if new != old_text or old_value is None and new != "":
            self.on_update(raw, c, new)
        return "break"

    def _cancel_edit(self):
        if self._editor:
            e, win = self._editor[:2]
            self._editor = None
            try:
                self.canvas.delete(win)
                e.destroy()
                self.canvas.focus_set()
            except tk.TclError:
                pass

    def _edit_long(self, raw, c, text):
        win = tk.Toplevel(self)
        win.title(f"Edit {self.columns[c]}")
        win.transient(self.winfo_toplevel())
        win.geometry("620x360")
        txt = tk.Text(win, wrap="word", font=("Consolas", 10), padx=8, pady=6, undo=True)
        sb = ttk.Scrollbar(win, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        bar = ttk.Frame(win, padding=6)
        bar.pack(side="bottom", fill="x")
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", text)

        def save():
            new = txt.get("1.0", "end-1c")
            win.destroy()
            if new != text:
                self.on_update(raw, c, new)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(bar, text="Save", command=save).pack(side="right", padx=(0, 6))
        win.bind("<Escape>", lambda e: win.destroy())
        txt.focus_set()
        return "break"

    def set_null(self):
        if self.sel and self.view and self.cell_editable(self.sel[1]):
            raw = self.view[self.sel[0]]
            if self.rows[raw][self.sel[1]] is not None:
                self.on_update(raw, self.sel[1], None)

    def update_cell(self, raw, col, value):
        """Show a saved value without reloading the result."""
        row = list(self.rows[raw])
        row[col] = value
        self.rows[raw] = tuple(row)
        self.redraw()

    def target_rows(self):
        """Checked rows, or the selected row when nothing is checked."""
        if self.checked:
            return sorted(self.checked)
        return [self.view[self.sel[0]]] if self.sel and self.view else []

    def delete_rows(self):
        if self.editable and self.on_delete and self.target_rows():
            self.on_delete(self.target_rows())
        return "break"

    def clone_rows(self):
        if self.editable and self.on_clone and self.target_rows():
            self.on_clone(self.target_rows())
        return "break"

    def page_params(self):
        """(limit_enabled, first_row, rows_per_page) with safe values."""
        try:
            first = max(0, int(self.v_first.get().replace(",", "")))
        except ValueError:
            first = 0
        try:
            count = max(1, min(1_000_000, int(self.v_count.get().replace(",", ""))))
        except ValueError:
            count = 1000
        self.v_first.set(str(first))
        self.v_count.set(str(count))
        return self.v_limit.get(), first, count

    def set_paging(self, pageable, has_more):
        """Enable the paging controls that make sense for the last result."""
        limit_on = self.v_limit.get()
        _, first, _ = self.page_params()
        on = pageable and limit_on
        self.prev_btn.state(["!disabled"] if on and first > 0 else ["disabled"])
        self.next_btn.state(["!disabled"] if on and has_more else ["disabled"])
        for w in (self.e_first, self.e_count):
            w.state(["!disabled"] if limit_on else ["disabled"])

    def _page_prev(self):
        _, first, count = self.page_params()
        self.v_first.set(str(max(0, first - count)))
        self._page_refresh()

    def _page_next(self):
        _, first, count = self.page_params()
        self.v_first.set(str(first + count))
        self._page_refresh()

    def _limit_toggled(self):
        self.set_paging(pageable=True, has_more=False)
        self._page_refresh()

    def _page_refresh(self):
        self.page_params()
        if self.on_page:
            self.on_page()

    def toggle_filter(self):
        if getattr(self, "_filter_open", False):
            self._filter_open = False
            self.v_filter.set("")
            self.filter_frame.pack_forget()
            self.canvas.focus_set()
        else:
            self._filter_open = True
            self.filter_frame.pack(side="left")
            self.e_filter.focus_set()

    # ================= grid =================
    def _build_grid(self):
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=1,
                                highlightbackground=FRAME, highlightcolor=FRAME,
                                takefocus=1)
        self.vsb = ttk.Scrollbar(body, orient="vertical", command=self._yview)
        self.hsb = ttk.Scrollbar(body, orient="horizontal", command=self._xview)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")
        self.hsb.grid(row=1, column=0, sticky="ew")
        self._hset = theme.autohide(self.hsb)  # shown only when the columns are wider
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        c = self.canvas
        c.bind("<Configure>", self._on_resize)
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Double-1>", self._on_double)
        c.bind("<Motion>", self._on_motion)
        c.bind("<Button-3>", self._on_right_click)
        c.bind("<MouseWheel>", self._on_wheel)
        c.bind("<Shift-MouseWheel>", lambda e: self._xscroll_px(-e.delta))
        for key, (dr, dc) in {"<Up>": (-1, 0), "<Down>": (1, 0), "<Left>": (0, -1),
                              "<Right>": (0, 1)}.items():
            c.bind(key, lambda e, dr=dr, dc=dc: self._move(dr, dc))
        c.bind("<Prior>", lambda e: self._move(-self._page_rows(), 0))
        c.bind("<Next>", lambda e: self._move(self._page_rows(), 0))
        c.bind("<Home>", lambda e: self._move(0, -10 ** 6))
        c.bind("<End>", lambda e: self._move(0, 10 ** 6))
        c.bind("<Control-Home>", lambda e: self._move(-10 ** 9, 0))
        c.bind("<Control-End>", lambda e: self._move(10 ** 9, 0))
        c.bind("<Control-c>", lambda e: self.copy_cell())
        c.bind("<Control-C>", lambda e: self.copy_rows(self._selected_or_checked()))
        c.bind("<space>", lambda e: self._toggle_check_selected())
        c.bind("<Return>", lambda e: self.view_cell())
        c.bind("<F2>", lambda e: self.edit_cell())
        c.bind("<Delete>", lambda e: self.delete_rows())
        self.menu = tk.Menu(self, tearoff=False)

    # ----- data -----
    def _notify_count(self):
        if self.on_count:
            if self.message is not None and not self.columns:
                self.on_count(None, None)
            else:
                self.on_count(len(self.view), len(self.rows))

    def set_result(self, columns, rows, numeric=None):
        self._cancel_edit()
        self.columns = list(columns)
        self.rows = list(rows)
        self.numeric = list(numeric or [False] * len(columns))
        self.message = None
        self.checked.clear()
        self.sort = None
        self.top, self.xoff = 0, 0
        self.widths = [self._auto_width(i) for i in range(len(self.columns))]
        self._rebuild_view()
        self.sel = (0, 0) if self.view and self.columns else None
        self.redraw()
        self._notify_count()

    def replace_rows(self, rows, key=lambda row: row[0]):
        """New rows for the same columns (e.g. a refresh): keeps column widths, sort,
        scroll position, ticks and the selected row, matched by key(row)."""
        if not self.columns:
            return self.set_result(self.columns, rows)
        old_checked = {key(self.rows[i]) for i in self.checked}
        sel_key = key(self.rows[self.view[self.sel[0]]]) if self.sel and self.view else None
        sel_col = self.sel[1] if self.sel else 0
        self.rows = list(rows)
        self.checked = {i for i, r in enumerate(self.rows) if key(r) in old_checked}
        self._rebuild_view()
        keys = [key(self.rows[i]) for i in self.view]
        if sel_key in keys:
            self.sel = (keys.index(sel_key), sel_col)
        else:
            self.sel = (min(self.sel[0], len(self.view) - 1), sel_col) \
                if self.sel and self.view else ((0, 0) if self.view else None)
        self.redraw()
        self._notify_count()

    def selected_raw(self):
        """Raw index of the selected row, or None."""
        return self.view[self.sel[0]] if self.sel and self.view else None

    def show_message(self, text):
        self.set_editable(False, "")
        self.columns, self.rows, self.view, self.widths = [], [], [], []
        self.checked.clear()
        self.sel = None
        self.message = text
        self.top, self.xoff = 0, 0
        self.redraw()
        self._notify_count()

    def set_filter(self, text):
        self.filter_text = text.strip().lower()
        self._rebuild_view()
        self.top = 0
        self.sel = (0, self.sel[1]) if self.view and self.sel else (
            (0, 0) if self.view and self.columns else None)
        self.redraw()
        self._notify_count()

    def _rebuild_view(self):
        idx = range(len(self.rows))
        if self.filter_text:
            f = self.filter_text
            idx = [i for i in idx if any(f in display(v).lower() for v in self.rows[i])]
        self.view = list(idx)
        if self.sort:
            col, desc = self.sort
            num = self.numeric[col]

            def key(i):
                v = self.rows[i][col]
                if v is None:
                    return (0, 0) if num else (0, "")
                if num:
                    try:
                        return (1, float(v))
                    except (TypeError, ValueError):
                        return (1, 0.0)
                return (1, display(v).lower())
            self.view.sort(key=key, reverse=desc)

    def _auto_width(self, col):
        n = len(self.columns[col]) + 3
        for row in self.rows[:300]:
            n = max(n, len(display(row[col])))
        return max(MIN_COL_W, min(MAX_AUTO_W, n * self.cw + 8))

    # ----- geometry -----
    def _col_x(self, col):
        """Left x (canvas coords) of a column."""
        return CHK_W - self.xoff + sum(self.widths[:col])

    def _col_at(self, x):
        pos = CHK_W - self.xoff
        for i, w in enumerate(self.widths):
            if pos <= x < pos + w:
                return i
            pos += w
        return None

    def _border_at(self, x):
        """Column whose right border is within 4px of x (for resizing)."""
        pos = CHK_W - self.xoff
        for i, w in enumerate(self.widths):
            pos += w
            if abs(x - pos) <= 4 and x > CHK_W:
                return i
        return None

    def _page_rows(self):
        return max(1, (self.canvas.winfo_height() - HDR_H) // ROW_H)

    def _total_w(self):
        return sum(self.widths)

    # ----- scrolling -----
    def _clamp(self):
        n = len(self.view)
        self.top = max(0, min(self.top, max(0, n - self._page_rows())))
        avail = max(1, self.canvas.winfo_width() - CHK_W)
        self.xoff = max(0, min(self.xoff, max(0, self._total_w() - avail)))

    def _yview(self, *args):
        n = len(self.view)
        if args[0] == "moveto":
            self.top = int(float(args[1]) * n)
        elif args[0] == "scroll":
            step = int(args[1]) * (self._page_rows() if args[2] == "pages" else 1)
            self.top += step
        self.redraw()

    def _xview(self, *args):
        total = self._total_w()
        if args[0] == "moveto":
            self.xoff = int(float(args[1]) * total)
        elif args[0] == "scroll":
            step = int(args[1]) * (self.canvas.winfo_width() if args[2] == "pages"
                                   else self.cw * 4)
            self.xoff += step
        self.redraw()

    def _xscroll_px(self, px):
        self.xoff += px // 2
        self.redraw()

    def _on_wheel(self, e):
        self.top -= 3 * (1 if e.delta > 0 else -1)
        self.redraw()

    # ----- drawing -----
    def _on_resize(self, e):
        """While resizing, redraw at most every 40 ms (window edge drags send many)."""
        size = (e.width, e.height)
        if size == getattr(self, "_size", None):
            return
        self._size = size
        if not getattr(self, "_resize_job", None):  # at most one redraw per 40 ms
            self._resize_job = self.after(40, self._resized)

    def _resized(self):
        self._resize_job = None
        self.redraw()

    def redraw(self):
        if self._editor:  # scrolled / resized while editing: save the edit first
            self._commit_edit()
        c = self.canvas
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        if W <= 1:
            return
        self._clamp()
        if self.message is not None or not self.columns:
            c.create_text(W // 2, H // 2, text=self.message or "", fill=MUTED,
                          font=("Segoe UI", 10))
            self.vsb.set(0, 1)
            self._hset(0, 1)
            return

        n = len(self.view)
        vis = self._page_rows() + 1
        last = min(n, self.top + vis)
        body_bottom = HDR_H + (last - self.top) * ROW_H
        x_end = min(W, CHK_W - self.xoff + self._total_w())
        sel_row, sel_col = self.sel if self.sel else (None, None)

        # rows: background, cells
        for r in range(self.top, last):
            y = HDR_H + (r - self.top) * ROW_H
            data = self.rows[self.view[r]]
            fg = (self.row_fg(self.view[r]) if self.row_fg else None) or TEXT
            if r == sel_row:
                c.create_rectangle(CHK_W, y, x_end, y + ROW_H, fill=ROW_SEL_BG, width=0)
            x = CHK_W - self.xoff
            for col, w in enumerate(self.widths):
                if x + w >= CHK_W and x <= W:
                    if r == sel_row and col == sel_col:
                        c.create_rectangle(x + 1, y + 1, x + w - 1, y + ROW_H - 1,
                                           fill=CELL_SEL_BG, outline=CELL_SEL_BORDER)
                    v = data[col]
                    text = display(v)
                    maxc = max(0, (w - 5) // self.cw)
                    if len(text) > maxc:
                        text = text[:maxc]
                    if self.numeric[col] and v is not None:
                        c.create_text(x + w - 3, y + ROW_H // 2, text=text, anchor="e",
                                      font=self.font, fill=fg)
                    else:
                        c.create_text(x + 3, y + ROW_H // 2, text=text, anchor="w",
                                      font=self.font_i if v is None else self.font,
                                      fill=fg)
                x += w
            c.create_line(CHK_W, y + ROW_H, x_end, y + ROW_H, fill=GRID)

        # vertical grid lines
        x = CHK_W - self.xoff
        for w in self.widths:
            x += w
            if CHK_W <= x <= W:
                c.create_line(x, HDR_H, x, body_bottom, fill=GRID)

        # row header column (fixed): checkboxes
        c.create_rectangle(0, HDR_H, CHK_W, max(body_bottom, HDR_H), fill=BG, width=0)
        for r in range(self.top, last):
            y = HDR_H + (r - self.top) * ROW_H
            self._draw_check(c, CHK_W // 2, y + ROW_H // 2, self.view[r] in self.checked)
            c.create_line(0, y + ROW_H, CHK_W, y + ROW_H, fill=GRID)
        c.create_line(CHK_W, HDR_H, CHK_W, body_bottom, fill=GRID)

        # header
        c.create_rectangle(0, 0, W, HDR_H, fill=HDR_BG, width=0)
        x = CHK_W - self.xoff
        for col, (name, w) in enumerate(zip(self.columns, self.widths)):
            if x + w >= CHK_W and x <= W:
                selected = col == sel_col
                c.create_rectangle(x, 0, x + w, HDR_H, fill=HDR_SEL_BG if selected else HDR_BG,
                                   outline=HDR_BORDER)
                label = name
                arrow = ""
                if self.sort and self.sort[0] == col:
                    arrow = " ▼" if self.sort[1] else " ▲"
                maxc = max(0, (w - 5) // self.cw - len(arrow))
                c.create_text(x + 3, HDR_H // 2, text=label[:maxc] + arrow, anchor="w",
                              font=self.font_h, fill=HDR_SEL_FG if selected else HDR_FG)
            x += w
        c.create_rectangle(0, 0, CHK_W, HDR_H, fill=HDR_BG, outline=HDR_BORDER)
        all_checked = bool(self.view) and all(i in self.checked for i in self.view)
        self._draw_check(c, CHK_W // 2, HDR_H // 2, all_checked)

        # scrollbars
        if n:
            self.vsb.set(self.top / n, min(1.0, (self.top + self._page_rows()) / n))
        else:
            self.vsb.set(0, 1)
        total = self._total_w()
        avail = max(1, W - CHK_W)
        if total > avail:
            self._hset(self.xoff / total, (self.xoff + avail) / total)
        else:
            self._hset(0, 1)
        if self.on_state:
            self.on_state()

    @staticmethod
    def _draw_check(c, cx, cy, checked):
        c.create_rectangle(cx - 6, cy - 6, cx + 6, cy + 6, outline=CHK_BORDER, fill=CHK_BG)
        if checked:
            c.create_line(cx - 4, cy, cx - 1, cy + 3, cx + 4, cy - 3, fill=CHK_MARK, width=2)

    # ----- mouse -----
    def _hit(self, x, y):
        """('header'|'corner'|'check'|'cell'|None, view_row, col)."""
        if y < HDR_H:
            return ("corner", None, None) if x < CHK_W else ("header", None, self._col_at(x))
        r = self.top + (y - HDR_H) // ROW_H
        if r >= len(self.view):
            return None, None, None
        if x < CHK_W:
            return "check", r, None
        col = self._col_at(x)
        return ("cell", r, col) if col is not None else (None, r, None)

    def _on_motion(self, e):
        if not self.columns:
            return
        border = self._border_at(e.x) if e.y < HDR_H else None
        self.canvas.config(cursor="sb_h_double_arrow" if border is not None else "")

    def _on_press(self, e):
        self.canvas.focus_set()
        self._press = None
        if not self.columns:
            return
        if e.y < HDR_H:
            border = self._border_at(e.x)
            if border is not None:
                self._drag = (border, e.x, self.widths[border])
                return
        kind, r, col = self._hit(e.x, e.y)
        self._press = (kind, r, col)
        if kind == "cell":
            self.sel = (r, col)
            self.redraw()
        elif kind == "check":
            i = self.view[r]
            self.checked.symmetric_difference_update({i})
            self.redraw()
        elif kind == "corner":
            if self.view and all(i in self.checked for i in self.view):
                self.checked.difference_update(self.view)
            else:
                self.checked.update(self.view)
            self.redraw()

    def _on_drag(self, e):
        if self._drag:
            col, x0, w0 = self._drag
            self.widths[col] = max(MIN_COL_W, w0 + e.x - x0)
            self.redraw()

    def _on_release(self, e):
        if self._drag:
            self._drag = None
            return
        if self._press and self._press[0] == "header" and self._press[2] is not None:
            kind, _, col = self._hit(e.x, e.y)
            if kind == "header" and col == self._press[2] and self.sortable:
                self.sort_by(col)
        self._press = None

    def _on_double(self, e):
        if e.y < HDR_H:
            border = self._border_at(e.x)
            if border is not None:
                self.widths[border] = self._auto_width(border)
                self.redraw()
            return
        kind, r, col = self._hit(e.x, e.y)
        if kind == "cell":  # read only: just select (no value window)
            self.sel = (r, col)
            self.redraw()
            if self.editable:
                self.edit_cell()

    def _on_right_click(self, e):
        if not self.columns:
            return
        kind, r, col = self._hit(e.x, e.y)
        if kind == "cell":
            self.sel = (r, col)
            self.redraw()
        if self.on_menu:
            self.on_menu(e)
            return
        m = self.menu
        m.delete(0, "end")
        has_cell = self.sel is not None
        state = "normal" if has_cell else "disabled"
        m.add_command(label="Copy cell", accelerator="Ctrl+C", state=state,
                      command=self.copy_cell)
        m.add_command(label="Copy row", state=state,
                      command=lambda: self.copy_rows([self.view[self.sel[0]]]))
        n_checked = len(self.checked)
        m.add_command(label=f"Copy checked rows ({n_checked})",
                      state="normal" if n_checked else "disabled",
                      command=lambda: self.copy_rows(sorted(self.checked)))
        m.add_command(label="Copy all rows with column names",
                      command=lambda: self.copy_rows(self.view, header=True))
        m.add_separator()
        m.add_command(label="Copy column name", state=state,
                      command=lambda: self._clip(self.columns[self.sel[1]]))
        m.add_command(label="View cell value...", accelerator="Enter", state=state,
                      command=self.view_cell)
        cell_state = "normal" if has_cell and self.cell_editable(self.sel[1]) else "disabled"
        m.add_command(label="Edit cell", accelerator="F2", state=cell_state,
                      command=self.edit_cell)
        m.add_command(label="Set cell to NULL", state=cell_state, command=self.set_null)
        m.add_separator()
        n_target = len(self.target_rows())
        edit_state = "normal" if self.editable and n_target else "disabled"
        m.add_command(label=f"Clone row{'s' if n_target > 1 else ''} ({n_target})",
                      state=edit_state, command=self.clone_rows)
        m.add_command(label=f"Delete row{'s' if n_target > 1 else ''} ({n_target})",
                      accelerator="Del", state=edit_state, command=self.delete_rows)
        m.add_separator()
        m.add_command(label="Export Data...", command=self.export_data)
        m.add_separator()
        m.add_command(label="Check all rows", command=lambda: (self.checked.update(self.view),
                                                                self.redraw()))
        m.add_command(label="Uncheck all rows", command=lambda: (self.checked.clear(),
                                                                  self.redraw()))
        m.tk_popup(e.x_root, e.y_root)

    # ----- keyboard -----
    def _move(self, dr, dc):
        if not self.view or not self.columns:
            return "break"
        r, c = self.sel or (0, 0)
        r = max(0, min(len(self.view) - 1, r + dr))
        c = max(0, min(len(self.columns) - 1, c + dc))
        self.sel = (r, c)
        self._ensure_visible(r, c)
        self.redraw()
        return "break"

    def _ensure_visible(self, r, c):
        rows = self._page_rows()
        if r < self.top:
            self.top = r
        elif r >= self.top + rows:
            self.top = r - rows + 1
        left = sum(self.widths[:c])
        right = left + self.widths[c]
        avail = max(1, self.canvas.winfo_width() - CHK_W)
        if left < self.xoff:
            self.xoff = left
        elif right > self.xoff + avail:
            self.xoff = right - avail

    def _toggle_check_selected(self):
        if self.sel:
            self.checked.symmetric_difference_update({self.view[self.sel[0]]})
            self.redraw()
        return "break"

    # ----- sorting / copying / viewing -----
    def sort_by(self, col):
        desc = bool(self.sort and self.sort[0] == col and not self.sort[1])
        self.sort = (col, desc)
        selected_raw = self.view[self.sel[0]] if self.sel else None
        self._rebuild_view()
        if selected_raw is not None and selected_raw in self.view:
            self.sel = (self.view.index(selected_raw), col)
        self.redraw()

    def export_data(self):
        if not self.columns:
            return
        from export_data import ExportDataDialog
        ExportDataDialog(self.winfo_toplevel(), self, self.export_name)

    def _selected_or_checked(self):
        if self.checked:
            return sorted(self.checked)
        return [self.view[self.sel[0]]] if self.sel else []

    def _clip(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def copy_cell(self):
        if self.sel:
            r, c = self.sel
            self._clip(copy_text(self.rows[self.view[r]][c]))
        return "break"

    def copy_rows(self, raw_indexes, header=False):
        lines = ["\t".join(self.columns)] if header else []
        for i in raw_indexes:
            lines.append("\t".join(copy_text(v) for v in self.rows[i]))
        if lines:
            self._clip("\n".join(lines))
        return "break"

    def view_cell(self):
        if not self.sel:
            return "break"
        r, c = self.sel
        value = self.rows[self.view[r]][c]
        win = tk.Toplevel(self)
        win.title(f"{self.columns[c]} - row {r + 1}")
        win.transient(self.winfo_toplevel())
        win.geometry("560x320")
        txt = tk.Text(win, wrap="word", font=("Consolas", 10), padx=8, pady=6)
        sb = ttk.Scrollbar(win, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        bar = ttk.Frame(win, padding=6)
        bar.pack(side="bottom", fill="x")
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", "NULL" if value is None else copy_text(value))
        txt.configure(state="disabled")
        ttk.Button(bar, text="Close", command=win.destroy).pack(side="right")
        ttk.Button(bar, text="Copy", command=lambda: self._clip(copy_text(value))).pack(
            side="right", padx=(0, 6))
        win.bind("<Escape>", lambda e: win.destroy())
        win.focus_set()
        return "break"
