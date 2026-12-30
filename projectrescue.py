"""ProjectRescue desktop application. The GUI never runs file I/O on Tk's main thread."""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from rescue_core import (
    APP_NAMES, BackupSession, BatchResult, Candidate, DuplicateResult, ScanResult,
    absolute, contains, copy_batch, default_roots, find_duplicates, path_key, scan,
)

VERSION = "1.0.0"
BG = "#16191d"
PANEL = "#20242a"
BORDER = "#333941"
TEXT = "#e4e6e8"
MUTED = "#a7aeb7"
ACCENT = "#e2ad74"
DARK = "#17191c"


def size_text(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(size)


def date_text(ns: int) -> str:
    try:
        return datetime.fromtimestamp(ns / 1e9).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "Unknown"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(f"ProjectRescue {VERSION}")
        root.geometry("1150x740")
        root.minsize(900, 650)
        root.configure(bg=BG)
        root.option_add("*Font", "{Segoe UI} 10" if os.name == "nt" else "TkDefaultFont")
        self.roots: list[Path] = []
        self.outputs: list[Path] = []
        self.files: list[Candidate] = []
        self.duplicates: dict[Path, int] = {}
        self.rows: dict[str, Candidate] = {}
        self.last_messages: list[str] = []
        self.events: queue.Queue = queue.Queue()
        self.cancel: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.job: str | None = None
        self.closing = False
        self.session: BackupSession | None = None
        self.interval_ms = 0
        self.timer: str | None = None
        self.last_destination: Path | None = None
        self.sort_column = "modified"
        self.sort_desc = True
        self.search = tk.StringVar()
        self.app_filter = tk.StringVar(value="All apps")
        self.kind_filter = tk.StringVar(value="All files")
        self.status = tk.StringVar(value="Add a project folder to begin.")
        self.count = tk.StringVar(value="0 files")
        self.details = tk.StringVar(value="Select a file to inspect its path.")
        self.backup_status = tk.StringVar(value="Backup session inactive")
        self._style()
        self._build()
        self._refresh_controls()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self._poll)

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, fieldbackground=PANEL,
                        bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                        troughcolor=PANEL, font=("Segoe UI", 10) if os.name == "nt" else ("TkDefaultFont", 10))
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Title.TLabel", foreground=TEXT, font=("Segoe UI", 24, "bold"))
        style.configure("Section.TLabel", foreground=MUTED, font=("Segoe UI", 10, "bold"))
        style.configure("TButton", padding=(11, 7), background=PANEL, foreground=TEXT)
        style.map("TButton", background=[("active", BORDER)], foreground=[("disabled", "#727982")])
        style.configure("Accent.TButton", background=ACCENT, foreground=DARK)
        style.map("Accent.TButton", background=[("active", "#f1c394"), ("disabled", BORDER)],
                  foreground=[("disabled", MUTED)])
        style.configure("TEntry", padding=5, insertcolor=TEXT)
        style.configure("TCombobox", padding=5, fieldbackground=PANEL, arrowcolor=TEXT)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", TEXT)],
                  selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                        bordercolor=BORDER, rowheight=31)
        style.configure("Treeview.Heading", background=BG, foreground=MUTED, padding=(6, 8))
        style.map("Treeview", background=[("selected", "#5a4939")], foreground=[("selected", "#ffffff")])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL)

    def _button(self, parent, text, command, *, accent=False):
        return ttk.Button(parent, text=text, command=command,
                          style="Accent.TButton" if accent else "TButton")

    def _build(self):
        outer = ttk.Frame(self.root, padding=(20, 17))
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="ProjectRescue", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text=f"GRIEFFITH  /  {VERSION}", style="Muted.TLabel").pack(side="right", pady=8)
        ttk.Label(outer, text="Find saved project versions. Preserve a copy before reopening.",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 15))
        body = ttk.Frame(outer)
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body, width=235)
        sidebar.pack(side="left", fill="y", padx=(0, 15))
        sidebar.pack_propagate(False)
        ttk.Label(sidebar, text="SCAN LOCATIONS", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        self.root_list = tk.Listbox(sidebar, height=4, bg=PANEL, fg=TEXT, selectbackground="#5a4939",
                                    selectforeground=TEXT, relief="flat", highlightbackground=BORDER,
                                    highlightthickness=1, exportselection=False)
        self.root_list.pack(fill="x")
        scrollbar = ttk.Scrollbar(sidebar, orient="horizontal", command=self.root_list.xview)
        scrollbar.pack(fill="x")
        self.root_list.configure(xscrollcommand=scrollbar.set)
        self.add_btn = self._button(sidebar, "Add folder", self.add_folder)
        self.add_btn.pack(fill="x", pady=(8, 4))
        self.suggest_btn = self._button(sidebar, "Add recovery locations", self.add_suggested)
        self.suggest_btn.pack(fill="x", pady=4)
        self.remove_btn = self._button(sidebar, "Remove folder", self.remove_folder)
        self.remove_btn.pack(fill="x", pady=4)
        self.scan_btn = self._button(sidebar, "Scan folders", self.start_scan, accent=True)
        self.scan_btn.pack(fill="x", pady=(12, 4))
        ttk.Separator(sidebar).pack(fill="x", pady=11)
        ttk.Label(sidebar, text="PERIODIC BACKUP", style="Section.TLabel").pack(anchor="w")
        ttk.Label(sidebar, textvariable=self.backup_status, wraplength=222).pack(anchor="w", pady=(8, 5))
        period_row = ttk.Frame(sidebar)
        period_row.pack(fill="x", pady=4)
        ttk.Label(period_row, text="Interval (min)", style="Muted.TLabel").pack(side="left")
        self.period = ttk.Combobox(period_row, values=("1", "5", "10", "15", "30", "60"),
                                   width=5, state="readonly")
        self.period.set("5")
        self.period.pack(side="right")
        self.backup_btn = self._button(sidebar, "Start for selected files", self.start_backup)
        self.backup_btn.pack(fill="x", pady=(7, 4))
        self.stop_btn = self._button(sidebar, "Stop backup session", self.stop_backup)
        self.stop_btn.pack(fill="x", pady=4)
        ttk.Label(sidebar, text="Runs only while this window is open.",
                  style="Muted.TLabel", wraplength=220).pack(anchor="w", pady=(5, 0))

        main = ttk.Frame(body)
        main.pack(side="left", fill="both", expand=True)
        filters = ttk.Frame(main)
        filters.pack(fill="x", pady=(0, 8))
        ttk.Label(filters, text="Search", style="Muted.TLabel").pack(side="left", padx=(0, 5))
        ttk.Entry(filters, textvariable=self.search).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Combobox(filters, state="readonly", textvariable=self.app_filter,
                     values=("All apps", *APP_NAMES), width=14).pack(side="left", padx=(0, 6))
        ttk.Combobox(filters, state="readonly", textvariable=self.kind_filter,
                     values=("All files", "Backups only", "Empty files", "Duplicates"),
                     width=13).pack(side="left")
        for value in (self.search, self.app_filter, self.kind_filter):
            value.trace_add("write", lambda *_: self.render())
        table_frame = ttk.Frame(main)
        table_frame.pack(fill="both", expand=True)
        cols = ("name", "app", "kind", "modified", "size", "status")
        self.table = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="extended")
        specs = (("name", "Filename", 205, 125), ("app", "Application", 108, 95),
                 ("kind", "Type", 120, 105), ("modified", "Modified", 125, 110),
                 ("size", "Size", 75, 60), ("status", "State", 95, 80))
        for key, label, width, minimum in specs:
            self.table.heading(key, text=label, command=lambda col=key: self.change_sort(col))
            self.table.column(key, width=width, minwidth=minimum, stretch=(key == "name"))
        sy = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        sx = ttk.Scrollbar(table_frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.table.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        self.table.tag_configure("empty", foreground="#eea19b")
        self.table.tag_configure("duplicate", foreground=ACCENT)
        self.table.bind("<<TreeviewSelect>>", self.select_changed)
        ttk.Label(main, textvariable=self.count, style="Muted.TLabel").pack(anchor="w", pady=(6, 0))
        ttk.Label(main, textvariable=self.details, wraplength=590).pack(anchor="w", pady=(5, 9))
        tools = ttk.Frame(main)
        tools.pack(fill="x")
        self.copy_btn = self._button(tools, "Rescue selected", self.rescue_selected, accent=True)
        self.copy_btn.pack(side="left", padx=(0, 5))
        self.dupe_btn = self._button(tools, "Check duplicates", self.start_duplicates)
        self.dupe_btn.pack(side="left", padx=5)
        self.path_btn = self._button(tools, "Copy path", self.copy_path)
        self.path_btn.pack(side="left", padx=5)
        self.report_btn = self._button(tools, "Activity", self.show_activity)
        self.report_btn.pack(side="right")
        ttk.Separator(outer).pack(fill="x", pady=(13, 9))
        footer = ttk.Frame(outer)
        footer.pack(fill="x")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=75)
        self.progress.pack(side="left", padx=(0, 10))
        ttk.Label(footer, textvariable=self.status, wraplength=700).pack(side="left", fill="x", expand=True)
        self.cancel_btn = self._button(footer, "Cancel task", self.cancel_task)
        self.cancel_btn.pack(side="right")

    def _refresh_controls(self):
        busy = self.job is not None
        selected = bool(self.table.selection())
        for widget, enabled in (
            (self.add_btn, not busy), (self.suggest_btn, not busy),
            (self.remove_btn, not busy and bool(self.roots)), (self.scan_btn, not busy and bool(self.roots)),
            (self.copy_btn, not busy and selected), (self.dupe_btn, not busy and bool(self.files)),
            (self.path_btn, selected), (self.backup_btn, not busy and selected and self.session is None),
            (self.stop_btn, self.session is not None), (self.cancel_btn, busy),
        ):
            widget.configure(state="normal" if enabled else "disabled")
        self.period.configure(state="readonly" if self.session is None and not busy else "disabled")

    def _add_roots(self, paths):
        known = {path_key(p) for p in self.roots}
        for path in paths:
            path = absolute(path)
            if path_key(path) not in known:
                self.roots.append(path)
                self.root_list.insert("end", str(path))
                known.add(path_key(path))
        self._refresh_controls()

    def add_folder(self):
        path = filedialog.askdirectory(parent=self.root, title="Choose a project or autosave folder", mustexist=True)
        if path:
            self._add_roots([Path(path)])

    def add_suggested(self):
        roots = default_roots()
        if roots and messagebox.askyesno("Recovery locations",
                "Add these existing folders? The temporary folder can contain unrelated files; only supported project extensions are listed.\n\n"
                + "\n".join(str(p) for p in roots), parent=self.root):
            self._add_roots(roots)
        elif not roots:
            messagebox.showinfo("Recovery locations", "No suggested locations found. Add a folder manually.", parent=self.root)

    def remove_folder(self):
        selected = self.root_list.curselection()
        if selected:
            for index in reversed(selected):
                self.roots.pop(index)
                self.root_list.delete(index)
            self._refresh_controls()

    def _selected(self) -> list[Candidate]:
        return [self.rows[iid] for iid in self.table.selection() if iid in self.rows]

    def select_changed(self, _event=None):
        selected = self._selected()
        if len(selected) == 1:
            self.details.set(str(selected[0].path))
        elif selected:
            self.details.set(f"{len(selected)} files selected")
        else:
            self.details.set("Select a file to inspect its path.")
        self._refresh_controls()

    def copy_path(self):
        selected = self._selected()
        if selected:
            self.root.clipboard_clear()
            self.root.clipboard_append("\n".join(str(item.path) for item in selected))
            self.status.set("Selected paths copied to the clipboard.")

    def change_sort(self, column):
        self.sort_desc = not self.sort_desc if self.sort_column == column else column in ("size", "modified")
        self.sort_column = column
        self.render()

    def render(self):
        old_selection = {item.path for item in self._selected()}
        self.table.delete(*self.table.get_children())
        self.rows.clear()
        query = self.search.get().casefold().strip()
        app, kind = self.app_filter.get(), self.kind_filter.get()
        files = []
        for item in self.files:
            if query and query not in str(item.path).casefold():
                continue
            if app != "All apps" and item.app != app:
                continue
            if kind == "Backups only" and item.kind == "Project":
                continue
            if kind == "Empty files" and not item.empty:
                continue
            if kind == "Duplicates" and item.path not in self.duplicates:
                continue
            files.append(item)
        keys = {"name": lambda c: c.path.name.casefold(), "app": lambda c: c.app,
                "kind": lambda c: c.kind, "modified": lambda c: c.mtime_ns,
                "size": lambda c: c.size,
                "status": lambda c: (c.empty, self.duplicates.get(c.path, 0))}
        files.sort(key=keys[self.sort_column], reverse=self.sort_desc)
        selection = []
        for i, item in enumerate(files):
            iid = str(i)
            state, tags = ("Empty", ("empty",)) if item.empty else ("Found", ())
            if item.path in self.duplicates:
                state, tags = f"Match #{self.duplicates[item.path]}", ("duplicate",)
            self.table.insert("", "end", iid=iid, tags=tags, values=(
                item.path.name, item.app, item.kind, date_text(item.mtime_ns), size_text(item.size), state))
            self.rows[iid] = item
            if item.path in old_selection:
                selection.append(iid)
        if selection:
            self.table.selection_set(selection)
        self.count.set(f"{len(files):,} shown / {len(self.files):,} found")
        self.select_changed()

    def _destination(self):
        picked = filedialog.askdirectory(parent=self.root, title="Choose a separate backup destination", mustexist=True,
                                         initialdir=str(self.last_destination or Path.home()))
        if not picked:
            return None
        destination = absolute(picked)
        # Prevent saving inside any selected scan root or scanning a previous output.
        if any(contains(root, destination) for root in self.roots):
            messagebox.showerror("Choose another folder",
                "Keep the destination outside all scan locations so copies are not scanned again. "
                "Choose a different folder or drive.", parent=self.root)
            return None
        self.last_destination = destination
        if destination not in self.outputs:
            self.outputs.append(destination)
        return destination

    def _launch(self, job, fn):
        if self.job is not None or self.closing:
            return False
        self.job = job
        self.cancel = threading.Event()
        event = self.cancel
        self.status.set(job)
        self.progress.start(10)
        self._refresh_controls()

        def report(text):
            self.events.put(("progress", text))

        def work():
            try:
                result = fn(event, report)
                self.events.put(("done", result))
            except Exception as exc:
                self.events.put(("error", f"{type(exc).__name__}: {exc}"))

        self.worker = threading.Thread(target=work, daemon=False)
        self.worker.start()
        return True

    def start_scan(self):
        if self.roots:
            roots, excluded = tuple(self.roots), tuple(self.outputs)
            self._launch("Scanning folders", lambda stop, progress: scan(roots, excluded=excluded, cancel=stop, progress=progress))

    def start_duplicates(self):
        files = tuple(self.files)
        self._launch("Checking duplicate content", lambda stop, progress: find_duplicates(files, stop, progress))

    def rescue_selected(self):
        selected = self._selected()
        if not selected:
            return
        destination = self._destination()
        if destination:
            paths = tuple(item.path for item in selected)
            self._launch("Rescuing selected files", lambda stop, progress: copy_batch(paths, destination, cancel=stop, progress=progress))

    def start_backup(self):
        selected = self._selected()
        if not selected:
            return
        destination = self._destination()
        if destination is None:
            return
        self.interval_ms = int(self.period.get()) * 60_000
        self.session = BackupSession(tuple(item.path for item in selected), destination)
        self.backup_status.set(f"{len(selected)} watched files · every {self.period.get()} min")
        self._run_backup()

    def _run_backup(self):
        self.timer = None
        if self.session is None or self.closing:
            return
        if self.job:
            self.timer = self.root.after(1000, self._run_backup)
            return
        session = self.session
        self._launch("Scheduled backup", lambda stop, progress: session.run(stop, progress))

    def stop_backup(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.session = None
        self.backup_status.set("Backup session inactive")
        if self.job == "Scheduled backup":
            self.cancel_task()
        self._refresh_controls()

    def cancel_task(self):
        if self.cancel is not None:
            self.cancel.set()
            self.status.set("Cancelling after the current file operation…")

    def _poll(self):
        # Drain a bounded number of messages per tick to keep the UI responsive.
        for _ in range(100):
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "progress":
                if self.cancel is None or not self.cancel.is_set():
                    self.status.set(value)
                continue
            job = self.job
            self.job = None
            self.cancel = None
            self.progress.stop()
            if event == "done":
                self._handle_result(value)
            else:
                self.status.set(value)
                self.last_messages.append(value)
            if self.closing:
                self._finish_close()
                return
            if job == "Scheduled backup" and self.session is not None:
                self.timer = self.root.after(self.interval_ms, self._run_backup)
            self._refresh_controls()
        self.root.after(100, self._poll)

    def _handle_result(self, result):
        if isinstance(result, ScanResult):
            self.files = result.files
            self.duplicates.clear()
            self.last_messages = result.warnings[:]
            if result.warning_count > len(result.warnings):
                self.last_messages.append(f"{result.warning_count - len(result.warnings)} more warnings omitted.")
            self.render()
            extra = " · limit reached" if result.limited else " · cancelled" if result.cancelled else ""
            self.status.set(f"{len(result.files):,} found · {result.entries:,} entries · {result.warning_count} warnings{extra}")
        elif isinstance(result, DuplicateResult):
            self.duplicates = result.groups
            self.last_messages = result.warnings[:]
            self.render()
            self.status.set(f"{len(result.groups)} matching files in {len(set(result.groups.values()))} groups · {len(result.warnings)} warnings")
        elif isinstance(result, BatchResult):
            self.last_messages = [f"Saved: {item.output}" for item in result.copied] + result.errors
            suffix = " · cancelled" if result.cancelled else ""
            self.status.set(f"{len(result.copied)} copied · {result.unchanged} unchanged · {len(result.errors)} errors{suffix}")

    def show_activity(self):
        window = tk.Toplevel(self.root)
        window.title("ProjectRescue / Last activity")
        window.geometry("730x380")
        window.configure(bg=BG)
        text = tk.Text(window, bg=PANEL, fg=TEXT, wrap="word", relief="flat", padx=10, pady=10)
        text.pack(fill="both", expand=True, padx=12, pady=12)
        text.insert("1.0", "\n\n".join(self.last_messages) if self.last_messages else "No details for the last operation.")
        text.configure(state="disabled")

    def close(self):
        if self.job:
            if not messagebox.askyesno("Exit", "Cancel the active operation and exit when it stops?", parent=self.root):
                return
            self.closing = True
            self.stop_backup()
            self.cancel_task()
        else:
            self.stop_backup()
            self._finish_close()

    def _finish_close(self):
        # Worker posts the result before exiting. Join before destroying Tk.
        if self.worker is not None and self.worker.is_alive():
            self.worker.join()
        self.root.destroy()


def main():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Unable to open ProjectRescue: {exc}", file=sys.stderr)
        return 1
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
