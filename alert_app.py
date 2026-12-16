"""Simple Alert - set a message and a time, get a pop-up alert with sound."""
import datetime as dt
import tkinter as tk
from tkinter import messagebox, ttk
import winsound


class AlertApp:
    def __init__(self, root):
        self.root = root
        self.alerts = []  # list of (due_datetime, message, after_id)
        root.title("Simple Alert")
        root.geometry("420x380")
        root.resizable(False, False)

        frm = ttk.Frame(root, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="Alert message:").grid(row=0, column=0, sticky="w")
        self.msg = ttk.Entry(frm, width=45)
        self.msg.grid(row=1, column=0, columnspan=3, sticky="we", pady=(0, 10))
        self.msg.insert(0, "Time's up!")

        self.mode = tk.StringVar(value="after")
        ttk.Radiobutton(frm, text="After (minutes):", variable=self.mode,
                        value="after").grid(row=2, column=0, sticky="w")
        self.minutes = ttk.Spinbox(frm, from_=1, to=1440, width=8)
        self.minutes.set(5)
        self.minutes.grid(row=2, column=1, sticky="w")

        ttk.Radiobutton(frm, text="At time (HH:MM):", variable=self.mode,
                        value="at").grid(row=3, column=0, sticky="w", pady=4)
        self.at_time = ttk.Entry(frm, width=10)
        self.at_time.insert(0, (dt.datetime.now() + dt.timedelta(hours=1)).strftime("%H:%M"))
        self.at_time.grid(row=3, column=1, sticky="w")

        ttk.Button(frm, text="Add Alert", command=self.add_alert).grid(
            row=4, column=0, columnspan=3, sticky="we", pady=10)

        ttk.Label(frm, text="Scheduled alerts:").grid(row=5, column=0, sticky="w")
        self.listbox = tk.Listbox(frm, height=8)
        self.listbox.grid(row=6, column=0, columnspan=3, sticky="we")
        ttk.Button(frm, text="Cancel Selected", command=self.cancel_selected).grid(
            row=7, column=0, columnspan=3, sticky="we", pady=(8, 0))

        frm.columnconfigure(2, weight=1)

    def add_alert(self):
        message = self.msg.get().strip() or "Alert!"
        now = dt.datetime.now()
        try:
            if self.mode.get() == "after":
                mins = float(self.minutes.get())
                if mins <= 0:
                    raise ValueError
                due = now + dt.timedelta(minutes=mins)
            else:
                t = dt.datetime.strptime(self.at_time.get().strip(), "%H:%M").time()
                due = dt.datetime.combine(now.date(), t)
                if due <= now:
                    due += dt.timedelta(days=1)
        except ValueError:
            messagebox.showerror("Invalid input",
                                 "Enter a positive number of minutes or a time like 14:30.")
            return

        ms = int((due - now).total_seconds() * 1000)
        entry = [due, message, None]
        entry[2] = self.root.after(ms, lambda e=entry: self.fire(e))
        self.alerts.append(entry)
        self.refresh()

    def fire(self, entry):
        if entry in self.alerts:
            self.alerts.remove(entry)
        self.refresh()
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        for _ in range(3):
            winsound.Beep(1000, 300)
        # Bring window to the front so the alert is noticed
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        messagebox.showwarning("ALERT", entry[1], parent=self.root)
        self.root.attributes("-topmost", False)

    def cancel_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        entry = self.alerts.pop(sel[0])
        self.root.after_cancel(entry[2])
        self.refresh()

    def refresh(self):
        self.alerts.sort(key=lambda e: e[0])
        self.listbox.delete(0, tk.END)
        for due, message, _ in self.alerts:
            self.listbox.insert(tk.END, f"{due:%Y-%m-%d %H:%M:%S}  -  {message}")


if __name__ == "__main__":
    root = tk.Tk()
    AlertApp(root)
    root.mainloop()
