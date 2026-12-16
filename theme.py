"""Light / Dark look of the app.

    theme.load("light")     # once at startup, before any widget is created
    theme.apply(root)       # ttk styles, default widget colours, dark title bars
    theme.c("strip")        # a colour of the current theme

Both themes share one design (dark-style layout: own menu bar, left tool strip,
same widgets); only the colours differ.
Light = light-grey panels, white work area, blue tab strips.
Dark  = charcoal panels (#535353), near-black work area (#282828), light-grey text.
The theme is stored in settings.json ("theme") and applied at the next start.
"""
import ctypes

LIGHT = {
    "name": "light",
    # window, panels, text
    "win": "#ececec", "fg": "#1e1e1e", "muted": "#666666", "border": "#c4c4c4",
    "entry_bg": "#ffffff", "disabled_fg": "#8a8a8a",
    "ok": "#008800", "err": "#bb0000", "warn": "#aa6600", "link": "#0066cc",
    # connection tabs
    "tab_bg": "#dcdcdc", "tab_active": "#f8f8f8", "tab_hover": "#e6e6e6", "tab_fg": "#333333",
    "tab_fg_off": "#9a9a9a", "tab_border": "#c4c4c4", "tab_active_border": "#a8a8a8",
    "add_hover": "#e6e6e6",
    # query / result tab strips, frame around the work area, info bar
    "strip": "#d4d4d4", "strip_hover": "#c6c6c6", "strip_fg": "#333333",
    "strip_active": "#f8f8f8", "strip_active_fg": "#000000",
    "strip_close_icon": "close", "strip_plus_icon": "plus",
    # editor / grid / messages area
    "content": "#ffffff", "content_fg": "#000000",
    "gutter_bg": "#f7f7f7", "gutter_fg": "#909090", "gutter_cur": "#333333",
    "current_line": "#f5f9ff", "selection": "#cce4ff", "insert": "#000000",
    "kw": "#0000ff", "func": "#a000a0", "str": "#c41a16", "num": "#098658",
    "comment": "#008000", "ident": "#000000", "find": "#ffe066", "flash": "#e6f4ea",
    "msg_err": "#c00000",
    # data grid
    "grid_line": "#e0e0e0", "hdr_bg": "#e4e4e4", "hdr_border": "#c4c4c4", "hdr_fg": "#1e1e1e",
    "hdr_sel_bg": "#4a78b8", "hdr_sel_fg": "#ffffff", "row_sel": "#d3e1f5",
    "cell_sel": "#e3f0fd", "cell_sel_border": "#2f7ed8", "grid_muted": "#555555",
    "chk_border": "#555555", "chk_bg": "#ffffff", "chk_mark": "#1a5fb4", "grid_frame": "#c8c8c8",
    # database browser
    "tree_bg": "#f8f8f8", "tree_fg": "#1e1e1e", "tree_sel": "#4b6eaf", "tree_sel_fg": "#ffffff",
    "tree_err": "#bb0000",
    # status bar
    "status_bg": "#ececec", "status_fg": "#1e1e1e",
    # icons that need a light variant on dark backgrounds
    "icon_arrow": "", "icon_close": "close", "icon_settings": "settings",
        # widget styling
    "sel_bg": "#4b6eaf", "sel_fg": "#ffffff",
    "btn": "#e4e4e4", "btn_light": "#f0f0f0", "btn_dark": "#d4d4d4", "btn_active": "#e5f1fb",
    "btn_pressed": "#cce4f7", "btn_disabled": "#ececec", "tool_active": "#dcebf9",
    "tool_pressed": "#c4ddf5", "entry_disabled": "#f4f4f4", "chk_pressed": "#dcdcdc",
    "trough": "#f0f0f0", "scroll": "#cdcdcd", "scroll_active": "#a6a6a6",
    "frame_border": "#c3c3c3", "nb_tab": "#e1e1e1", "focus": "#3b7dc4",
    "menu_active": "#cce4f7", "menu_active_fg": "#000000",
    # slim scrollbars: track, thumb, thumb on hover, thumb while dragging
    "sb_track": "#f2f2f2", "sb_thumb": "#c2c2c2", "sb_hover": "#9e9e9e", "sb_press": "#808080",
    # checkboxes / radio buttons: box, box border, ticked fill, tick
    "ck_box": "#ffffff", "ck_border": "#8a8a8a", "ck_on": "#2f6fd0", "ck_mark": "#ffffff",
    "ck_off_dis": "#dddddd",
}

DARK = {
    "name": "dark",
    "win": "#535353", "fg": "#d6d6d6", "muted": "#a8a8a8", "border": "#2b2b2b",
    "entry_bg": "#3b3b3b", "disabled_fg": "#8a8a8a",
    "ok": "#7fd67f", "err": "#ff7b7b", "warn": "#f0b45a", "link": "#7fb2ff",
    "tab_bg": "#424242", "tab_active": "#5e5e5e", "tab_hover": "#4b4b4b", "tab_fg": "#cfcfcf",
    "tab_fg_off": "#8a8a8a", "tab_border": "#2b2b2b", "tab_active_border": "#7a7a7a",
    "add_hover": "#5e5e5e",
    "strip": "#3a3a3a", "strip_hover": "#4a4a4a", "strip_fg": "#cfcfcf",
    "strip_active": "#535353", "strip_active_fg": "#ffffff",
    "strip_close_icon": "close_white", "strip_plus_icon": "plus_white",
    "content": "#282828", "content_fg": "#d6d6d6",
    "gutter_bg": "#2e2e2e", "gutter_fg": "#7a7a7a", "gutter_cur": "#d6d6d6",
    "current_line": "#323232", "selection": "#264f78", "insert": "#e0e0e0",
    "kw": "#6cb6ff", "func": "#d197d9", "str": "#e5a07b", "num": "#b5cea8",
    "comment": "#6a9955", "ident": "#d6d6d6", "find": "#6b5b1e", "flash": "#2f4a36",
    "msg_err": "#ff7b7b",
    "grid_line": "#3c3c3c", "hdr_bg": "#424242", "hdr_border": "#2b2b2b", "hdr_fg": "#d6d6d6",
    "hdr_sel_bg": "#4a78b8", "hdr_sel_fg": "#ffffff", "row_sel": "#36475e",
    "cell_sel": "#2d3d52", "cell_sel_border": "#6a9ae0", "grid_muted": "#9a9a9a",
    "chk_border": "#9a9a9a", "chk_bg": "#3b3b3b", "chk_mark": "#7fb2ff", "grid_frame": "#2b2b2b",
    "tree_bg": "#464646", "tree_fg": "#d6d6d6", "tree_sel": "#4b6eaf", "tree_sel_fg": "#ffffff",
    "tree_err": "#ff7b7b",
    "status_bg": "#535353", "status_fg": "#d6d6d6",
    "icon_arrow": "_light", "icon_close": "close_light", "icon_settings": "settings_light",
        "sel_bg": "#4b6eaf", "sel_fg": "#ffffff",
    "btn": "#626262", "btn_light": "#6c6c6c", "btn_dark": "#585858", "btn_active": "#6e6e6e",
    "btn_pressed": "#4a4a4a", "btn_disabled": "#575757", "tool_active": "#666666",
    "tool_pressed": "#454545", "entry_disabled": "#4a4a4a", "chk_pressed": "#2f2f2f",
    "trough": "#3b3b3b", "scroll": "#5f5f5f", "scroll_active": "#707070",
    "frame_border": "#6a6a6a", "nb_tab": "#444444", "focus": "#7a7a7a",
    "menu_active": "#6a6a6a", "menu_active_fg": "#ffffff",
    "sb_track": "#2f2f2f", "sb_thumb": "#5c5c5c", "sb_hover": "#7c7c7c", "sb_press": "#959595",
    "ck_box": "#3b3b3b", "ck_border": "#9a9a9a", "ck_on": "#4a86e0", "ck_mark": "#ffffff",
    "ck_off_dis": "#4a4a4a",
}

_current = dict(LIGHT)


def load(name):
    _current.clear()
    _current.update(DARK if name == "dark" else LIGHT)


def c(key):
    return _current[key]


def is_dark():
    return _current["name"] == "dark"


# ---------------- applying ----------------
def apply(root):
    """Style ttk widgets and default tk colours (same design, theme colours)."""
    from tkinter import ttk
    win, fg, entry, border = c("win"), c("fg"), c("entry_bg"), c("border")
    sel, sel_fg = c("sel_bg"), c("sel_fg")
    root.configure(bg=win)
    for pattern, value in (("*Background", win), ("*Foreground", fg),
                           ("*selectBackground", sel), ("*selectForeground", sel_fg),
                           ("*insertBackground", fg), ("*activeBackground", c("menu_active")),
                           ("*activeForeground", c("menu_active_fg")),
                           ("*highlightBackground", win),
                           ("*TCombobox*Listbox.background", entry),
                           ("*TCombobox*Listbox.foreground", fg),
                           ("*TCombobox*Listbox.selectBackground", sel),
                           ("*TCombobox*Listbox.selectForeground", sel_fg)):
        root.option_add(pattern, value)

    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=win, foreground=fg, fieldbackground=entry,
                 bordercolor=border, darkcolor=win, lightcolor=win, troughcolor=c("trough"),
                 selectbackground=sel, selectforeground=sel_fg, insertcolor=fg,
                 arrowcolor=fg, focuscolor=c("focus"))
    st.map(".", foreground=[("disabled", c("disabled_fg"))],
           background=[("disabled", win)])
    st.configure("TButton", background=c("btn"), bordercolor=c("frame_border"),
                 lightcolor=c("btn_light"), darkcolor=c("btn_dark"), padding=(8, 3))
    st.map("TButton", background=[("pressed", c("btn_pressed")), ("active", c("btn_active")),
                                  ("disabled", c("btn_disabled"))])
    st.configure("Toolbutton", background=win, bordercolor=win, lightcolor=win, darkcolor=win,
                 padding=3)
    st.map("Toolbutton", background=[("pressed", c("tool_pressed")),
                                     ("active", c("tool_active"))],
           bordercolor=[("active", c("frame_border"))])
    for w in ("TEntry", "TSpinbox", "TCombobox"):
        st.configure(w, fieldbackground=entry, foreground=fg, insertcolor=fg,
                     bordercolor=c("frame_border"), lightcolor=entry, darkcolor=entry,
                     background=c("btn"))
        st.map(w, fieldbackground=[("readonly", entry), ("disabled", c("entry_disabled"))],
               foreground=[("disabled", c("disabled_fg"))],
               selectbackground=[("readonly", entry)], selectforeground=[("readonly", fg)])
    st.configure("TCheckbutton", indicatorbackground=entry, indicatorforeground=fg,
                 background=win)
    st.configure("TRadiobutton", indicatorbackground=entry, indicatorforeground=fg,
                 background=win)
    for w in ("TCheckbutton", "TRadiobutton"):
        st.map(w, background=[("active", win)],
               indicatorbackground=[("disabled", c("entry_disabled")),
                                    ("pressed", c("chk_pressed"))])
    st.configure("TLabelframe", background=win, bordercolor=c("frame_border"), lightcolor=win,
                 darkcolor=win)
    st.configure("TLabelframe.Label", background=win, foreground=fg)
    st.configure("TNotebook", background=win, bordercolor=border, lightcolor=win,
                 darkcolor=win)
    st.configure("TNotebook.Tab", background=c("nb_tab"), foreground=fg, bordercolor=border,
                 lightcolor=c("nb_tab"), padding=(10, 3))
    st.map("TNotebook.Tab", background=[("selected", win)],
           lightcolor=[("selected", win)])
    _slim_scrollbars(root, st)
    _fancy_checks(root, st)
    st.configure("Treeview", background=c("tree_bg"), fieldbackground=c("tree_bg"),
                 foreground=c("tree_fg"), bordercolor=border, lightcolor=c("tree_bg"),
                 darkcolor=c("tree_bg"))
    st.map("Treeview", background=[("selected", c("tree_sel"))],
           foreground=[("selected", c("tree_sel_fg"))])
    st.configure("TPanedwindow", background=win)
    st.configure("Sash", sashthickness=5, gripcount=0, background=win)

    root.bind_class("Toplevel", "<Map>", lambda e: dark_titlebar(e.widget), add="+")
    root.bind("<Map>", lambda e: dark_titlebar(root) if e.widget is root else None, add="+")
    root.update_idletasks()
    dark_titlebar(root)


SB = 10  # scrollbar thickness in pixels


def _pill(length, thick, color, vertical, track):
    """Rounded thumb image (drawn 4x larger, then smoothed down)."""
    from PIL import Image, ImageDraw
    k = 4
    w, h = (thick, length) if vertical else (length, thick)
    img = Image.new("RGBA", (w * k, h * k), track)
    m = 2 * k  # gap between thumb and track edge
    box = (m, m, w * k - m - 1, h * k - m - 1)
    r = (min(w, h) * k - 2 * m) // 2
    ImageDraw.Draw(img).rounded_rectangle(box, radius=r, fill=color)
    return img.resize((w, h), Image.LANCZOS)


def _slim_scrollbars(root, st):
    """Thin scrollbars without arrows: a rounded thumb on a flat track."""
    from PIL import Image, ImageTk
    track = c("sb_track")
    keep = root.__dict__.setdefault("_sb_images", [])
    for orient, vertical in (("Vertical", True), ("Horizontal", False)):
        imgs = [ImageTk.PhotoImage(_pill(28, SB, c(k), vertical, track), master=root)
                for k in ("sb_thumb", "sb_hover", "sb_press")]
        trough = ImageTk.PhotoImage(Image.new("RGBA", (SB, SB), track), master=root)
        keep.extend(imgs + [trough])
        name = f"Slim.{orient}"
        border = (0, 7, 0, 7) if vertical else (7, 0, 7, 0)  # keep the rounded ends
        if f"{name}.thumb" not in st.element_names():
            st.element_create(f"{name}.trough", "image", trough, border=0, sticky="nsew")
            st.element_create(f"{name}.thumb", "image", imgs[0], ("pressed", imgs[2]),
                              ("active", imgs[1]), border=border,
                              sticky="ns" if vertical else "ew")
        st.layout(f"{orient}.TScrollbar", [
            (f"{name}.trough", {"sticky": "ns" if vertical else "ew", "children": [
                (f"{name}.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure(f"{orient}.TScrollbar", width=SB, arrowsize=SB)


def _check_img(kind, on, disabled=False):
    """Checkbox / radio indicator in the data table's design (data_grid._draw_check):
    a square 13px box with a thin border, the box colour inside, and a blue tick when
    on; radios use the same colours with a blue dot. 14px high, +4px gap on the right."""
    from PIL import Image, ImageDraw
    n, gap = 14, 4
    border, bg, mark = c("chk_border"), c("chk_bg"), c("chk_mark")
    if kind == "check":
        img = Image.new("RGBA", (n + gap, n), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 12, 12), fill=bg, outline=border)  # same box as the table
        if on:  # same tick as the table: (cx-4, cy) -> (cx-1, cy+3) -> (cx+4, cy-3)
            d.line([(2, 6), (5, 9), (10, 3)], fill=mark, width=2)
    else:
        k = 4  # circles are drawn 4x larger and smoothed
        img = Image.new("RGBA", ((n + gap) * k, n * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((0, 0, 13 * k - 1, 13 * k - 1), fill=bg, outline=border, width=k)
        if on:
            r, cx = 3.2 * k, 6.5 * k
            d.ellipse((cx - r, cx - r, cx + r, cx + r), fill=mark)
        img = img.resize((n + gap, n), Image.LANCZOS)
    if disabled:
        img.putalpha(img.getchannel("A").point(lambda a: a * 50 // 100))
    return img


def _fancy_checks(root, st):
    """Rounded checkboxes with a tick and round radio buttons, in theme colours."""
    from PIL import ImageTk
    keep = root.__dict__.setdefault("_ck_images", [])
    for kind, widget in (("check", "Checkbutton"), ("radio", "Radiobutton")):
        imgs = {key: ImageTk.PhotoImage(_check_img(kind, on, dis), master=root)
                for key, on, dis in (("off", False, False), ("on", True, False),
                                     ("off_dis", False, True), ("on_dis", True, True))}
        keep.extend(imgs.values())
        el = f"Fancy.{widget}.indicator"
        if el not in st.element_names():
            st.element_create(el, "image", imgs["off"],
                              ("disabled", "selected", imgs["on_dis"]),
                              ("disabled", imgs["off_dis"]),
                              ("selected", imgs["on"]), sticky="")
        st.layout(f"T{widget}", [(f"{widget}.padding", {"sticky": "nswe", "children": [
            (el, {"side": "left", "sticky": ""}),
            (f"{widget}.focus", {"side": "left", "sticky": "w", "children": [
                (f"{widget}.label", {"sticky": "nswe"})]})]})])


def autohide(sb):
    """Scroll command for a grid-placed scrollbar that hides it while everything fits."""
    def set_(lo, hi):
        lo, hi = float(lo), float(hi)
        try:
            if lo <= 0.0 and hi >= 1.0:
                sb.grid_remove()
            else:
                sb.grid()
            sb.set(lo, hi)
        except Exception:
            pass
    return set_


def dark_titlebar(win):
    """Windows 10 (20H1+) / 11: dark title bar for a window."""
    if not is_dark() or getattr(win, "_dark_tb", False):
        return
    try:
        if win.winfo_toplevel() is not win:
            return
        if win.wm_overrideredirect():  # popups / tooltips have no title bar
            return
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        value = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new id, old id)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
        win._dark_tb = True
        # nudge Windows to repaint the caption in the new colour
        # SWP_NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED: never steal the focus
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0037)
    except Exception:
        pass
