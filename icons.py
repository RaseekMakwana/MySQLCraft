"""All app icons, drawn in code with Pillow in a flat style (solid colours, no shading).

Each icon is drawn at 4x size and scaled down with LANCZOS, which gives smooth
anti-aliased edges at 16/24 px. No image files are needed at runtime.

    icons.tk("run", 24)      -> ImageTk.PhotoImage for widgets
    icons.image("app", 256)  -> PIL.Image (used for app.ico / window icon)

Run this file directly to regenerate app.ico and keygen.ico for the .exe builds.
"""
import os

from PIL import Image, ImageChops, ImageDraw

SS = 4  # supersampling factor

# palette (flat, Material-style; one solid colour per shape, no shading)
BLUE, BLUE_L = "#1e88e5", "#90caf9"
GREEN = "#43a047"
RED, RED_L = "#e53935", "#ef9a9a"
GOLD = "#f9a825"
AMBER, AMBER_D = "#ffc107", "#ffb300"
SLATE, SLATE_L = "#607d8b", "#b0bec5"
PURPLE = "#7e57c2"
BROWN = "#6d4c41"
WHITE = "#ffffff"
CLEAR = (0, 0, 0, 0)


class _Pen:
    """Draws on a supersampled canvas using coordinates in output pixels.

    cut_* calls punch transparent holes, so shapes stay flat on any background."""

    def __init__(self, size):
        self.size = size
        self.img = Image.new("RGBA", (size * SS, size * SS), CLEAR)
        self.d = ImageDraw.Draw(self.img)

    def _p(self, pts):
        return [v * SS for v in pts]

    def _cut(self, draw):
        """Punch a transparent hole now: it cuts what is already drawn, not what comes later."""
        m = Image.new("L", self.img.size, 255)
        draw(ImageDraw.Draw(m))
        self.img.putalpha(ImageChops.darker(self.img.getchannel("A"), m))

    def rect(self, box, fill=None, outline=None, width=1, radius=0):
        self.d.rounded_rectangle(self._p(box), radius=radius * SS, fill=fill,
                                 outline=outline, width=int(width * SS))

    def ellipse(self, box, fill=None, outline=None, width=1):
        self.d.ellipse(self._p(box), fill=fill, outline=outline, width=int(width * SS))

    def poly(self, pts, fill=None, outline=None, width=1):
        flat = [v * SS for xy in pts for v in xy]
        self.d.polygon(flat, fill=fill, outline=outline, width=int(width * SS))

    def line(self, pts, fill, width=1):
        flat = [v * SS for xy in pts for v in xy]
        self.d.line(flat, fill=fill, width=int(width * SS), joint="curve")

    def arc(self, box, start, end, fill, width=1):
        self.d.arc(self._p(box), start, end, fill=fill, width=int(width * SS))

    # transparent cut-outs (applied in done())
    def cut_ellipse(self, box):
        self._cut(lambda d: d.ellipse(self._p(box), fill=0))

    def cut_rect(self, box, radius=0):
        self._cut(lambda d: d.rounded_rectangle(self._p(box), radius=radius * SS, fill=0))

    def cut_line(self, pts, width=1):
        self._cut(lambda d: d.line([v * SS for xy in pts for v in xy], fill=0, width=int(width * SS)))

    def cut_arc(self, box, start, end, width=1):
        self._cut(lambda d: d.arc(self._p(box), start, end, fill=0, width=int(width * SS)))

    def done(self):
        return self.img.resize((self.size, self.size), Image.LANCZOS)


# ---------------- shared shapes ----------------
def _cylinder(p, x0, y0, x1, y1, color, gap=None):
    """Flat database: one solid silhouette split into discs by thin gaps.
    gap=None cuts transparent gaps; a colour paints them instead."""
    eh = (x1 - x0) * 0.34
    p.ellipse((x0, y0, x1, y0 + eh), fill=color)
    p.rect((x0, y0 + eh / 2, x1, y1 - eh / 2), fill=color)
    p.ellipse((x0, y1 - eh, x1, y1), fill=color)
    w = max(0.9, (x1 - x0) / 13)
    for f in (0.40, 0.68):
        y = y0 + (y1 - y0) * f
        box = (x0 - 1, y - eh / 2, x1 + 1, y + eh / 2)
        if gap is None:
            p.cut_arc(box, 0, 180, width=w)
        else:
            p.arc(box, 0, 180, fill=gap, width=w)
    # rim of the top disc
    box = (x0 + w * 1.2, y0 + w * 0.9, x1 - w * 1.2, y0 + eh - w * 0.4)
    if gap is None:
        p.cut_arc(box, 0, 180, width=w * 0.8)
    else:
        p.arc(box, 0, 180, fill=gap, width=w * 0.8)


def _badge(p, cx, cy, r, color, plus=True):
    """Solid round badge, separated from the icon below by a transparent ring."""
    g = max(1.0, r * 0.28)
    p.cut_ellipse((cx - r - g, cy - r - g, cx + r + g, cy + r + g))
    p.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
    return cx, cy, r


def _badge_plus(p, cx, cy, r, color):
    _badge(p, cx, cy, r, color)
    t, w = r * 0.55, max(1.2, r * 0.30)
    p.line([(cx - t, cy), (cx + t, cy)], fill=WHITE, width=w)
    p.line([(cx, cy - t), (cx, cy + t)], fill=WHITE, width=w)


def _grid_sheet(p, s, color, tint, cols=(0.40, 0.68)):
    """Flat table: solid header bar, white body, thin coloured grid lines."""
    m, top, bot = s * .06, s * .14, s * .88
    bw = max(1.0, s / 16)
    p.rect((m, top, s - m, bot), fill=color, radius=s / 10)
    p.rect((m + bw, s * .36, s - m - bw, bot - bw), fill=WHITE, radius=s / 18)
    for f in (0.55, 0.72):
        p.line([(m + bw, s * f), (s - m - bw, s * f)], fill=tint, width=s / 20)
    for f in cols:
        p.line([(s * f, s * .36), (s * f, bot - bw)], fill=tint, width=s / 20)


def _folder(p, s, color=AMBER, back=AMBER_D):
    """Flat folder: back panel with tab, front panel."""
    p.poly([(s * .06, s * .16), (s * .40, s * .16), (s * .50, s * .26), (s * .94, s * .26),
            (s * .94, s * .84), (s * .06, s * .84)], fill=back)
    p.rect((s * .06, s * .34, s * .94, s * .86), fill=color, radius=s / 14)


# ---------------- icon drawings ----------------
def _app(s):
    p = _Pen(s)
    p.rect((s * .04, s * .04, s * .96, s * .96), fill=BLUE, radius=s * .2)
    _cylinder(p, s * .22, s * .18, s * .64, s * .80, WHITE, gap=BLUE)
    p.poly([(s * .70, s * .34), (s * .52, s * .62), (s * .64, s * .62), (s * .58, s * .86),
            (s * .82, s * .52), (s * .69, s * .52), (s * .78, s * .34)], fill="#ffca28")
    return p.done()


def _key_shape(p, s, fill, scale=1.0, offset=(0, 0), hole=None):
    ox, oy = offset
    k = lambda x, y: (ox + x * s * scale, oy + y * s * scale)
    cx, cy = k(0.33, 0.40)
    r = 0.22 * s * scale
    p.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
    p.poly([k(0.47, 0.49), k(0.54, 0.42), k(0.92, 0.80), k(0.85, 0.87)], fill=fill)
    p.poly([k(0.69, 0.71), k(0.76, 0.64), k(0.86, 0.74), k(0.79, 0.81)], fill=fill)
    p.poly([k(0.79, 0.59), k(0.85, 0.53), k(0.92, 0.60), k(0.86, 0.66)], fill=fill)
    hr = r * 0.40
    hb = (cx - hr - r * .15, cy - hr - r * .15, cx + hr - r * .15, cy + hr - r * .15)
    if hole is None:
        p.cut_ellipse(hb)
    else:
        p.ellipse(hb, fill=hole)


def _keygen(s):
    p = _Pen(s)
    p.rect((s * .04, s * .04, s * .96, s * .96), fill=BROWN, radius=s * .2)
    _key_shape(p, s, GOLD, scale=0.9, offset=(s * .05, s * .05), hole=BROWN)
    return p.done()


def _key(s):
    p = _Pen(s)
    _key_shape(p, s, GOLD)
    return p.done()


def _run(s):
    p = _Pen(s)
    p.ellipse((s * .06, s * .06, s * .94, s * .94), fill=GREEN)
    p.poly([(s * .40, s * .28), (s * .40, s * .72), (s * .74, s * .50)], fill=WHITE)
    return p.done()


def _connect(s):
    p = _Pen(s)
    _cylinder(p, s * .10, s * .08, s * .66, s * .88, SLATE)
    _badge_plus(p, s * .73, s * .73, s * .21, GREEN)
    return p.done()


def _db(s):
    p = _Pen(s)
    _cylinder(p, s * .16, s * .08, s * .84, s * .92, SLATE)
    return p.done()


def _filter(s):
    p = _Pen(s)
    p.poly([(s * .08, s * .14), (s * .92, s * .14), (s * .60, s * .52), (s * .60, s * .84),
            (s * .40, s * .94), (s * .40, s * .52)], fill=BLUE)
    return p.done()


def _refresh(s):
    p = _Pen(s)
    p.arc((s * .14, s * .14, s * .86, s * .86), 30, 300, fill=GREEN, width=s * .14)
    p.poly([(s * .56, s * .02), (s * .95, s * .20), (s * .62, s * .44)], fill=GREEN)
    return p.done()


def _clone(s):
    p = _Pen(s)
    p.rect((s * .06, s * .06, s * .62, s * .66), outline=SLATE, width=s / 12, radius=s / 10)
    g = s * .07
    p.cut_rect((s * .32 - g, s * .32 - g, s * .94 + g, s * .94 + g), radius=s / 8)
    p.rect((s * .32, s * .32, s * .94, s * .94), fill=BLUE, radius=s / 10)
    c, t = s * .63, s * .17
    p.line([(c - t, c), (c + t, c)], fill=WHITE, width=s / 9)
    p.line([(c, c - t), (c, c + t)], fill=WHITE, width=s / 9)
    return p.done()


def _delete(s):
    p = _Pen(s)
    p.rect((s * .38, s * .04, s * .62, s * .18), fill=RED, radius=s / 20)
    p.rect((s * .10, s * .14, s * .90, s * .25), fill=RED, radius=s / 24)
    p.poly([(s * .18, s * .30), (s * .82, s * .30), (s * .76, s * .94), (s * .24, s * .94)], fill=RED)
    p.cut_rect((s * .44, s * .08, s * .56, s * .14))
    for x in (.38, .50, .62):
        p.cut_line([(s * x, s * .42), (s * x, s * .82)], width=s / 14)
    return p.done()


def _arrow(s, left):
    return _arrow_c(s, left, "#546e7a")


def _close(s, color="#546e7a"):
    p = _Pen(s)
    m = s * .25
    p.line([(m, m), (s - m, s - m)], fill=color, width=s / 7)
    p.line([(s - m, m), (m, s - m)], fill=color, width=s / 7)
    return p.done()


def _plus_c(s, color):
    p = _Pen(s)
    m, c = s * .2, s / 2
    p.line([(m, c), (s - m, c)], fill=color, width=s / 7)
    p.line([(c, m), (c, s - m)], fill=color, width=s / 7)
    return p.done()


def _plus(s):
    return _plus_c(s, BLUE)


# ----- database browser -----
def _server(s):
    p = _Pen(s)
    for y0 in (.08, .54):
        p.rect((s * .10, s * y0, s * .90, s * (y0 + .38)), fill=SLATE, radius=s / 10)
        p.cut_rect((s * .22, s * (y0 + .15), s * .56, s * (y0 + .23)), radius=s / 30)
        p.ellipse((s * .66, s * (y0 + .12), s * .80, s * (y0 + .26)), fill="#66bb6a")
    return p.done()


def _table(s):
    p = _Pen(s)
    _grid_sheet(p, s, BLUE, BLUE_L)
    return p.done()


def _view(s):
    p = _Pen(s)
    _grid_sheet(p, s, GREEN, "#a5d6a7")
    return p.done()


def _result(s):
    p = _Pen(s)
    _grid_sheet(p, s, RED, RED_L)
    return p.done()


def _tables_folder(s):
    p = _Pen(s)
    _folder(p, s)
    return p.done()


def _columns_folder(s):
    p = _Pen(s)
    _folder(p, s)
    return p.done()


def _indexes_folder(s):
    p = _Pen(s)
    _folder(p, s)
    return p.done()


def _column(s):
    p = _Pen(s)
    bw = max(1.0, s / 14)
    p.rect((s * .26, s * .06, s * .74, s * .94), fill=RED, radius=s / 10)
    p.rect((s * .26 + bw, s * .30, s * .74 - bw, s * .94 - bw), fill=WHITE, radius=s / 18)
    for y in (.50, .66, .80):
        p.line([(s * .36, s * y), (s * .64, s * y)], fill=RED_L, width=s / 16)
    return p.done()


def _index(s):
    p = _Pen(s)
    p.ellipse((s * .10, s * .10, s * .90, s * .90), fill=PURPLE)
    p.poly([(s * .55, s * .20), (s * .32, s * .56), (s * .48, s * .56), (s * .44, s * .82),
            (s * .69, s * .44), (s * .53, s * .44)], fill=WHITE)
    return p.done()


def _query(s):
    p = _Pen(s)
    p.poly([(s * .12, s * .04), (s * .60, s * .04), (s * .80, s * .24), (s * .80, s * .96),
            (s * .12, s * .96)], fill=SLATE)
    for i, w in enumerate((.36, .44, .30)):
        y = .34 + i * .16
        p.cut_line([(s * .24, s * y), (s * (.24 + w), s * y)], width=s / 12)
    _badge(p, s * .76, s * .76, s * .22, GREEN)
    p.poly([(s * .70, s * .65), (s * .70, s * .87), (s * .88, s * .76)], fill=WHITE)
    return p.done()


def _messages(s):
    p = _Pen(s)
    p.ellipse((s * .06, s * .06, s * .94, s * .94), fill=BLUE)
    p.ellipse((s * .43, s * .20, s * .57, s * .34), fill=WHITE)
    p.rect((s * .43, s * .42, s * .57, s * .80), fill=WHITE, radius=s / 20)
    return p.done()


def _clear(s):
    p = _Pen(s)
    p.ellipse((s * .04, s * .04, s * .96, s * .96), fill="#9e9e9e")
    m = s * .32
    p.line([(m, m), (s - m, s - m)], fill=WHITE, width=s / 7)
    p.line([(s - m, m), (m, s - m)], fill=WHITE, width=s / 7)
    return p.done()


def _arrow_c(s, left, color):
    p = _Pen(s)
    a, b = (s * .70, s * .30) if left else (s * .30, s * .70)
    p.poly([(a, s * .18), (a, s * .82), (b, s * .50)], fill=color)
    return p.done()


def _settings(s, color="#78909c"):
    import math
    p = _Pen(s)
    cx = cy = s / 2
    r_out, r_in = s * .46, s * .34
    teeth = 8
    pts = []
    for i in range(teeth * 4):
        ang = 2 * math.pi * i / (teeth * 4)
        r = r_out if (i % 4) in (0, 1) else r_in
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    p.poly(pts, fill=color)
    p.ellipse((cx - s * .30, cy - s * .30, cx + s * .30, cy + s * .30), fill=color)
    p.cut_ellipse((cx - s * .13, cy - s * .13, cx + s * .13, cy + s * .13))
    return p.done()


def _circle_sign(s, color, plus):
    p = _Pen(s)
    p.ellipse((s * .06, s * .06, s * .94, s * .94), fill=color)
    m, c = s * .28, s / 2
    p.line([(m, c), (s - m, c)], fill=WHITE, width=s / 9)
    if plus:
        p.line([(c, m), (c, s - m)], fill=WHITE, width=s / 9)
    return p.done()


def _updown(s, up, color):
    p = _Pen(s)
    if up:
        p.poly([(s * .18, s * .66), (s * .82, s * .66), (s * .50, s * .30)], fill=color)
    else:
        p.poly([(s * .18, s * .34), (s * .82, s * .34), (s * .50, s * .70)], fill=color)
    return p.done()


_DRAW = {
    "add_row": lambda s: _circle_sign(s, BLUE, True),
    "remove_row": lambda s: _circle_sign(s, RED, False),
    "up": lambda s: _updown(s, True, BLUE), "down": lambda s: _updown(s, False, BLUE),
    "prev_light": lambda s: _arrow_c(s, True, "#c8c8c8"),
    "next_light": lambda s: _arrow_c(s, False, "#c8c8c8"),
    "close_light": lambda s: _close(s, "#c8c8c8"),
    "settings": _settings, "settings_light": lambda s: _settings(s, "#cfd8dc"),
    "query": _query, "result": _result, "messages": _messages, "clear": _clear,
    "close_white": lambda s: _close(s, WHITE), "plus_white": lambda s: _plus_c(s, WHITE),
    "app": _app, "keygen": _keygen, "run": _run, "connect": _connect, "db": _db,
    "filter": _filter, "refresh": _refresh, "clone": _clone, "delete": _delete,
    "prev": lambda s: _arrow(s, True), "next": lambda s: _arrow(s, False),
    "close": _close, "close_hot": lambda s: _close(s, RED), "close_active": lambda s: _close(s, BLUE),
    "plus": _plus, "server": _server, "table": _table, "folder_tables": _tables_folder,
    "view": _view, "folder_columns": _columns_folder, "column": _column, "key": _key,
    "folder_indexes": _indexes_folder, "index": _index,
}
_cache = {}


def image(name, size):
    """PIL image of an icon."""
    return _DRAW[name](size)


def tk(name, size=16):
    """Tk PhotoImage of an icon (cached; Tk must already be running)."""
    import tkinter
    from PIL import ImageTk
    key = (name, size, id(tkinter._default_root))
    if key not in _cache:
        _cache[key] = ImageTk.PhotoImage(image(name, size))
    return _cache[key]


def set_window_icon(root):
    """Title bar + taskbar icon for the main window and all its dialogs."""
    try:
        root.iconphoto(True, tk("app", 64), tk("app", 32), tk("app", 16))
    except Exception:
        pass


def write_ico(name, path):
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    big = image(name, 256)
    big.save(path, format="ICO", sizes=[(n, n) for n in sizes],
             append_images=[image(name, n) for n in sizes[:-1]])


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    write_ico("app", os.path.join(here, "app.ico"))
    write_ico("keygen", os.path.join(here, "keygen.ico"))
    print("wrote app.ico and keygen.ico")
