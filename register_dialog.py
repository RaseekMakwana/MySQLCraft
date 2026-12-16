"""Help > Register Now... window: Your Name + Product Key."""
import tkinter as tk
from tkinter import messagebox, ttk

import theme

import license_core as lic


class RegisterDialog(tk.Toplevel):
    """Modal. After wait_window(): .registered is True if a valid key was saved."""

    def __init__(self, master, required=False, close_text="Cancel"):
        """required=True: shown because the software can't be used without a
        valid key; a bold notice is added and the close button says close_text."""
        super().__init__(master)
        self.title("Registration Required" if required else f"Register {lic.APP_NAME}")
        self.resizable(False, False)
        self.transient(master)
        self.registered = False

        head = ttk.Frame(self, padding=(12, 10, 12, 0))
        head.pack(fill="x")
        import icons
        ttk.Label(head, image=icons.tk("key", 32)).pack(side="left")
        ttk.Label(head, text=f"Register {lic.APP_NAME}", font=("Segoe UI", 12, "bold")).pack(
            side="left", padx=(10, 0))
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        status, name, expires = lic.current_status()
        row0 = 0
        if required:
            notice = ("Your license has expired. Please register with a new product key "
                      "to continue using the software." if status == "expired" else
                      "Please register to use the software.")
            ttk.Label(frm, text=notice, font=("Segoe UI", 10, "bold"), wraplength=400).grid(
                row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
            row0 = 1
        frm_rows = row0
        exp = f"{expires:%d %b %Y}" if expires else ""
        text, color = {
            "valid": ("", None),  # registered: no status line
            "expired": (f"License for {name} expired on {exp}. "
                        "Enter this year's product key.", theme.c("err")),
            "clock": ("The PC date looks wrong (set back in time). Fix the date.",
                      theme.c("err")),
            "invalid": ("The saved product key is not valid.", theme.c("err")),
        }.get(status, ("Unregistered copy. Enter your name and product key.", theme.c("warn")))
        if text:
            ttk.Label(frm, text=text, foreground=color, wraplength=380).grid(
                row=frm_rows, column=0, columnspan=2, sticky="w", pady=(0, 12))

        self.v_name = tk.StringVar(value=name or "")
        self.v_key = tk.StringVar()
        ttk.Label(frm, text="Your Name", underline=5).grid(row=frm_rows + 1, column=0, sticky="w", pady=4)
        self.e_name = ttk.Entry(frm, textvariable=self.v_name, width=40)
        self.e_name.grid(row=frm_rows + 1, column=1, sticky="we", padx=(10, 0))
        ttk.Label(frm, text="Product Key", underline=0).grid(row=frm_rows + 2, column=0, sticky="w", pady=4)
        self.e_key = ttk.Entry(frm, textvariable=self.v_key, width=40,
                               font=("Consolas", 11))
        self.e_key.grid(row=frm_rows + 2, column=1, sticky="we", padx=(10, 0))
        ttk.Label(frm, text="Format: DBCL-YYYY-XXXX-XXXX-XXXX", foreground=theme.c("muted"),
                  wraplength=380).grid(row=frm_rows + 3, column=1, sticky="w", padx=(10, 0), pady=(2, 0))
        self.v_key.trace_add("write", self._auto_format)

        btns = ttk.Frame(frm)
        btns.grid(row=frm_rows + 4, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(btns, text="Register", width=12, default="active",
                   command=self._do_register).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text=close_text, width=12, command=self.destroy).pack(side="left")

        self.bind("<Return>", lambda e: self._do_register())
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Alt-n>", lambda e: self.e_name.focus_set())
        self.bind("<Alt-p>", lambda e: self.e_key.focus_set())

        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        y = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.grab_set()
        (self.e_key if name else self.e_name).focus_set()

    def _auto_format(self, *_):
        """Uppercase and insert dashes as the user types or pastes."""
        cur = self.v_key.get()
        new = lic.format_key(cur)
        if new != cur:
            self.v_key.set(new)
            self.e_key.icursor("end")

    def _do_register(self):
        name, key = self.v_name.get().strip(), self.v_key.get().strip()
        if not name:
            messagebox.showerror("Register", "Please enter your name.", parent=self)
            self.e_name.focus_set()
            return
        if not key:
            messagebox.showerror("Register", "Please enter the product key.", parent=self)
            self.e_key.focus_set()
            return
        status, expires = lic.check_key(name, key)
        if status == "invalid":
            messagebox.showerror("Register", "The product key is not valid.\n\nCheck the key. If it was issued "
                                 "for a specific name, enter that name exactly.", parent=self)
            return
        if status == "expired":
            messagebox.showerror("Register", f"This product key expired on "
                                 f"{expires:%d %b %Y}.\n\nPlease get a key for the current "
                                 "year.", parent=self)
            return
        try:
            lic.save_license(name, key)
        except OSError as ex:
            messagebox.showerror("Register", f"Could not save the registration:\n{ex}",
                                 parent=self)
            return
        self.registered = True
        messagebox.showinfo("Register", f"Thank you, {name}!\n\nRegistration successful.\n"
                            f"Valid until {expires:%d %b %Y}.", parent=self)
        self.destroy()
