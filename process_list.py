"""Tools > Process List: the server's SHOW FULL PROCESSLIST, with Refresh and Kill Process.

The window keeps its own connection (it shows up in the list as "this window").
Kill Process runs KILL <id> for every selected row: the client is disconnected and any
running statement is stopped. Right-click also offers Kill Query (KILL QUERY <id>), which
stops only the running statement and keeps the client connected.
"""
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import theme
from data_grid import DataGrid

COLUMNS = [("Id", 80, "e"), ("User", 120, "w"), ("Host", 220, "w"), ("db", 100, "w"),
           ("Command", 90, "w"), ("Time", 70, "e"), ("State", 160, "w"), ("Info", 420, "w")]
NUMERIC = {"Id", "Time"}


class ProcessListDialog(tk.Toplevel):
    def __init__(self, master, connect_fn, own_ids=(), title_suffix=""):
        """connect_fn() -> new pymysql connection; own_ids: thread ids of this app's
        connections (marked, and killing them asks twice)."""
        super().__init__(master)
        self.withdraw()
        self.title("Server Processlist" + (f" - {title_suffix}" if title_suffix else ""))
        self.transient(master)
        self.configure(bg=theme.c("win"))
        self.minsize(700, 360)
        self.connect_fn = connect_fn
        self.own_ids = set(own_ids)
        self.conn = None
        self._closed = False
        self.my_id = None
        self.rows = []
        self._jobs = queue.Queue()
        self._lock = threading.Lock()
        self._busy = False

        frm = ttk.Frame(self, padding=(8, 6, 8, 8))
        frm.pack(fill="both", expand=True)
        # same table as the query result panel (fonts, rows, grid lines, checkboxes)
        self.grid = DataGrid(frm, toolbar=False, on_menu=self._menu,
                             on_state=self._update_buttons, row_fg=self._row_fg)
        self.grid.pack(fill="both", expand=True)
        self.grid.show_message("Loading...")
        c = self.grid.canvas
        c.bind("<Delete>", lambda e: (self.kill(), "break")[1])
        c.bind("<F5>", lambda e: (self.refresh(), "break")[1])
        c.bind("<Return>", lambda e: "break")
        c.bind("<Control-a>", lambda e: (self.grid.checked.update(self.grid.view),
                                         self.grid.redraw(), "break")[2])

        bar = ttk.Frame(frm)
        bar.pack(fill="x", pady=(10, 0))
        self.refresh_btn = ttk.Button(bar, text="Refresh", width=14, command=self.refresh)
        self.refresh_btn.pack(side="left")
        self.status = ttk.Label(bar, text="", foreground=theme.c("muted"))
        self.status.pack(side="left", padx=12)
        ttk.Button(bar, text="OK", width=14, command=self.destroy).pack(side="right")
        self.kill_btn = ttk.Button(bar, text="Kill Process", width=14, command=self.kill)
        self.kill_btn.pack(side="right", padx=(0, 8))

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<F5>", lambda e: self.refresh())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.update_idletasks()
        w, h = 1060, 680
        x = master.winfo_rootx() + max((master.winfo_width() - w) // 2, 0)
        y = master.winfo_rooty() + max((master.winfo_height() - h) // 3, 0)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.grid.canvas.focus_set()
        self._update_buttons()
        self._poll()
        self.refresh()

    # ----- background work -----
    def _run(self, work, done):
        def target():
            try:
                with self._lock:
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

    def _cursor(self):
        """Cursor on this window's connection (reconnects if it was dropped)."""
        if self._closed:
            raise RuntimeError("The window was closed.")
        if self.conn is None:
            self.conn = self.connect_fn()
            if self._closed:  # closed while connecting: don't keep it open
                conn, self.conn = self.conn, None
                self._close(conn)
                raise RuntimeError("The window was closed.")
            with self.conn.cursor() as cur:
                cur.execute("SELECT CONNECTION_ID()")
                self.my_id = int(cur.fetchone()[0])
        else:
            self.conn.ping(reconnect=True)
        return self.conn.cursor()

    def _on_destroy(self, e):
        if e.widget is not self:
            return
        self._closed = True
        conn, self.conn = self.conn, None
        if conn:
            threading.Thread(target=lambda: self._close(conn), daemon=True).start()

    @staticmethod
    def _close(conn):
        try:
            conn.close()
        except Exception:
            pass

    @staticmethod
    def _error_text(err):
        args = getattr(err, "args", ())
        return f"Error {args[0]}: {args[1]}" if len(args) > 1 else str(err)

    # ----- refresh -----
    def refresh(self):
        if self._busy:
            return
        self._busy = True
        self.refresh_btn.state(["disabled"])
        self.status.configure(text="Loading...")

        def work():
            with self._cursor() as cur:
                cur.execute("SHOW FULL PROCESSLIST")
                return [tuple(r[:8]) + (None,) * (8 - len(r[:8])) for r in cur.fetchall()]

        def done(rows, err):
            self._busy = False
            try:
                self.refresh_btn.state(["!disabled"])
            except tk.TclError:
                return
            if err:
                self.conn = None  # reconnect next time
                self.status.configure(text="Could not load the process list")
                messagebox.showerror("Process List", self._error_text(err), parent=self)
                return
            self.rows = rows
            self._fill()
        self._run(work, done)

    def _row_fg(self, raw):
        r = self.rows[raw]
        pid = int(r[0])
        if pid == self.my_id or pid in self.own_ids:
            return theme.c("link")      # MySQLCraft's own connections
        if r[4] == "Query":
            return theme.c("warn")      # running a statement
        return None

    def _fill(self):
        rows = [tuple(" ".join(str(v).split()) if k == 7 and v is not None else v
                      for k, v in enumerate(r)) for r in self.rows]
        self.rows = rows
        if self.grid.columns:
            self.grid.replace_rows(rows)  # keeps sort, scroll and ticks (by Id)
        else:
            self.grid.set_result([c for c, *_ in COLUMNS], rows,
                                 [c in NUMERIC for c, *_ in COLUMNS])
        running = sum(1 for r in self.rows if r[4] == "Query")
        self.status.configure(text=f"{len(self.rows)} process(es), {running} running a query"
                              "   (blue = MySQLCraft's own connections)")
        self._update_buttons()

    def _targets(self):
        """Ids of the ticked rows, or of the selected row when none is ticked."""
        g = getattr(self, "grid", None)
        if g is None or not g.columns:
            return []
        return [int(self.rows[i][0]) for i in g._selected_or_checked()]

    # ----- kill -----
    def _update_buttons(self):
        if not hasattr(self, "kill_btn"):
            return
        try:
            n = len(self.grid.checked)
            self.kill_btn.configure(text=f"Kill Process ({n})" if n > 1 else "Kill Process")
            self.kill_btn.state(["!disabled"] if self._targets() else ["disabled"])
        except tk.TclError:
            pass

    def kill(self, query_only=False):
        ids = self._targets()
        if not ids or self._busy:
            return
        what = "Kill Query" if query_only else "Kill Process"
        row = {int(r[0]): r for r in self.rows}
        lines = [f"  {i}  {row[i][1]}@{row[i][2]}  {row[i][3] or ''}  {row[i][4]}"
                 for i in ids[:10] if i in row]
        more = f"\n  ...and {len(ids) - 10} more" if len(ids) > 10 else ""
        effect = ("The running statement is stopped; the client stays connected." if query_only
                  else "The client is disconnected and any running statement is stopped.")
        if not messagebox.askyesno(
                what, f"{what} for {len(ids)} process(es)?\n\n" + "\n".join(lines) + more +
                f"\n\n{effect}", icon="warning", parent=self):
            return
        own = [i for i in ids if i in self.own_ids]
        if own and not messagebox.askyesno(
                what, "Some of these are MySQLCraft's own connections "
                f"({', '.join(map(str, own))}).\nQuery tabs using them will need to "
                "reconnect. Continue?", icon="warning", parent=self):
            return
        if self.my_id in ids:
            ids.remove(self.my_id)  # never kill the connection this window uses
        if not ids:
            return
        self._busy = True
        self.kill_btn.state(["disabled"])
        self.status.configure(text="Killing...")
        verb = "KILL QUERY" if query_only else "KILL"

        def work():
            failed = []
            with self._cursor() as cur:
                for i in ids:
                    try:
                        cur.execute(f"{verb} {int(i)}")
                    except Exception as ex:
                        failed.append((i, self._error_text(ex)))
            return failed

        def done(failed, err):
            self._busy = False
            try:
                self.winfo_exists()
            except tk.TclError:
                return
            if err:
                self.conn = None
                messagebox.showerror(what, self._error_text(err), parent=self)
            elif failed:
                messagebox.showerror(
                    what, f"{len(ids) - len(failed)} of {len(ids)} killed.\n\n" +
                    "\n".join(f"{i}: {m}" for i, m in failed) +
                    ("\n\nKilling other users' processes needs the PROCESS / "
                     "CONNECTION_ADMIN (or SUPER) privilege." if any(
                         "1095" in m for _, m in failed) else ""), parent=self)
            self.refresh()
        self._run(work, done)

    def _menu(self, e):
        if not self._targets():
            return
        m = tk.Menu(self, tearoff=False)
        m.add_command(label="Kill Process", accelerator="Del", command=self.kill)
        m.add_command(label="Kill Query (keep connection)",
                      command=lambda: self.kill(query_only=True))
        m.add_separator()
        m.add_command(label="Copy Info (SQL)", command=self._copy_info)
        m.add_command(label="Refresh", accelerator="F5", command=self.refresh)
        m.tk_popup(e.x_root, e.y_root)

    def _copy_info(self):
        row = {int(r[0]): r for r in self.rows}
        text = "\n".join(str(row[i][7] or "") for i in self._targets() if i in row)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.configure(text="Info copied")
