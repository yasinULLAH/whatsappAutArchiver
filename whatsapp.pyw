import csv
import json
import os
import re
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import uiautomation as auto

CONFIG_FILE = "whatsapp_archiver_config.json"

DEFAULT_CONFIG = {
    "enabled": False,             # Always forced False on boot
    "dry_run": False,             # Simulate without clicking Archive
    "scan_interval": 3,           # Seconds between scans
    "only_unread": True,          # Only process chats with unread messages
    "ignore_groups": True,        # Skip group chats even if last sender is unsaved
    "country_filter_mode": "all", # "all" or "only_listed"
    "target_country_codes": [],   # Used if country_filter_mode == "only_listed"
    "whitelist_numbers": [],      # Numbers or prefixes to NEVER archive
    "ignore_keywords": [
        "otp", "code", "verification", "rider", "delivery", "parcel", "bank", "alert"
    ],
    "archive_history": []         # List of dicts: {timestamp, sender, preview, action}
}


class WhatsAppArchiverPro:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("WhatsApp Unknown Chat Auto-Archiver Pro")
        self.root.geometry("860x640")
        self.root.minsize(820, 600)

        self.lock = threading.RLock()
        self.worker_running = True
        self.recently_handled = {}  # {row_signature: timestamp} to prevent duplicate clicks

        self.config = self.load_config()
        # Enforce disabled on startup for safety
        self.config["enabled"] = False
        self.save_config()

        self.setup_styles()
        self.setup_ui()

        self.monitor_thread = threading.Thread(target=self.background_worker, daemon=True)
        self.monitor_thread.start()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # =========================================================================
    # CONFIGURATION & PERSISTENCE (THREAD-SAFE)
    # =========================================================================
    def load_config(self) -> dict:
        with self.lock:
            if os.path.exists(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    merged = DEFAULT_CONFIG.copy()
                    for k, v in loaded.items():
                        if k in merged:
                            merged[k] = v
                    return merged
                except Exception:
                    pass
            return json.loads(json.dumps(DEFAULT_CONFIG))

    def save_config(self):
        with self.lock:
            try:
                tmp_file = f"{CONFIG_FILE}.tmp"
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump(self.config, f, indent=4, ensure_ascii=False)
                os.replace(tmp_file, CONFIG_FILE)
            except Exception as e:
                print(f"Config save error: {e}")

    # =========================================================================
    # UI STYLING & LAYOUT
    # =========================================================================
    def setup_styles(self):
        style = ttk.Style()
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Header.TLabel", font=("Segoe UI", 11, "bold"))
        style.configure("SubHeader.TLabel", font=("Segoe UI", 9, "bold"))
        style.configure("Danger.TButton", foreground="#b00020")

    def setup_ui(self):
        # --- TOP CONTROL BAR ---
        top_bar = ttk.Frame(self.root, padding=(14, 12))
        top_bar.pack(fill="x")

        status_box = ttk.Frame(top_bar)
        status_box.pack(side="left")

        self.status_var = tk.StringVar(value="STATUS: DISABLED (Safe Mode)")
        self.status_label = ttk.Label(
            status_box,
            textvariable=self.status_var,
            font=("Segoe UI", 11, "bold"),
            foreground="#b00020"
        )
        self.status_label.pack(anchor="w")

        self.conn_var = tk.StringVar(value="WhatsApp Desktop: Checking...")
        self.conn_label = ttk.Label(
            status_box, textvariable=self.conn_var, font=("Segoe UI", 9), foreground="#555555"
        )
        self.conn_label.pack(anchor="w")

        btn_box = ttk.Frame(top_bar)
        btn_box.pack(side="right")

        ttk.Button(btn_box, text="Test Connection", command=self.test_whatsapp_connection).pack(
            side="left", padx=(0, 8)
        )

        self.toggle_btn_var = tk.StringVar(value="Enable Auto-Archiver")
        self.toggle_btn = ttk.Button(
            btn_box, textvariable=self.toggle_btn_var, command=self.toggle_service
        )
        self.toggle_btn.pack(side="left")

        ttk.Separator(self.root, orient="horizontal").pack(fill="x")

        # --- NOTEBOOK TABS ---
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=10)

        self.tab_general = ttk.Frame(self.notebook, padding=15)
        self.tab_keywords = ttk.Frame(self.notebook, padding=15)
        self.tab_whitelist = ttk.Frame(self.notebook, padding=15)
        self.tab_countries = ttk.Frame(self.notebook, padding=15)
        self.tab_logs = ttk.Frame(self.notebook, padding=15)

        self.notebook.add(self.tab_general, text="General & Rules")
        self.notebook.add(self.tab_keywords, text="Keyword Exclusions")
        self.notebook.add(self.tab_whitelist, text="Whitelisted Numbers")
        self.notebook.add(self.tab_countries, text="Country Code Filter")
        self.notebook.add(self.tab_logs, text="Activity Logs")

        self.build_general_tab()
        self.build_keywords_tab()
        self.build_whitelist_tab()
        self.build_countries_tab()
        self.build_logs_tab()

    # =========================================================================
    # TAB 1: GENERAL & RULES
    # =========================================================================
    def build_general_tab(self):
        ttk.Label(self.tab_general, text="Core Automation Controls", style="Header.TLabel").pack(
            anchor="w", pady=(0, 10)
        )

        self.enabled_var = tk.BooleanVar(value=self.config["enabled"])
        ttk.Checkbutton(
            self.tab_general,
            text="Enable Auto-Archive Service (Master Switch - Disabled by default on launch)",
            variable=self.enabled_var,
            command=self.sync_master_checkbox
        ).pack(anchor="w", pady=4)

        self.dry_run_var = tk.BooleanVar(value=self.config["dry_run"])
        ttk.Checkbutton(
            self.tab_general,
            text="Dry-Run / Simulation Mode (Log matching chats without actually archiving them)",
            variable=self.dry_run_var
        ).pack(anchor="w", pady=4)

        self.only_unread_var = tk.BooleanVar(value=self.config["only_unread"])
        ttk.Checkbutton(
            self.tab_general,
            text="Only archive chats with NEW unread messages",
            variable=self.only_unread_var
        ).pack(anchor="w", pady=4)

        self.ignore_groups_var = tk.BooleanVar(value=self.config["ignore_groups"])
        ttk.Checkbutton(
            self.tab_general,
            text="Ignore group chats (Only archive direct 1-on-1 unknown numbers starting with '+')",
            variable=self.ignore_groups_var
        ).pack(anchor="w", pady=4)

        interval_row = ttk.Frame(self.tab_general)
        interval_row.pack(anchor="w", pady=12)
        ttk.Label(interval_row, text="Scan Interval (seconds):").pack(side="left", padx=(0, 8))
        self.interval_var = tk.IntVar(value=self.config["scan_interval"])
        ttk.Spinbox(interval_row, from_=1, to=120, textvariable=self.interval_var, width=6).pack(
            side="left"
        )

        action_row = ttk.Frame(self.tab_general)
        action_row.pack(anchor="w", pady=(6, 16))
        ttk.Button(action_row, text="Save Settings", command=self.save_general_settings).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(action_row, text="Export Config (JSON)", command=self.export_config).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(action_row, text="Import Config (JSON)", command=self.import_config).pack(
            side="left"
        )

        ttk.Separator(self.tab_general, orient="horizontal").pack(fill="x", pady=10)

        guide = (
            "Setup Checklist:\n"
            "1. Keep WhatsApp Desktop open (minimized or behind windows works; do not close to system tray).\n"
            "2. On your mobile WhatsApp, open Settings > Chats and enable 'Keep chats archived' so repeat\n"
            "   messages from archived numbers remain hidden even when your PC is off.\n"
            "3. Use 'Dry-Run Mode' first to verify your rules in the Activity Logs tab before going live."
        )
        ttk.Label(self.tab_general, text=guide, foreground="#333333", justify="left").pack(
            anchor="w", pady=6
        )

    def save_general_settings(self):
        with self.lock:
            try:
                interval = max(1, min(120, int(self.interval_var.get())))
            except ValueError:
                interval = 3
                self.interval_var.set(3)

            self.config["enabled"] = bool(self.enabled_var.get())
            self.config["dry_run"] = bool(self.dry_run_var.get())
            self.config["only_unread"] = bool(self.only_unread_var.get())
            self.config["ignore_groups"] = bool(self.ignore_groups_var.get())
            self.config["scan_interval"] = interval
            self.save_config()

        self.update_status_banner()
        messagebox.showinfo("Settings Saved", "General automation settings have been saved.")

    def toggle_service(self):
        with self.lock:
            new_state = not self.config["enabled"]
            self.config["enabled"] = new_state
            self.enabled_var.set(new_state)
            self.save_config()
        self.update_status_banner()

    def sync_master_checkbox(self):
        with self.lock:
            self.config["enabled"] = bool(self.enabled_var.get())
            self.save_config()
        self.update_status_banner()

    def update_status_banner(self):
        with self.lock:
            enabled = self.config["enabled"]
            dry = self.config["dry_run"]

        if enabled and dry:
            self.status_var.set("STATUS: ACTIVE - DRY RUN (Simulation Only)")
            self.status_label.configure(foreground="#d97706")
            self.toggle_btn_var.set("Disable Auto-Archiver")
        elif enabled:
            self.status_var.set("STATUS: ACTIVE (Auto-Archiving Enabled)")
            self.status_label.configure(foreground="#0b8043")
            self.toggle_btn_var.set("Disable Auto-Archiver")
        else:
            self.status_var.set("STATUS: DISABLED (Safe Mode)")
            self.status_label.configure(foreground="#b00020")
            self.toggle_btn_var.set("Enable Auto-Archiver")

    # =========================================================================
    # TAB 2: KEYWORD EXCLUSIONS (CRUD)
    # =========================================================================
    def build_keywords_tab(self):
        ttk.Label(
            self.tab_keywords,
            text="Never archive if message preview contains any of these keywords (case-insensitive):",
            style="SubHeader.TLabel"
        ).pack(anchor="w", pady=(0, 8))

        ctrl_frame = ttk.Frame(self.tab_keywords)
        ctrl_frame.pack(fill="x", pady=(0, 8))

        self.kw_entry = ttk.Entry(ctrl_frame)
        self.kw_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.kw_entry.bind("<Return>", lambda e: self.add_keyword())

        ttk.Button(ctrl_frame, text="Create / Add", command=self.add_keyword).pack(side="left", padx=2)
        ttk.Button(ctrl_frame, text="Update Selected", command=self.update_keyword).pack(side="left", padx=2)
        ttk.Button(ctrl_frame, text="Delete Selected", command=self.delete_keyword).pack(side="left", padx=2)

        list_frame = ttk.Frame(self.tab_keywords)
        list_frame.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        self.kw_listbox = tk.Listbox(
            list_frame, font=("Segoe UI", 10), yscrollcommand=scrollbar.set, exportselection=False
        )
        scrollbar.config(command=self.kw_listbox.yview)

        self.kw_listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.kw_listbox.bind("<<ListboxSelect>>", self.on_kw_select)

        self.refresh_keywords_list()

    def refresh_keywords_list(self):
        self.kw_listbox.delete(0, tk.END)
        with self.lock:
            for kw in self.config["ignore_keywords"]:
                self.kw_listbox.insert(tk.END, kw)

    def on_kw_select(self, _event):
        sel = self.kw_listbox.curselection()
        if sel:
            self.kw_entry.delete(0, tk.END)
            self.kw_entry.insert(0, self.kw_listbox.get(sel[0]))

    def add_keyword(self):
        val = self.kw_entry.get().strip().lower()
        if not val:
            return
        with self.lock:
            if val not in self.config["ignore_keywords"]:
                self.config["ignore_keywords"].append(val)
                self.save_config()
        self.refresh_keywords_list()
        self.kw_entry.delete(0, tk.END)

    def update_keyword(self):
        sel = self.kw_listbox.curselection()
        val = self.kw_entry.get().strip().lower()
        if sel and val:
            with self.lock:
                self.config["ignore_keywords"][sel[0]] = val
                self.save_config()
            self.refresh_keywords_list()

    def delete_keyword(self):
        sel = self.kw_listbox.curselection()
        if sel:
            with self.lock:
                del self.config["ignore_keywords"][sel[0]]
                self.save_config()
            self.refresh_keywords_list()
            self.kw_entry.delete(0, tk.END)

    # =========================================================================
    # TAB 3: WHITELISTED NUMBERS (CRUD)
    # =========================================================================
    def build_whitelist_tab(self):
        ttk.Label(
            self.tab_whitelist,
            text="Never archive numbers matching these exact numbers or prefixes (e.g., +923001234567 or +92300):",
            style="SubHeader.TLabel"
        ).pack(anchor="w", pady=(0, 8))

        ctrl_frame = ttk.Frame(self.tab_whitelist)
        ctrl_frame.pack(fill="x", pady=(0, 8))

        self.wl_entry = ttk.Entry(ctrl_frame)
        self.wl_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.wl_entry.bind("<Return>", lambda e: self.add_whitelist())

        ttk.Button(ctrl_frame, text="Create / Add", command=self.add_whitelist).pack(side="left", padx=2)
        ttk.Button(ctrl_frame, text="Update Selected", command=self.update_whitelist).pack(side="left", padx=2)
        ttk.Button(ctrl_frame, text="Delete Selected", command=self.delete_whitelist).pack(side="left", padx=2)

        list_frame = ttk.Frame(self.tab_whitelist)
        list_frame.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        self.wl_listbox = tk.Listbox(
            list_frame, font=("Segoe UI", 10), yscrollcommand=scrollbar.set, exportselection=False
        )
        scrollbar.config(command=self.wl_listbox.yview)

        self.wl_listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.wl_listbox.bind("<<ListboxSelect>>", self.on_wl_select)

        self.refresh_whitelist_list()

    @staticmethod
    def normalize_phone(raw: str) -> str:
        # Keep leading '+' and digits only for reliable matching
        cleaned = re.sub(r"[^\d+]", "", raw.strip())
        if cleaned and not cleaned.startswith("+"):
            cleaned = "+" + cleaned
        return cleaned

    def refresh_whitelist_list(self):
        self.wl_listbox.delete(0, tk.END)
        with self.lock:
            for item in self.config["whitelist_numbers"]:
                self.wl_listbox.insert(tk.END, item)

    def on_wl_select(self, _event):
        sel = self.wl_listbox.curselection()
        if sel:
            self.wl_entry.delete(0, tk.END)
            self.wl_entry.insert(0, self.wl_listbox.get(sel[0]))

    def add_whitelist(self):
        val = self.normalize_phone(self.wl_entry.get())
        if not val or val == "+":
            return
        with self.lock:
            if val not in self.config["whitelist_numbers"]:
                self.config["whitelist_numbers"].append(val)
                self.save_config()
        self.refresh_whitelist_list()
        self.wl_entry.delete(0, tk.END)

    def update_whitelist(self):
        sel = self.wl_listbox.curselection()
        val = self.normalize_phone(self.wl_entry.get())
        if sel and val and val != "+":
            with self.lock:
                self.config["whitelist_numbers"][sel[0]] = val
                self.save_config()
            self.refresh_whitelist_list()

    def delete_whitelist(self):
        sel = self.wl_listbox.curselection()
        if sel:
            with self.lock:
                del self.config["whitelist_numbers"][sel[0]]
                self.save_config()
            self.refresh_whitelist_list()
            self.wl_entry.delete(0, tk.END)

    # =========================================================================
    # TAB 4: COUNTRY CODE FILTER (CRUD)
    # =========================================================================
    def build_countries_tab(self):
        ttk.Label(
            self.tab_countries,
            text="Target Country Code Scope:",
            style="SubHeader.TLabel"
        ).pack(anchor="w", pady=(0, 6))

        self.country_mode_var = tk.StringVar(value=self.config["country_filter_mode"])
        ttk.Radiobutton(
            self.tab_countries,
            text="Archive ALL unknown country codes (except Whitelisted numbers)",
            variable=self.country_mode_var,
            value="all",
            command=self.save_country_mode
        ).pack(anchor="w", pady=2)

        ttk.Radiobutton(
            self.tab_countries,
            text="ONLY archive unknown numbers starting with the country codes listed below (e.g., +91, +1, +44)",
            variable=self.country_mode_var,
            value="only_listed",
            command=self.save_country_mode
        ).pack(anchor="w", pady=(2, 10))

        ctrl_frame = ttk.Frame(self.tab_countries)
        ctrl_frame.pack(fill="x", pady=(0, 8))

        self.cc_entry = ttk.Entry(ctrl_frame)
        self.cc_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.cc_entry.bind("<Return>", lambda e: self.add_country_code())

        ttk.Button(ctrl_frame, text="Create / Add", command=self.add_country_code).pack(side="left", padx=2)
        ttk.Button(ctrl_frame, text="Update Selected", command=self.update_country_code).pack(side="left", padx=2)
        ttk.Button(ctrl_frame, text="Delete Selected", command=self.delete_country_code).pack(side="left", padx=2)

        list_frame = ttk.Frame(self.tab_countries)
        list_frame.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        self.cc_listbox = tk.Listbox(
            list_frame, font=("Segoe UI", 10), yscrollcommand=scrollbar.set, exportselection=False
        )
        scrollbar.config(command=self.cc_listbox.yview)

        self.cc_listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.cc_listbox.bind("<<ListboxSelect>>", self.on_cc_select)

        self.refresh_countries_list()

    def save_country_mode(self):
        with self.lock:
            self.config["country_filter_mode"] = self.country_mode_var.get()
            self.save_config()

    def refresh_countries_list(self):
        self.cc_listbox.delete(0, tk.END)
        with self.lock:
            for cc in self.config["target_country_codes"]:
                self.cc_listbox.insert(tk.END, cc)

    def on_cc_select(self, _event):
        sel = self.cc_listbox.curselection()
        if sel:
            self.cc_entry.delete(0, tk.END)
            self.cc_entry.insert(0, self.cc_listbox.get(sel[0]))

    def add_country_code(self):
        val = self.normalize_phone(self.cc_entry.get())
        if not val or val == "+":
            return
        with self.lock:
            if val not in self.config["target_country_codes"]:
                self.config["target_country_codes"].append(val)
                self.save_config()
        self.refresh_countries_list()
        self.cc_entry.delete(0, tk.END)

    def update_country_code(self):
        sel = self.cc_listbox.curselection()
        val = self.normalize_phone(self.cc_entry.get())
        if sel and val and val != "+":
            with self.lock:
                self.config["target_country_codes"][sel[0]] = val
                self.save_config()
            self.refresh_countries_list()

    def delete_country_code(self):
        sel = self.cc_listbox.curselection()
        if sel:
            with self.lock:
                del self.config["target_country_codes"][sel[0]]
                self.save_config()
            self.refresh_countries_list()
            self.cc_entry.delete(0, tk.END)

    # =========================================================================
    # TAB 5: ACTIVITY LOGS (CRUD + CSV EXPORT)
    # =========================================================================
    def build_logs_tab(self):
        top_controls = ttk.Frame(self.tab_logs)
        top_controls.pack(fill="x", pady=(0, 8))

        ttk.Label(top_controls, text="Archive Activity History:", style="SubHeader.TLabel").pack(
            side="left"
        )

        ttk.Button(top_controls, text="Clear All", command=self.clear_logs).pack(side="right", padx=2)
        ttk.Button(top_controls, text="Delete Selected", command=self.delete_log_entry).pack(
            side="right", padx=2
        )
        ttk.Button(top_controls, text="Export CSV", command=self.export_logs_csv).pack(
            side="right", padx=2
        )

        tree_frame = ttk.Frame(self.tab_logs)
        tree_frame.pack(fill="both", expand=True)

        columns = ("timestamp", "action", "sender", "preview")
        self.log_tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="browse")
        self.log_tree.heading("timestamp", text="Timestamp")
        self.log_tree.heading("action", text="Action")
        self.log_tree.heading("sender", text="Unknown Number")
        self.log_tree.heading("preview", text="Row Snapshot")

        self.log_tree.column("timestamp", width=140, anchor="w")
        self.log_tree.column("action", width=105, anchor="w")
        self.log_tree.column("sender", width=160, anchor="w")
        self.log_tree.column("preview", width=380, anchor="w")

        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.log_tree.yview)
        self.log_tree.configure(yscrollcommand=scrollbar.set)

        self.log_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.refresh_logs_tree()

    def refresh_logs_tree(self):
        for row in self.log_tree.get_children():
            self.log_tree.delete(row)

        with self.lock:
            history = list(reversed(self.config["archive_history"]))

        for idx, item in enumerate(history):
            if isinstance(item, dict):
                self.log_tree.insert(
                    "",
                    tk.END,
                    iid=str(idx),
                    values=(
                        item.get("timestamp", ""),
                        item.get("action", "Archived"),
                        item.get("sender", ""),
                        item.get("preview", "")
                    )
                )

    def append_log(self, action: str, sender: str, preview: str):
        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "action": action,
            "sender": sender,
            "preview": preview[:120]
        }
        with self.lock:
            self.config["archive_history"].append(record)
            self.config["archive_history"] = self.config["archive_history"][-500:]
            self.save_config()

        self.root.after(0, self.refresh_logs_tree)

    def delete_log_entry(self):
        selected = self.log_tree.selection()
        if not selected:
            return
        rev_idx = int(selected[0])
        with self.lock:
            total = len(self.config["archive_history"])
            orig_idx = total - 1 - rev_idx
            if 0 <= orig_idx < total:
                del self.config["archive_history"][orig_idx]
                self.save_config()
        self.refresh_logs_tree()

    def clear_logs(self):
        if messagebox.askyesno("Confirm Clear", "Delete all archive history records?"):
            with self.lock:
                self.config["archive_history"] = []
                self.save_config()
            self.refresh_logs_tree()

    def export_logs_csv(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv")],
            initialfile="whatsapp_archive_logs.csv"
        )
        if not path:
            return
        with self.lock:
            rows = list(self.config["archive_history"])
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=["timestamp", "action", "sender", "preview"])
                writer.writeheader()
                for r in rows:
                    if isinstance(r, dict):
                        writer.writerow(r)
            messagebox.showinfo("Exported", f"Logs exported to:\n{path}")
        except Exception as e:
            messagebox.showerror("Export Error", str(e))

    # =========================================================================
    # CONFIG IMPORT / EXPORT
    # =========================================================================
    def export_config(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Files", "*.json")],
            initialfile="whatsapp_archiver_backup.json"
        )
        if not path:
            return
        with self.lock:
            data = json.loads(json.dumps(self.config))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        messagebox.showinfo("Exported", "Configuration exported successfully.")

    def import_config(self):
        path = filedialog.askopenfilename(filetypes=[("JSON Files", "*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                imported = json.load(f)
            with self.lock:
                for k in DEFAULT_CONFIG:
                    if k in imported:
                        self.config[k] = imported[k]
                # Keep disabled on import for safety
                self.config["enabled"] = False
                self.save_config()

            self.enabled_var.set(False)
            self.dry_run_var.set(self.config["dry_run"])
            self.only_unread_var.set(self.config["only_unread"])
            self.ignore_groups_var.set(self.config["ignore_groups"])
            self.interval_var.set(self.config["scan_interval"])
            self.country_mode_var.set(self.config["country_filter_mode"])

            self.update_status_banner()
            self.refresh_keywords_list()
            self.refresh_whitelist_list()
            self.refresh_countries_list()
            self.refresh_logs_tree()
            messagebox.showinfo("Imported", "Configuration imported (Auto-Archiver kept disabled for safety).")
        except Exception as e:
            messagebox.showerror("Import Failed", f"Invalid config file:\n{e}")

    # =========================================================================
    # WHATSAPP DESKTOP UI AUTOMATION ENGINE
    # =========================================================================
    def find_whatsapp_window(self):
        win = auto.WindowControl(searchDepth=1, Name="WhatsApp")
        if win.Exists(0.5, 0.2):
            return win
        # Fallback regex match in case unread count is in window title e.g. "(3) WhatsApp"
        win_regex = auto.WindowControl(searchDepth=1, RegexName=r"^(\(\d+\)\s*)?WhatsApp$")
        if win_regex.Exists(0.5, 0.2):
            return win_regex
        return None

    def test_whatsapp_connection(self):
        def _check():
            with auto.UIAutomationInitializerInThread():
                win = self.find_whatsapp_window()
                if win:
                    items = win.FindAllControls(
                        lambda c, d: c.ControlTypeName == "ListItemControl"
                    )
                    msg = f"Connected to WhatsApp Desktop!\nVisible list rows detected: {len(items)}"
                    self.root.after(0, lambda: messagebox.showinfo("Connection OK", msg))
                else:
                    msg = (
                        "WhatsApp Desktop window was NOT found.\n\n"
                        "Make sure WhatsApp Desktop is open (not closed to the system tray)."
                    )
                    self.root.after(0, lambda: messagebox.showwarning("Not Found", msg))

        threading.Thread(target=_check, daemon=True).start()

    def is_group_chat_row(self, row_text: str, sender_title: str) -> bool:
        """
        In WhatsApp Desktop accessibility rows:
        - Direct unknown chat: "+92 300 1234567, 10:15 AM, Hello there, 1 unread message"
        - Group chat where unknown member sent last msg:
          "Family Group, 10:15 AM, +92 300 1234567: Hello there, 2 unread messages"
        """
        # If the chat title itself does not start with '+', it's either a saved contact or a group
        if not sender_title.startswith("+"):
            return True
        # Additional safeguard: group messages often contain ": " after a participant phone/name
        parts = row_text.split(",")
        if len(parts) >= 3:
            preview_part = parts[2].strip()
            if re.match(r"^\+\d[\d\s\-]{6,}:\s", preview_part):
                return True
        return False

    def evaluate_chat(self, row_text: str) -> tuple[bool, str, str]:
        """
        Returns (should_archive, sender_title, reason_if_skipped)
        """
        parts = [p.strip() for p in row_text.split(",")]
        sender_title = parts[0] if parts else ""
        lower_text = row_text.lower()

        with self.lock:
            only_unread = self.config["only_unread"]
            ignore_groups = self.config["ignore_groups"]
            whitelist = list(self.config["whitelist_numbers"])
            keywords = list(self.config["ignore_keywords"])
            cc_mode = self.config["country_filter_mode"]
            target_ccs = list(self.config["target_country_codes"])

        # 1. Must start with '+' (unsaved phone number)
        if not sender_title.startswith("+"):
            return False, sender_title, "Saved contact or group"

        # 2. Verify it looks like an actual phone number (+ followed by digits/spaces)
        clean_num = self.normalize_phone(sender_title)
        if len(clean_num) < 7:
            return False, sender_title, "Invalid number format"

        # 3. Group check
        if ignore_groups and self.is_group_chat_row(row_text, sender_title):
            return False, sender_title, "Group chat ignored"

        # 4. Unread check
        if only_unread and "unread" not in lower_text:
            return False, sender_title, "Already read"

        # 5. Country code filter check
        if cc_mode == "only_listed":
            if not any(clean_num.startswith(cc) for cc in target_ccs):
                return False, sender_title, "Country code not targeted"

        # 6. Whitelist check
        for wl in whitelist:
            if clean_num.startswith(wl):
                return False, sender_title, f"Whitelisted ({wl})"

        # 7. Keyword exclusion check
        for kw in keywords:
            if kw and kw in lower_text:
                return False, sender_title, f"Matched keyword '{kw}'"

        return True, sender_title, "Matched unknown criteria"

    def background_worker(self):
        with auto.UIAutomationInitializerInThread():
            while self.worker_running:
                win = self.find_whatsapp_window()
                if win:
                    self.root.after(
                        0,
                        lambda: self.conn_var.set("WhatsApp Desktop: Connected")
                    )
                else:
                    self.root.after(
                        0,
                        lambda: self.conn_var.set("WhatsApp Desktop: Not Detected (Open App)")
                    )

                with self.lock:
                    is_enabled = self.config["enabled"]
                    is_dry_run = self.config["dry_run"]
                    interval = max(1, int(self.config["scan_interval"]))

                if is_enabled and win:
                    try:
                        # Clean old debounce entries older than 30 seconds
                        now = time.time()
                        self.recently_handled = {
                            k: v for k, v in self.recently_handled.items() if now - v < 30
                        }

                        items = win.FindAllControls(
                            lambda c, d: c.ControlTypeName == "ListItemControl"
                        )

                        for item in items:
                            with self.lock:
                                if not self.config["enabled"]:
                                    break

                            row_text = (item.Name or "").strip()
                            if not row_text or row_text in self.recently_handled:
                                continue

                            should_archive, sender, _ = self.evaluate_chat(row_text)
                            if not should_archive:
                                continue

                            self.recently_handled[row_text] = time.time()

                            if is_dry_run:
                                self.append_log("Dry-Run Match", sender, row_text)
                                continue

                            # Right-click the chat row and click Archive
                            item.RightClick()
                            time.sleep(0.25)

                            archive_item = auto.MenuItemControl(Name="Archive")
                            if not archive_item.Exists(0.8, 0.2):
                                archive_item = auto.MenuItemControl(RegexName=r"(?i)^archive(\s+chat)?$")

                            if archive_item.Exists(0.8, 0.2):
                                archive_item.Click()
                                self.append_log("Archived", sender, row_text)
                                time.sleep(0.35)
                            else:
                                # Dismiss context menu safely if Archive option wasn't found
                                auto.SendKeys("{Esc}")
                                time.sleep(0.2)

                    except Exception:
                        # Ignore transient UI tree refresh exceptions
                        pass

                # Sleep in small chunks so closing the app or disabling is instant
                for _ in range(interval * 5):
                    if not self.worker_running:
                        break
                    time.sleep(0.2)

    def on_close(self):
        self.worker_running = False
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = WhatsAppArchiverPro(root)
    root.mainloop()