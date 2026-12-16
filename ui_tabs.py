"""Shared look of the app: colours/fonts, and the blue tab strip used for the
query tabs (Query 1 | Query 2 | +) and the result tabs (1 Result | 2 Messages).

    inactive tab : white text on the blue strip
    active tab   : white "card", bold dark text, blue close cross
"""
import tkinter as tk
import tkinter.font as tkfont

import icons
import theme

BLUE = "#3a7cc0"          # strips, frame around the work area, inner status bar
BLUE_HOVER = "#5592d0"
UI_FONT = ("Segoe UI", 9)
UI_FONT_B = ("Segoe UI", 9, "bold")
CODE_FONT = ("Courier New", 10)


class BlueTabStrip(tk.Frame):
    def __init__(self, master, on_select=None, on_close=None, on_add=None, add_tip=None,
                 font_size=9, pady=2, **kw):
        super().__init__(master, bg=theme.c("strip"), **kw)
        self.on_select, self.on_close, self.on_add = on_select, on_close, on_add
        self.font = tkfont.Font(family="Segoe UI", size=font_size)
        self.font_b = tkfont.Font(family="Segoe UI", size=font_size, weight="bold")
        self.pady = pady
        self.tabs = {}            # key -> (frame, icon_label, text_label, close_label|None)
        self.order = []
        self.current = None
        self._blank = tk.PhotoImage(width=12, height=12)
        self.add_btn = None
        if on_add:
            self.add_btn = tk.Label(self, image=icons.tk(theme.c("strip_plus_icon"), 14), bg=theme.c("strip"),
                                    cursor="hand2", padx=6)
            self.add_btn.pack(side="left", padx=(2, 0))
            self.add_btn.bind("<Button-1>", lambda e: on_add())
            self.add_btn.bind("<Enter>", lambda e: self.add_btn.config(bg=theme.c("strip_hover")))
            self.add_btn.bind("<Leave>", lambda e: self.add_btn.config(bg=theme.c("strip")))

    # ---------------- public ----------------
    def add(self, key, text, icon=None, closable=False, select=True):
        tab = tk.Frame(self, bg=theme.c("strip"), cursor="hand2")
        if self.add_btn:
            tab.pack(side="left", padx=(0, 1), pady=(3, 0), before=self.add_btn)
        else:
            tab.pack(side="left", padx=(0, 1), pady=(3, 0))
        ic = tk.Label(tab, image=icons.tk(icon, 16) if icon else self._blank, bg=theme.c("strip"),
                      padx=4) if icon else None
        if ic:
            ic.pack(side="left", padx=(4, 0))
        lbl = tk.Label(tab, text=text, bg=theme.c("strip"), fg=theme.c("strip_fg"),
                       font=self.font, padx=4,
                       pady=self.pady)
        lbl.pack(side="left")
        close = None
        if closable:
            close = tk.Label(tab, image=self._blank, bg=theme.c("strip"), padx=4)
            close.pack(side="left", padx=(0, 2))
            close.bind("<Button-1>", lambda e, k=key: self.on_close and self.on_close(k))
            close.bind("<Enter>", lambda e, c=close: c.config(image=icons.tk("close_hot", 12)))
            close.bind("<Leave>", lambda e, k=key: self._style(k))
        widgets = [w for w in (tab, ic, lbl) if w]
        for w in widgets:
            w.bind("<Button-1>", lambda e, k=key: self.select(k, notify=True))
            if closable:
                w.bind("<Button-2>", lambda e, k=key: self.on_close and self.on_close(k))
        for w in widgets + ([close] if close else []):
            w.bind("<Enter>", lambda e, k=key: self._style(k, hover=True), add="+")
            w.bind("<Leave>", lambda e, k=key: self._style(k), add="+")
        self.tabs[key] = (tab, ic, lbl, close)
        self.order.append(key)
        if select or self.current is None:
            self.select(key)
        else:
            self._style(key)

    def remove(self, key):
        if key not in self.tabs:
            return
        self.tabs.pop(key)[0].destroy()
        self.order.remove(key)
        if self.current == key:
            self.current = None

    def rename(self, key, text):
        if key in self.tabs:
            self.tabs[key][2].config(text=text)

    def select(self, key, notify=False):
        if key not in self.tabs:
            return
        self.current = key
        for k in self.tabs:
            self._style(k)
        if notify and self.on_select:
            self.on_select(key)

    # ---------------- look ----------------
    def _style(self, key, hover=False):
        if key not in self.tabs:
            return
        tab, ic, lbl, close = self.tabs[key]
        active = key == self.current
        bg = theme.c("strip_active") if active else theme.c("strip_hover" if hover else "strip")
        for w in (tab, ic, lbl, close):
            if w:
                w.config(bg=bg)
        lbl.config(fg=theme.c("strip_active_fg") if active else theme.c("strip_fg"),
                   font=self.font_b if active else self.font)
        if close:
            close.config(image=icons.tk("close_active", 12) if active else
                         (icons.tk(theme.c("strip_close_icon"), 12) if hover else self._blank))
