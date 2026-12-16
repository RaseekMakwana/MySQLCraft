"""MySQLCraft - main window (a MySQL query tool).

Several connections can be open at once, each in its own tab:

    [New connection] [Run]  [db: matrix v]
    | Dev - Matrix | Reports - Matrix | Live - Matrix  x |  +
    +--------------------+=== Query 1 | Query 2 x | + =============+
    | Filter tables      |  SQL editor                             |
    | user@host          |=== 1 Result | 2 Messages ===============|
    |   matrix           |  grid toolbar / data grid               |
    |     Tables ...     |=== Database: matrix  Table: employee ===|
    Ready                      100 row(s)    Ln 3, Col 1    Connections: 3
"""
import datetime
import os
import queue
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

import icons
import license_core
import sql_editor
from license_core import APP_NAME
import theme
from connection_dialog import ConnectionDialog
from preferences import PreferencesDialog, load_settings, save_settings
from register_dialog import RegisterDialog
from ui_tabs import UI_FONT
from session import (QuerySession, add_limit, detect_table, is_pageable,  # noqa: F401
                     is_read_only, qid)



class QueryTool:
    def __init__(self, root):
        self.root = root
        self.sessions = []            # QuerySession, in tab order
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        self.last_sql_dir = docs if os.path.isdir(docs) else os.path.expanduser("~")
        self.active = None
        self.ui_queue = queue.Queue()  # worker threads -> Tk thread
        self.settings = load_settings()
        sql_editor.AUTO_UPPER = bool(self.settings.get("auto_upper", True))
        self.panels = dict(self.settings["panels"])  # Window menu: which panels show
        self.theme_name = theme.c("name")   # theme this window was built with
        self.license_expires = None
        self._license_prompted_on = None
        # size used when the window is un-maximised: fits the screen, centred
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(1366, sw - 80), min(800, sh - 100)
        root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        root.state("zoomed")  # always open maximised
        icons.set_window_icon(root)

        self._build_menu()
        self._build_toolbar()
        self._build_tabbar()

        # content: one frame per tab stacked in the same cell (+ empty placeholder)
        self.content = ttk.Frame(root)
        self.content.pack(fill="both", expand=True)
        self.content.rowconfigure(0, weight=1)
        self.content.columnconfigure(0, weight=1)
        self.placeholder = ttk.Frame(self.content)
        self.placeholder.grid(row=0, column=0, sticky="nsew")
        ttk.Label(self.placeholder, text="No connection open.\n\n"
                  "Click  +  or use File > New Connection (Ctrl+N).",
                  justify="center", foreground=theme.c("muted"), font=("Segoe UI", 11)).place(
            relx=0.5, rely=0.4, anchor="center")

        self._build_statusbar()

        root.bind("<F5>", lambda e: self.run_query())
        root.bind("<Control-Return>", lambda e: (self.run_query(), "break")[1])
        root.bind("<Control-n>", lambda e: self.new_connection())
        root.bind("<Control-w>", lambda e: self.close_tab(self.active))
        root.bind("<Control-t>", lambda e: (self.new_query_tab(), "break")[1])
        root.bind("<Control-o>", lambda e: (self.open_sql_file(), "break")[1])
        root.bind("<Control-s>", lambda e: (self.save_query(), "break")[1])
        root.bind("<Control-S>", lambda e: (self.save_query(True), "break")[1])
        root.bind("<Control-F4>", lambda e: (self.close_query_tab(), "break")[1])
        root.bind("<Control-Tab>", lambda e: (self.cycle_tab(1), "break")[1])
        root.bind("<Control-Shift-Tab>", lambda e: (self.cycle_tab(-1), "break")[1])
        root.bind("<Control-comma>", lambda e: self.open_preferences())
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._refresh_license()  # status bar: Activated / Not Activated
        self.update_title()
        self.session_state_changed(None)
        root.after(100, self.startup)  # license check, then connection dialog
        self._poll_ui_queue()

    # ================= layout =================
    def _build_menu(self):
        dark = True  # same design in both themes: our own menu bar (native one can't be coloured)
        if dark:
            bar = tk.Frame(self.root, bg=theme.c("win"))
            bar.pack(fill="x")
            tk.Frame(self.root, bg=theme.c("border"), height=1).pack(fill="x")
        else:
            menubar = tk.Menu(self.root)

        def cascade(label):
            if not dark:
                m = tk.Menu(menubar, tearoff=False)
                menubar.add_cascade(label=label, underline=0, menu=m)
                return m
            mb = tk.Menubutton(bar, text=label, bg=theme.c("win"), fg=theme.c("fg"),
                               activebackground=theme.c("menu_active"),
                               activeforeground=theme.c("menu_active_fg"),
                               font=("Segoe UI", 9), padx=8, pady=3, bd=0, relief="flat",
                               underline=0)
            mb.pack(side="left")
            m = tk.Menu(mb, tearoff=False)
            mb.configure(menu=m)
            self.root.bind_all(f"<Alt-{label[0].lower()}>", lambda e, b=mb, m=m: (
                m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height()), "break")[1])
            return m

        file_menu = cascade("File")
        file_menu.add_command(label="New Connection...", accelerator="Ctrl+N",
                              command=self.new_connection)
        file_menu.add_command(label="Close Connection Tab", accelerator="Ctrl+W",
                              command=lambda: self.close_tab(self.active))
        file_menu.add_separator()
        file_menu.add_command(label="New Query Tab", accelerator="Ctrl+T",
                              command=self.new_query_tab)
        file_menu.add_command(label="Close Query Tab", accelerator="Ctrl+F4",
                              command=self.close_query_tab)
        file_menu.add_separator()
        file_menu.add_command(label="Open SQL File...", accelerator="Ctrl+O",
                              command=self.open_sql_file)
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=self.save_query)
        file_menu.add_command(label="Save As...", accelerator="Ctrl+Shift+S",
                              command=lambda: self.save_query(True))
        file_menu.add_separator()
        file_menu.add_command(label="Exit", accelerator="Alt+F4", command=self.on_close)
        tools_menu = cascade("Tools")
        sync_menu = tk.Menu(tools_menu, tearoff=False)
        sync_menu.add_command(label="Export...", command=self.export_connections)
        sync_menu.add_command(label="Import...", command=self.import_connections)
        tools_menu.add_command(label="Process List...", command=self.process_list)
        tools_menu.add_separator()
        tools_menu.add_cascade(label="Export/Import Connection Details", menu=sync_menu)
        tools_menu.add_separator()
        tools_menu.add_command(label="Preferences...", accelerator="Ctrl+,",
                               command=self.open_preferences)
        window_menu = cascade("Window")
        self.v_panels = {k: tk.BooleanVar(value=self.panels[k]) for k in self.panels}
        # our own tick image: Windows leaves out the native tick in coloured menus
        self._tick_imgs = _tick_images(self.root)
        for key, label, acc in (("query", "Query Panel", "Alt+1"),
                                ("table", "Table Panel", "Alt+2"),
                                ("result", "Result Panel", "Alt+3")):
            window_menu.add_checkbutton(label=label, accelerator=acc,
                                        variable=self.v_panels[key],
                                        command=self.apply_panels, indicatoron=False,
                                        image=self._tick_imgs[0],
                                        selectimage=self._tick_imgs[1], compound="left")
            self.root.bind_all(f"<Alt-Key-{acc[-1]}>", lambda e, k=key: (
                self.toggle_panel(k), "break")[1])
        help_menu = cascade("Help")
        help_menu.add_command(label="Register Now...", command=self.register_now)
        help_menu.add_separator()
        help_menu.add_command(label="About", command=self.about)
        if not dark:
            self.root.config(menu=menubar)

    def _build_toolbar(self):
        """One row of small (16px) icons under the menu bar, then the database box."""
        bar = ttk.Frame(self.root, padding=(4, 2))
        bar.pack(fill="x")
        tk.Frame(self.root, bg=theme.c("border"), height=1).pack(fill="x")
        self.icon_connect, self.icon_run = icons.tk("connect", 16), icons.tk("run", 16)
        self.icon_db = icons.tk("db", 16)

        def tool(img, tip, cmd):
            b = ttk.Button(bar, image=img, style="Toolbutton", command=cmd)
            b.pack(side="left", padx=1)
            _Tip(b, tip)
            return b

        def separator():
            tk.Frame(bar, bg=theme.c("border"), width=1, height=18).pack(side="left", padx=6)

        self.connect_btn = tool(self.icon_connect, "New connection (Ctrl+N)",
                                self.new_connection)
        self.run_btn = tool(self.icon_run, "Execute query (F5)", self.run_query)
        tool(icons.tk("query", 16), "New query tab (Ctrl+T)", self.new_query_tab)
        separator()
        tool(icons.tk("filter", 16), "Filter tables (Ctrl+Shift+B)",
             lambda: self.active and self.active.browser.focus_filter())
        tool(icons.tk(theme.c("icon_settings"), 16), "Preferences (Ctrl+,)",
             self.open_preferences)
        separator()
        ebg = theme.c("entry_bg")
        dbf = tk.Frame(bar, bd=1, relief="solid", bg=ebg, highlightthickness=0)
        dbf.pack(side="left")
        tk.Label(dbf, image=self.icon_db, bg=ebg).pack(side="left", padx=(4, 0))
        self.v_db = tk.StringVar()
        self.db_combo = ttk.Combobox(dbf, textvariable=self.v_db, state="readonly", width=24)
        self.db_combo.pack(side="left")
        self.db_combo.bind("<<ComboboxSelected>>", self._db_selected)
        _Tip(self.db_combo, "Database used by the active tab")

    def _build_tabbar(self):
        tab_bg = theme.c("tab_bg")
        wrap = tk.Frame(self.root, bg=tab_bg)
        wrap.pack(fill="x")
        self.tabbar = tk.Frame(wrap, bg=tab_bg)
        self.tabbar.pack(side="left", fill="x")
        self.add_tab_btn = tk.Label(wrap, image=icons.tk("plus", 16), bg=tab_bg,
                                    cursor="hand2", padx=6, pady=4)
        self.add_tab_btn.pack(side="left", padx=(4, 0), pady=(2, 0))
        self.add_tab_btn.bind("<Enter>",
                              lambda e: self.add_tab_btn.config(bg=theme.c("add_hover")))
        self.add_tab_btn.bind("<Leave>", lambda e: self.add_tab_btn.config(bg=tab_bg))
        self.add_tab_btn.bind("<Button-1>", lambda e: self.new_connection())
        _Tip(self.add_tab_btn, "New connection")
        tk.Frame(self.root, bg=theme.c("tab_border"), height=1).pack(fill="x")
        self.tab_font = tkfont.Font(family="Segoe UI", size=9)
        self.tab_font_b = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.tab_widgets = {}
        self.tab_menu = tk.Menu(self.root, tearoff=False)

    def _build_statusbar(self):
        """Grey bar at the bottom: message | rows | cursor position | connections."""
        bg, fg = theme.c("status_bg"), theme.c("status_fg")
        sbar = tk.Frame(self.root, bg=bg)
        sbar.pack(fill="x", side="bottom", before=self.content)
        tk.Frame(sbar, bg=theme.c("border"), height=1).pack(fill="x", side="top")
        self.status = tk.StringVar(value="Ready")
        tk.Label(sbar, textvariable=self.status, bg=bg, fg=fg, font=UI_FONT, anchor="w").pack(
            side="left", padx=6, pady=3, fill="x", expand=True)
        # licence state, far right: green "Activated" / red "Not Activated"
        self.sb_license = tk.Label(sbar, text="", bg=bg, font=UI_FONT, anchor="e")
        self.sb_license.pack(side="right", padx=(0, 10))
        self.sb_conns = tk.Label(sbar, text="Connections: 0", bg=bg, fg=fg, font=UI_FONT,
                                 width=16, anchor="w")
        self.sb_conns.pack(side="right", padx=(0, 10))
        self.sb_pos = tk.Label(sbar, text="", bg=bg, fg=fg, font=UI_FONT, width=16, anchor="w")
        self.sb_pos.pack(side="right", padx=10)
        self.sb_records = tk.Label(sbar, text="", bg=bg, fg=fg, font=UI_FONT, width=26,
                                   anchor="e")
        self.sb_records.pack(side="right", padx=10)
        # Database / Table of the active query tab (was a separate bar above)
        self.sb_table = tk.Label(sbar, text="", bg=bg, fg=fg, font=UI_FONT, anchor="e")
        self.sb_table.pack(side="right", padx=10)
        self.sb_db = tk.Label(sbar, text="", bg=bg, fg=fg, font=UI_FONT, anchor="e")
        self.sb_db.pack(side="right", padx=(10, 0))
        self._pos = None

    def _poll_ui_queue(self):
        """Run callbacks posted by worker threads (Tk is not thread-safe)."""
        try:
            while True:
                fn, args = self.ui_queue.get_nowait()
                try:
                    fn(*args)
                except tk.TclError:
                    pass  # widget of a closed tab
        except queue.Empty:
            pass
        self._update_cursor_pos()
        self.root.after(50, self._poll_ui_queue)

    def _update_cursor_pos(self):
        pos = ""
        try:
            if self.active and self.active.q:
                line, col = self.active.editor.text.index("insert").split(".")
                pos = f"Ln {line}, Col {int(col) + 1}"
        except tk.TclError:
            pass
        if pos != self._pos:
            self._pos = pos
            self.sb_pos.config(text=pos)

    # ================= tabs =================
    def _tab_title(self, name):
        titles = {s.name for s in self.sessions}
        if name not in titles:
            return name
        n = 2
        while f"{name} ({n})" in titles:
            n += 1
        return f"{name} ({n})"

    def add_session(self, name, profile, conn):
        s = QuerySession(self, self.content, self._tab_title(name), profile, conn)
        s.frame.grid(row=0, column=0, sticky="nsew")
        s.apply_panels(self.panels)  # Window menu choice
        self.sessions.append(s)

        self.tabbar.pack_propagate(True)  # size to the tabs again
        tab = tk.Frame(self.tabbar, bg=theme.c("tab_bg"), highlightthickness=1,
                       highlightbackground=theme.c("tab_border"), cursor="hand2")
        tab.pack(side="left", padx=(0, 2), pady=(2, 0))
        lbl = tk.Label(tab, text=s.name, image=self._blank_icon(), compound="left",
                       bg=theme.c("tab_bg"), font=self.tab_font, anchor="w", padx=2, pady=2,
                       width=max(160, self.tab_font_b.measure(s.name) + 24))
        lbl.pack(side="left")
        close = tk.Label(tab, image=self._blank_icon(), bg=theme.c("tab_bg"), padx=4)
        close.pack(side="left")
        for w in (tab, lbl):
            w.bind("<Button-1>", lambda e, s=s: self.activate(s))
            w.bind("<Button-2>", lambda e, s=s: self.close_tab(s))
            w.bind("<Button-3>", lambda e, s=s: self._tab_context(e, s))
        close.bind("<Button-1>", lambda e, s=s: self.close_tab(s))
        for w in (tab, lbl, close):
            w.bind("<Enter>", lambda e, s=s: self._style_tab(s, hover=True))
            w.bind("<Leave>", lambda e, s=s: self._style_tab(s))
        close.bind("<Enter>", lambda e, c=close: c.config(image=icons.tk("close_hot", 12)),
                   add="+")
        self.tab_widgets[s] = (tab, lbl, close)
        self.activate(s)
        return s

    def _style_tab(self, s, hover=False):
        if s not in self.tab_widgets:
            return
        tab, lbl, close = self.tab_widgets[s]
        active = s is self.active
        bg = theme.c("tab_active") if active else theme.c("tab_hover" if hover else "tab_bg")
        fg = theme.c("tab_fg_off") if not s.conn else theme.c("tab_fg")
        for w in (tab, lbl, close):
            w.config(bg=bg)
        lbl.config(font=self.tab_font_b if active else self.tab_font, fg=fg)
        close.config(image=icons.tk("close_active", 12) if active else
                     (icons.tk(theme.c("icon_close"), 12) if hover else self._blank_icon()))
        tab.config(highlightbackground=theme.c("tab_active_border" if active else "tab_border"))

    def _blank_icon(self):
        """Transparent 12px image: keeps the tab width when the close icon is hidden."""
        if not hasattr(self, "_blank"):
            self._blank = tk.PhotoImage(width=12, height=12)
        return self._blank

    def activate(self, s):
        if s not in self.sessions:
            return
        self.active = s
        s.frame.tkraise()
        for other in self.sessions:
            self._style_tab(other)
        self.refresh_db_combo(s)
        self.refresh_status(s)
        self.session_state_changed(s)
        self.update_title()
        s.editor.text.focus_set()

    def cycle_tab(self, step):
        if len(self.sessions) > 1 and self.active in self.sessions:
            i = self.sessions.index(self.active)
            self.activate(self.sessions[(i + step) % len(self.sessions)])

    def close_tab(self, s):
        if s is None or s not in self.sessions:
            return
        if s.running:
            messagebox.showinfo("Busy", f"A query is still running in '{s.name}'.\n\n"
                                "Wait for it to finish before closing the tab.")
            return
        if not s.confirm_unsaved():
            return
        i = self.sessions.index(s)
        self.sessions.remove(s)
        tab = self.tab_widgets.pop(s)[0]
        tab.destroy()
        if not self.tab_widgets:
            # an empty frame keeps its old width in Tk: shrink it so + moves to the left
            self.tabbar.pack_propagate(False)
            self.tabbar.configure(width=1, height=1)
        s.close()
        if self.sessions:
            self.activate(self.sessions[min(i, len(self.sessions) - 1)])
        else:
            self.active = None
            self.placeholder.tkraise()
            self.refresh_db_combo(None)
            self.refresh_status(None)
            self.session_state_changed(None)
            self.update_title()

    def _tab_context(self, event, s):
        m = self.tab_menu
        m.delete(0, "end")
        m.add_command(label="Close", accelerator="Ctrl+W", command=lambda: self.close_tab(s))
        m.add_command(label="Close other tabs",
                      state="normal" if len(self.sessions) > 1 else "disabled",
                      command=lambda: [self.close_tab(o) for o in list(self.sessions)
                                       if o is not s])
        m.add_separator()
        m.add_command(label="New connection...", command=self.new_connection)
        m.tk_popup(event.x_root, event.y_root)

    # ================= active-tab state =================
    def refresh_status(self, s):
        if s is not None and s is not self.active:
            return
        self.sb_conns.config(text=f"Connections: {len(self.sessions)}")
        if s is None:
            self.sb_records.config(text="")
            self.show_db_table("", "")
            self.status.set("Ready" if self.sessions else "Not connected")
            return
        self.sb_records.config(text=s.st_records or "")
        s._refresh_info()
        self.status.set(s.st_msg or "Ready")
        self.update_title()

    def show_db_table(self, db, table):
        self.sb_db.config(text=f"Database: {db}" if db else "")
        self.sb_table.config(text=f"Table: {table}" if table else "")

    def session_state_changed(self, s):
        """A tab started/finished work or (dis)connected: update toolbar and tab."""
        if s is not None:
            self._style_tab(s)
            if s is not self.active:
                return
            self.refresh_status(s)
        busy = s is not None and s.running
        can_run = s is not None and s.conn is not None and not busy
        self.run_btn.state(["!disabled"] if can_run else ["disabled"])
        self.db_combo.state(["!disabled", "readonly"] if can_run else ["disabled"])

    def refresh_db_combo(self, s):
        if s is not None and s is not self.active:
            return
        if s is None:
            self.db_combo["values"] = []
            self.v_db.set("")
            return
        values = list(s.databases)
        if s.current_db and s.current_db not in values:
            values.insert(0, s.current_db)
        self.db_combo["values"] = values
        self.v_db.set(s.current_db or "")

    def _db_selected(self, _=None):
        s = self.active
        if s:
            s.use_database(self.v_db.get())
            self.v_db.set(s.current_db or "")  # shows the new name once switched

    def run_query(self):
        if self.active:
            self.active.run_query()
        else:
            self.new_connection()

    def new_query_tab(self):
        if self.active:
            self.active.new_query()
        else:
            self.new_connection()

    # ================= Window menu =================
    def toggle_panel(self, key):
        self.v_panels[key].set(not self.v_panels[key].get())
        self.apply_panels()

    def apply_panels(self):
        """Show/hide Query Panel (editor), Table Panel (table list) and Result Panel
        (data table) in every connection tab, and remember the choice."""
        self.panels = {k: v.get() for k, v in self.v_panels.items()}
        for s in self.sessions:
            s.apply_panels(self.panels)
        self.settings["panels"] = dict(self.panels)
        try:
            save_settings(self.settings)
        except OSError:
            pass
        shown = [n for k, n in (("query", "Query"), ("table", "Table"), ("result", "Result"))
                 if self.panels[k]]
        if self.active:
            self.active.set_status("Panels shown: " + (", ".join(shown) or "none"))

    def open_sql_file(self):
        if not self.active:
            messagebox.showinfo("Open SQL File", "Connect to a server first "
                                "(File > New Connection). The file opens in a query tab "
                                "of that connection.", parent=self.root)
            return
        self.active.open_sql_file()

    def save_query(self, save_as=False):
        if self.active:
            self.active.save_query(save_as=save_as)

    def close_query_tab(self):
        if self.active:
            self.active.close_active_query()

    # ================= preferences =================
    def process_list(self):
        if not self.license_ok():
            return
        s = self.active
        if not s or not s.conn:
            messagebox.showwarning("Process List", "Connect to a server first "
                                   "(File > New Connection).", parent=self.root)
            return
        import process_list
        from connection_dialog import open_connection
        own = set()
        for x in self.sessions:  # this app's connections to the same server
            if x.conn and x.profile.get("host") == s.profile.get("host") and \
                    str(x.profile.get("port")) == str(s.profile.get("port")):
                try:
                    own.add(int(x.conn.thread_id()))
                except Exception:
                    pass
        dlg = process_list.ProcessListDialog(self.root, lambda p=s.profile: open_connection(p),
                                             own_ids=own, title_suffix=s.name)
        s.dialogs = [d for d in s.dialogs if d.winfo_exists()] + [dlg]  # closes with the tab

    def export_connections(self):
        import connection_sync
        connection_sync.ExportDialog(self.root)

    def import_connections(self):
        import connection_sync

        def done(names):
            if self.active:
                self.active.set_status(f"{len(names)} connection(s) imported")
        connection_sync.import_connections(self.root, on_done=done)

    def open_preferences(self):
        dlg = PreferencesDialog(self.root, on_apply=self.apply_settings)
        self.root.wait_window(dlg)

    def apply_settings(self, settings):
        self.settings = settings
        sql_editor.AUTO_UPPER = bool(settings.get("auto_upper", True))
        new_theme = settings.get("theme", "light")
        if new_theme != self.theme_name:
            self.root.after(10, lambda: self._ask_restart(new_theme))
        for s in self.sessions:
            s.grid.v_count.set(str(settings["row_limit"]))
        if self.active:
            self.active.set_status(f"Preferences saved - row limit {settings['row_limit']:,}")

    def _ask_restart(self, new_theme):
        if new_theme == self.theme_name:
            return
        label = "Dark" if new_theme == "dark" else "Light"
        if not messagebox.askyesno(
                "Theme", f"The {label} theme is applied when the program restarts.\n\n"
                "Restart now? Open connections will be closed (connect again afterwards).",
                parent=self.root):
            return
        if any(s.running for s in self.sessions):
            messagebox.showinfo("Theme", "A query is still running. Restart after it "
                                "finishes (or close and reopen the program).")
            return
        args = [sys.executable] if getattr(sys, "frozen", False) else \
            [sys.executable, os.path.abspath(__file__)]
        try:
            subprocess.Popen(args, close_fds=True)
        except Exception as ex:
            messagebox.showerror("Theme", f"Could not restart: {ex}\n\nPlease reopen the "
                                 "program yourself.")
            return
        self.theme_name = new_theme
        for s in list(self.sessions):
            try:
                s.close()  # closes every MySQL connection of the tab
            except Exception:
                pass
        self.root.destroy()

    # ================= registration =================
    def update_title(self):
        status, name, expires = license_core.current_status()
        tag = {
            "valid": "",
            "expired": " [LICENSE EXPIRED]",
            "clock": " [CHECK PC DATE]",
            "invalid": " [UNREGISTERED]",
        }.get(status, " [UNREGISTERED]")
        conn = ""
        s = self.active
        if s:
            db = s.current_db or ""
            conn = f" - [{s.name}{'/' + db if db else ''} - {s.profile.get('user', '')}" \
                   f"@{s.profile.get('host', '')}]"
        self.root.title(f"{APP_NAME}{conn}{tag}")

    def register_now(self):
        dlg = RegisterDialog(self.root)
        self.root.wait_window(dlg)
        self._refresh_license()
        self.update_title()

    def _refresh_license(self):
        status, _, expires = license_core.current_status()
        self.license_expires = expires if status == "valid" else None
        self.show_activation(status == "valid")
        return status

    def show_activation(self, active):
        """Status bar, bottom right: Activated (green) / Not Activated (red)."""
        self.sb_license.config(text="Activated" if active else "Not Activated",
                               fg=theme.c("ok") if active else theme.c("err"))

    def startup(self):
        if not self.ensure_license(at_startup=True):
            return  # app closed: no valid key
        if self.license_expires:
            left = (self.license_expires - datetime.date.today()).days
            if left <= 15:
                messagebox.showwarning(
                    "License expiring",
                    f"Your license expires on {self.license_expires:%d %b %Y} "
                    f"({'today' if left == 0 else f'in {left} day(s)'}).\n\n"
                    "Please get a new product key to keep using the software.")
        self._schedule_license_check()
        self.new_connection()

    def ensure_license(self, at_startup=False):
        """True if the license is valid. Otherwise ask the user to register.
        At startup, closing the Register window without a valid key exits the app;
        later it disconnects the tabs (their editor text is kept)."""
        if self._refresh_license() == "valid":
            self.update_title()
            return True
        self._license_prompted_on = datetime.date.today()
        dlg = RegisterDialog(self.root, required=True,
                             close_text="Exit" if at_startup else "Close")
        self.root.wait_window(dlg)
        ok = self._refresh_license() == "valid"
        self.update_title()
        if ok:
            return True
        if at_startup:
            self.on_close()
        else:
            for s in self.sessions:
                if s.conn and not s.running:
                    s.disconnect()  # no database access without a valid license
            self.status.set("License expired - register (Help > Register Now...) to continue")
            messagebox.showwarning("Registration required",
                                   "Queries and connections are disabled until you register "
                                   "with a valid product key.\n\nUse Help > Register Now...")
        return False

    def license_ok(self):
        """Full license check before connecting or running a query."""
        return self.ensure_license()

    def _schedule_license_check(self):
        """Every 10 minutes: notice a license that expires while the app is open."""
        def tick():
            today = datetime.date.today()
            expired = not self.license_expires or today > self.license_expires
            busy = any(s.running for s in self.sessions)
            if expired and self._license_prompted_on != today and not busy:
                self.ensure_license()
            self.root.after(10 * 60 * 1000, tick)
        self.root.after(10 * 60 * 1000, tick)

    def about(self):
        status, name, expires = license_core.current_status()
        lic_text = {
            "valid": f"Registered to: {name}\nValid until: {expires:%d %b %Y}" if expires else "",
            "expired": f"License for {name} expired on {expires:%d %b %Y}" if expires else "",
        }.get(status, "Unregistered copy")
        messagebox.showinfo("About", f"{APP_NAME}\nMySQL query tool\n\n{lic_text}")

    # ================= connections =================
    def new_connection(self):
        """Open the connection window; a successful connect opens a new tab."""
        if not self.license_ok():
            return
        dlg = ConnectionDialog(self.root, license_check=self.license_ok)
        self.root.wait_window(dlg)
        if dlg.result:
            name, profile, conn = dlg.result
            self.add_session(name, profile, conn)

    def on_close(self):
        busy = [s.name for s in self.sessions if s.running]
        if busy and not messagebox.askyesno(
                "Exit", "A query is still running in: " + ", ".join(busy) +
                "\n\nExit anyway?"):
            return
        for s in list(self.sessions):
            if not s.confirm_unsaved():
                return
        for s in list(self.sessions):
            try:
                s.close()  # closes every MySQL connection of the tab
            except Exception:
                pass
        self.root.destroy()


def _tick_images(root):
    """(blank, tick) 16px images for menu items that show a tick when on."""
    from PIL import Image, ImageDraw, ImageTk
    k, n = 4, 16
    blank = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    big = Image.new("RGBA", (n * k, n * k), (0, 0, 0, 0))
    ImageDraw.Draw(big).line([(3.5 * k, 8.5 * k), (6.5 * k, 11.5 * k), (12.5 * k, 4.5 * k)],
                             fill=theme.c("fg"), width=int(1.8 * k), joint="curve")
    tick = big.resize((n, n), Image.LANCZOS)
    return ImageTk.PhotoImage(blank, master=root), ImageTk.PhotoImage(tick, master=root)


class _Tip:
    """Small tooltip shown when hovering a toolbar widget."""

    def __init__(self, widget, text):
        self.widget, self.text, self.win = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    def show(self, _=None):
        if self.win:
            return
        x = self.widget.winfo_rootx() + 4
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.win = tk.Toplevel(self.widget)
        self.win.wm_overrideredirect(True)
        self.win.geometry(f"+{x}+{y}")
        tk.Label(self.win, text=self.text, bg="#ffffe1", relief="solid", bd=1,
                 font=("Segoe UI", 9), padx=4).pack()

    def hide(self, _=None):
        if self.win:
            self.win.destroy()
            self.win = None


if __name__ == "__main__":
    theme.load(load_settings()["theme"])
    root = tk.Tk()
    theme.apply(root)
    QueryTool(root)
    root.mainloop()
