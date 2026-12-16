"""DBCL Key Generator - FOR YOU ONLY, never give this to customers.

Window:  keygen.exe  (or: python keygen.py)
CLI:     python keygen.py 2026-12-31 [--name "Customer Name"]

Enter the date the software should work until, click Generate Key, and send
the key (DBCL-YYYY-XXXX-XXXX-XXXX) to the customer. Every key generated is
logged to generated_keys.csv next to this program.
"""
import csv
import datetime as dt
import os
import sys

import license_core as lic

DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%Y/%m/%d")


def parse_date(text):
    text = text.strip()
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError("Enter the date as DD-MM-YYYY (for example 31-12-2026).")


def log_path():
    base = os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                           else os.path.abspath(__file__))
    return os.path.join(base, "generated_keys.csv")


def log_key(expires, name, key):
    path = log_path()
    new = not os.path.exists(path)
    try:
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["generated_at", "valid_until", "customer_name", "product_key"])
            w.writerow([dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        expires.isoformat(), name, key])
    except OSError:
        return False
    return True


def issued_keys():
    """All keys already in the log, so a key is never handed out twice."""
    try:
        with open(log_path(), newline="", encoding="utf-8") as f:
            return {row["product_key"] for row in csv.DictReader(f)}
    except (OSError, KeyError):
        return set()


def add_months(d, months):
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return dt.date(y, m, day)
        except ValueError:
            continue


def gui():
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("DBCL Key Generator")
    try:
        import icons
        root.iconphoto(True, icons.tk("keygen", 64), icons.tk("keygen", 32), icons.tk("keygen", 16))
    except Exception:
        pass
    root.resizable(False, False)
    f = ttk.Frame(root, padding=18)
    f.pack(fill="both", expand=True)

    ttk.Label(f, text="Product Key Generator", font=("Segoe UI", 13, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

    v_date = tk.StringVar(value=dt.date(dt.date.today().year, 12, 31).strftime("%d-%m-%Y"))
    v_name, v_key = tk.StringVar(), tk.StringVar()

    ttk.Label(f, text="Valid until (date)").grid(row=1, column=0, sticky="w", pady=4)
    date_row = ttk.Frame(f)
    date_row.grid(row=1, column=1, columnspan=2, sticky="w", padx=(10, 0))
    e_date = ttk.Entry(date_row, textvariable=v_date, width=14, font=("Segoe UI", 11))
    e_date.pack(side="left")
    ttk.Label(date_row, text="DD-MM-YYYY", foreground="#777").pack(side="left", padx=(8, 0))

    quick = ttk.Frame(f)
    quick.grid(row=2, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=(2, 8))

    def set_date(d):
        v_date.set(d.strftime("%d-%m-%Y"))

    today = dt.date.today()
    for text, fn in [("+1 Month", lambda: add_months(today, 1)),
                     ("+6 Months", lambda: add_months(today, 6)),
                     ("+1 Year", lambda: add_months(today, 12)),
                     ("31 Dec this year", lambda: dt.date(today.year, 12, 31)),
                     ("31 Dec next year", lambda: dt.date(today.year + 1, 12, 31))]:
        ttk.Button(quick, text=text, command=lambda fn=fn: set_date(fn())).pack(
            side="left", padx=(0, 4))

    ttk.Label(f, text="Customer name").grid(row=3, column=0, sticky="w", pady=4)
    ttk.Entry(f, textvariable=v_name, width=34).grid(row=3, column=1, columnspan=2,
                                                     sticky="we", padx=(10, 0))
    ttk.Label(f, text="Optional. If filled, the key only works with this exact name.",
              foreground="#777").grid(row=4, column=1, columnspan=2, sticky="w", padx=(10, 0))

    gen_btn = ttk.Button(f, text="Generate Key")
    gen_btn.grid(row=5, column=1, sticky="w", padx=(10, 0), pady=(14, 8))

    ttk.Label(f, text="Product key").grid(row=6, column=0, sticky="w", pady=4)
    out = tk.Entry(f, textvariable=v_key, width=30, font=("Consolas", 15, "bold"),
                   state="readonly", readonlybackground="#f4f8fb", fg="#0b5394",
                   relief="solid", bd=1, justify="center")
    out.grid(row=6, column=1, columnspan=2, sticky="we", padx=(10, 0), ipady=6)
    info = ttk.Label(f, text="", foreground="#555")
    info.grid(row=7, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=(4, 0))

    btns = ttk.Frame(f)
    btns.grid(row=8, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=(10, 0))

    def generate(_=None):
        try:
            expires = parse_date(v_date.get())
            if expires < dt.date.today():
                if not messagebox.askyesno("Key Generator", f"{expires:%d %b %Y} is in the "
                                           "past, so the key will already be expired.\n\n"
                                           "Generate anyway?"):
                    return
            name = " ".join(v_name.get().split())
            key = lic.make_key(expires, name, exclude=issued_keys())
        except ValueError as ex:
            messagebox.showerror("Key Generator", str(ex))
            e_date.focus_set()
            return
        # self-check: the key must pass the same check the software uses
        status, exp = lic.check_key(name, key, today=min(dt.date.today(), expires))
        if status not in ("valid",) or exp != expires:
            messagebox.showerror("Key Generator", "Internal error: generated key failed "
                                 "verification.")
            return
        v_key.set(key)
        who = f" for '{name}'" if name else " (any name)"
        logged = log_key(expires, name, key)
        info.config(text=f"Works until {expires:%d %b %Y}{who}"
                         + ("" if logged else "   (could not write log file)"))

    def copy():
        if not v_key.get():
            return
        root.clipboard_clear()
        root.clipboard_append(v_key.get())
        info.config(text=f"Copied: {v_key.get()}")

    def open_log():
        path = log_path()
        if os.path.exists(path):
            os.startfile(path)
        else:
            messagebox.showinfo("Key Generator", "No keys generated yet.")

    gen_btn.config(command=generate)
    ttk.Button(btns, text="Copy Key", command=copy).pack(side="left")
    ttk.Button(btns, text="Open Key Log", command=open_log).pack(side="left", padx=(8, 0))
    root.bind("<Return>", generate)
    e_date.focus_set()
    e_date.select_range(0, "end")
    root.mainloop()


def main():
    if len(sys.argv) == 1:
        gui()
        return
    import argparse
    p = argparse.ArgumentParser(description="Generate a DBCL product key")
    p.add_argument("valid_until", help="date the software works until, e.g. 31-12-2026")
    p.add_argument("--name", default="", help="optional: tie the key to this customer name")
    a = p.parse_args()
    expires = parse_date(a.valid_until)
    key = lic.make_key(expires, a.name, exclude=issued_keys())
    log_key(expires, " ".join(a.name.split()), key)
    print(f"Valid until: {expires:%d %b %Y}" + (f"   Name: {a.name}" if a.name else ""))
    print(f"Product Key: {key}")


if __name__ == "__main__":
    main()
