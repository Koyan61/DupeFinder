"""Dupe Finder

Finds files with identical content inside one or more folders, shows each set
side by side, and moves the copies you mark into its own bin folder.

Two files count as duplicates only when every byte matches. A marked copy is
compared byte by byte with a file that stays, right before it is moved, and
at least one file of every set always stays.

Deleted files go to "Dupe Finder Bin" at the top of their own drive,
under a folder named after the time of deletion, keeping their folder path.
They can be put back from the Deleted files window, or by hand in Explorer.
"""

import ctypes
import hashlib
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font
from collections import defaultdict
from ctypes import wintypes
from datetime import datetime
from tkinter import filedialog, messagebox, ttk
from types import SimpleNamespace

try:
    from PIL import Image, ImageOps, ImageTk
except ImportError:
    Image = ImageOps = ImageTk = None

CHUNK = 1024 * 1024
HEAD = 64 * 1024

# Files that live only in the cloud would be downloaded just by reading them.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000

COPY_HINT = re.compile(r"copy|kopya|\(\d+\)\s*$|\s-\s\d+\s*$", re.IGNORECASE)

PIL_IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico"}
TK_IMAGES = {".png", ".gif"}

BIN_NAME = "Dupe Finder Bin"

# A packaged build unpacks its bundled files into a temporary folder, so the
# icon is read from there and the log goes next to the exe.
BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
PROGRAM_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
LOG_FILE = os.path.join(PROGRAM_DIR, "deleted_files_log.txt")


class Cancelled(Exception):
    pass


class FileInfo:
    __slots__ = ("path", "size", "modified", "created")

    def __init__(self, path, size, modified, created):
        self.path = path
        self.size = size
        self.modified = modified
        self.created = created


def format_size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024


def format_time(t):
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def _reason(err):
    return err.strerror or str(err)


def _is_link(entry):
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)
    return bool(is_junction and is_junction())


def original_rank(f):
    """Sort key that puts the most likely original first.

    A copy made in Explorer keeps the modified time but gets a new created
    time, and often a name such as "photo - Copy.jpg" or "photo (1).jpg".
    """
    stem = os.path.splitext(os.path.basename(f.path))[0]
    return (bool(COPY_HINT.search(stem)), f.created, len(f.path), f.path.lower())


def same_content(a, b):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            ca = fa.read(CHUNK)
            cb = fb.read(CHUNK)
            if ca != cb:
                return False
            if not ca:
                return True


def find_duplicates(roots, progress=None, cancelled=None):
    """Return the sets of byte-identical files found under the given folders.

    Works in three passes so that only real candidates are read in full:
    same size, then same first 64 KB, then same SHA-256 of the whole file.
    """
    progress = progress or (lambda text, fraction=None: None)
    cancelled = cancelled or (lambda: False)
    started = time.monotonic()
    last_tick = [0.0]

    def tick(text, fraction=None):
        if cancelled():
            raise Cancelled()
        now = time.monotonic()
        if now - last_tick[0] >= 0.1:
            last_tick[0] = now
            progress(text, fraction)

    skipped = []
    by_size = defaultdict(list)
    seen_folders = set()
    total = empty = 0

    for root in roots:
        stack = [os.path.abspath(root)]
        while stack:
            folder = stack.pop()
            key = os.path.normcase(folder)
            if key in seen_folders:
                continue
            seen_folders.add(key)
            if key == os.path.normcase(bin_dir(folder)):
                continue
            try:
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError as err:
                skipped.append((folder, _reason(err)))
                continue
            for entry in entries:
                try:
                    if _is_link(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    st = entry.stat(follow_symlinks=False)
                except OSError as err:
                    skipped.append((entry.path, _reason(err)))
                    continue
                total += 1
                if getattr(st, "st_file_attributes", 0) & CLOUD_ONLY:
                    skipped.append((entry.path, "online-only cloud file, not downloaded"))
                    continue
                if st.st_size == 0:
                    empty += 1
                    continue
                created = getattr(st, "st_birthtime", st.st_ctime)
                by_size[st.st_size].append(FileInfo(entry.path, st.st_size, st.st_mtime, created))
            tick(f"Listing files…  {total:,} found")

    candidates = [group for group in by_size.values() if len(group) > 1]
    count = sum(len(group) for group in candidates)
    by_head = defaultdict(list)
    done = 0
    for group in candidates:
        physical = {}
        for f in group:
            done += 1
            tick(f"Comparing file beginnings…  {done:,} of {count:,}", done / count)
            try:
                st = os.stat(f.path)
                if st.st_size != f.size:
                    skipped.append((f.path, "changed while scanning"))
                    continue
                # Two names for one file on disk (hard link) are not a copy.
                ident = (st.st_dev, st.st_ino)
                if st.st_ino and ident in physical:
                    skipped.append((f.path, f"same file on disk as {physical[ident]} (hard link)"))
                    continue
                physical[ident] = f.path
                with open(f.path, "rb") as fh:
                    head = fh.read(HEAD)
            except OSError as err:
                skipped.append((f.path, _reason(err)))
                continue
            if len(head) != min(f.size, HEAD):
                skipped.append((f.path, "changed while scanning"))
                continue
            by_head[(f.size, hashlib.sha256(head).digest())].append(f)

    todo = [(size, group) for (size, _), group in by_head.items() if len(group) > 1]
    total_bytes = sum(size * len(group) for size, group in todo if size > HEAD) or 1
    read_bytes = 0
    groups = []
    for size, group in todo:
        if size <= HEAD:
            groups.append(group)
            continue
        by_digest = defaultdict(list)
        for f in group:
            digest = hashlib.sha256()
            try:
                with open(f.path, "rb") as fh:
                    while True:
                        block = fh.read(CHUNK)
                        if not block:
                            break
                        digest.update(block)
                        read_bytes += len(block)
                        tick(
                            f"Reading full contents…  {format_size(read_bytes)} of {format_size(total_bytes)}",
                            read_bytes / total_bytes,
                        )
            except OSError as err:
                skipped.append((f.path, _reason(err)))
                continue
            by_digest[digest.digest()].append(f)
        groups.extend(g for g in by_digest.values() if len(g) > 1)

    for group in groups:
        group.sort(key=original_rank)
    groups.sort(key=lambda g: (-g[0].size * (len(g) - 1), g[0].path.lower()))

    return SimpleNamespace(
        groups=groups,
        total_files=total,
        empty_files=empty,
        skipped=skipped,
        seconds=time.monotonic() - started,
    )


def verified_keeper(path, keepers):
    """Return a kept file that still holds exactly the same bytes as path."""
    size = os.path.getsize(path)
    for keeper in keepers:
        if not os.path.isfile(keeper) or os.path.samefile(keeper, path):
            continue
        if os.path.getsize(keeper) == size and same_content(keeper, path):
            return keeper
    raise RuntimeError("no kept file with the same content exists any more")


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def move_to_recycle_bin(path):
    if sys.platform != "win32":
        raise RuntimeError("the Recycle Bin is only supported on Windows")
    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400
    # Makes Windows ask instead of silently erasing a file that cannot go
    # to the Recycle Bin (too large, or a drive without one).
    FOF_WANTNUKEWARNING = 0x4000

    path = os.path.normpath(os.path.abspath(path))
    source = ctypes.create_unicode_buffer(path, len(path) + 2)
    op = _SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = ctypes.cast(source, wintypes.LPCWSTR)
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.fAnyOperationsAborted or os.path.exists(path):
        raise RuntimeError(f"Windows could not move it to the Recycle Bin (code {code})")


def _drive_root(path):
    return os.path.splitdrive(os.path.abspath(path))[0] + os.sep


def bin_dir(path):
    """Return the bin folder of the drive that path is on."""
    return os.path.join(_drive_root(path), BIN_NAME)


def move_to_bin(path, batch):
    """Move a file into its drive's bin, keeping its folder path below batch."""
    path = os.path.abspath(path)
    inside_drive = os.path.splitdrive(path)[1].lstrip("\\/")
    target = os.path.join(bin_dir(path), batch, inside_drive)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    os.rename(path, target)
    return target


def bin_items(extra_paths=()):
    """List every file in the bins of all drives, oldest deletion first."""
    letters = [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]
    drives = set(getattr(os, "listdrives", lambda: letters)())
    drives.update(_drive_root(path) for path in extra_paths)
    items = []
    for drive in sorted(drives):
        bin_root = os.path.join(drive, BIN_NAME)
        try:
            batches = sorted(os.listdir(bin_root))
        except OSError:
            continue
        for batch in batches:
            batch_dir = os.path.join(bin_root, batch)
            for folder, _, names in os.walk(batch_dir):
                for name in sorted(names):
                    stored = os.path.join(folder, name)
                    try:
                        size = os.path.getsize(stored)
                    except OSError:
                        continue
                    items.append(SimpleNamespace(
                        stored=stored,
                        original=os.path.join(drive, os.path.relpath(stored, batch_dir)),
                        batch=batch,
                        size=size,
                    ))
    return items


def _remove_empty_bin_folders(item):
    stop = os.path.normcase(bin_dir(item.stored))
    folder = os.path.dirname(item.stored)
    while os.path.normcase(folder).startswith(stop):
        try:
            os.rmdir(folder)
        except OSError:
            break
        folder = os.path.dirname(folder)


def restore_from_bin(item):
    """Put a binned file back where it was; never replaces an existing file."""
    if os.path.lexists(item.original):
        raise RuntimeError("another file is at the original place now")
    os.makedirs(os.path.dirname(item.original), exist_ok=True)
    os.rename(item.stored, item.original)
    _remove_empty_bin_folders(item)


def discard_from_bin(item):
    move_to_recycle_bin(item.stored)
    _remove_empty_bin_folders(item)


class App:
    PREVIEW = (440, 180)

    def __init__(self, root):
        self.root = root
        self.messages = queue.Queue()
        self.cancel = threading.Event()
        self.files = {}
        self.marked = set()
        self.skipped = []
        self.result = None
        self.preview_image = None
        root.title("Dupe Finder")
        root.geometry("1200x860")
        root.minsize(900, 640)
        self._build()
        self._set_busy(False)
        root.after(80, self._poll)

    # ---------------------------------------------------------------- layout

    def _build(self):
        root = self.root
        style = ttk.Style()
        line = tk.font.nametofont("TkDefaultFont").metrics("linespace")
        style.configure("Treeview", rowheight=int(line * 1.7))
        style.configure("Danger.TButton", foreground="#a01818")

        top = ttk.LabelFrame(root, text=" 1   Folders to check ")
        top.pack(fill="x", padx=10, pady=(10, 4))
        row = ttk.Frame(top)
        row.pack(fill="x", padx=8, pady=(8, 4))
        self.path_var = tk.StringVar()
        entry = ttk.Entry(row, textvariable=self.path_var)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda e: self._add_folder())
        ttk.Button(row, text="\U0001F4C2  Browse…", command=self._browse).pack(side="left", padx=(6, 0))
        ttk.Button(row, text="✚  Add to list", command=self._add_folder).pack(side="left", padx=(6, 0))

        row = ttk.Frame(top)
        row.pack(fill="x", padx=8, pady=(0, 8))
        self.folder_list = tk.Listbox(row, height=3, activestyle="none")
        self.folder_list.pack(side="left", fill="x", expand=True)
        side = ttk.Frame(row)
        side.pack(side="left", fill="y", padx=(6, 0))
        self.remove_btn = ttk.Button(side, text="✖  Remove", command=self._remove_folder)
        self.remove_btn.pack(fill="x")
        self.scan_btn = ttk.Button(side, text="\U0001F50D  Find duplicates", command=self._start_scan)
        self.scan_btn.pack(fill="x", pady=(4, 0))
        self.stop_btn = ttk.Button(side, text="■  Stop", command=self.cancel.set)
        self.stop_btn.pack(fill="x", pady=(4, 0))

        bottom = ttk.Frame(root)
        bottom.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        self.delete_btn = ttk.Button(bottom, style="Danger.TButton", command=self._start_delete)
        self.delete_btn.pack(side="right")
        self.bin_btn = ttk.Button(bottom, command=self._show_bin)
        self.bin_btn.pack(side="right", padx=(0, 8))
        self.skipped_btn = ttk.Button(bottom, command=self._show_skipped)
        self.progress = ttk.Progressbar(bottom, length=180, maximum=1.0)
        self.progress.pack(side="left")
        self.status_var = tk.StringVar(value="Add a folder, then press Find duplicates.")
        ttk.Label(bottom, textvariable=self.status_var).pack(side="left", padx=8)

        compare = ttk.LabelFrame(root, text=" 3   Compare ")
        compare.pack(side="bottom", fill="x", padx=10, pady=4)
        compare.columnconfigure(0, weight=1, uniform="side")
        compare.columnconfigure(1, weight=1, uniform="side")
        self.sides = []
        for column in (0, 1):
            frame = ttk.Frame(compare)
            frame.grid(row=0, column=column, sticky="nsew", padx=8, pady=6)
            title = ttk.Label(frame, font=("Segoe UI", 9, "bold"))
            title.pack(anchor="w")
            picture = tk.Label(frame, height=self.PREVIEW[1], width=self.PREVIEW[0], bg="#f2f2f2",
                               fg="#444444", justify="left", anchor="center", font=("Consolas", 8))
            picture.pack(fill="x", pady=4)
            details = ttk.Label(frame, justify="left", wraplength=540)
            details.pack(anchor="w", fill="x")
            buttons = ttk.Frame(frame)
            buttons.pack(anchor="w", pady=(4, 0))
            side = SimpleNamespace(title=title, picture=picture, details=details, path=None)
            ttk.Button(buttons, text="↗  Open file",
                       command=lambda s=side: self._open(s.path)).pack(side="left")
            ttk.Button(buttons, text="\U0001F4C2  Show in folder",
                       command=lambda s=side: self._reveal(s.path)).pack(side="left", padx=(6, 0))
            self.sides.append(side)
        self.blank = tk.PhotoImage(width=1, height=1)
        self._show_compare(None, None)

        review = ttk.LabelFrame(root, text=" 2   Review ")
        review.pack(fill="both", expand=True, padx=10, pady=4)
        bar = ttk.Frame(review)
        bar.pack(fill="x", padx=8, pady=(8, 4))
        self.review_buttons = [
            ttk.Button(bar, text="✔  Mark all copies", command=self._mark_all_copies),
            ttk.Button(bar, text="↺  Clear marks", command=self._clear_marks),
            ttk.Button(bar, text="★  Keep only this one", command=self._keep_only_this),
            ttk.Button(bar, text="☑  Mark / unmark  (Space)", command=self._toggle_selected),
        ]
        for button in self.review_buttons:
            button.pack(side="left", padx=(0, 6))
        self.summary_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.summary_var).pack(side="right")

        holder = ttk.Frame(review)
        holder.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        columns = ("decision", "folder", "modified", "created")
        self.tree = ttk.Treeview(holder, columns=columns, selectmode="extended")
        self.tree.heading("#0", text="File", anchor="w")
        self.tree.heading("decision", text="Decision", anchor="w")
        self.tree.heading("folder", text="Folder", anchor="w")
        self.tree.heading("modified", text="Modified", anchor="w")
        self.tree.heading("created", text="Created", anchor="w")
        self.tree.column("#0", width=330, stretch=False)
        self.tree.column("decision", width=170, stretch=False)
        self.tree.column("folder", width=380)
        self.tree.column("modified", width=125, stretch=False)
        self.tree.column("created", width=125, stretch=False)
        self.tree.tag_configure("group", background="#e8eef7", font=("Segoe UI", 9, "bold"))
        self.tree.tag_configure("delete", foreground="#b01818", background="#fdeeee")
        self.tree.tag_configure("original", foreground="#17691f")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<space>", lambda e: self._toggle_selected())
        self.tree.bind("<Double-1>", self._on_double_click)

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for button in (self.scan_btn, self.remove_btn, self.delete_btn, self.bin_btn, *self.review_buttons):
            button.configure(state=state)
        self.stop_btn.configure(state="normal" if busy else "disabled")
        if not busy:
            self.progress.configure(value=0)
            self._update_totals()
            self._update_bin_button()

    def _update_bin_button(self):
        items = bin_items(self.folder_list.get(0, "end"))
        size = format_size(sum(item.size for item in items))
        self.bin_btn.configure(
            text=f"\U0001F5D1  Deleted files  ({len(items):,} · {size})" if items
            else "\U0001F5D1  Deleted files")

    def _show_bin(self):
        if not self.busy:
            BinWindow(self)

    # --------------------------------------------------------------- folders

    def _browse(self):
        folder = filedialog.askdirectory(title="Choose a folder to check")
        if folder:
            self.path_var.set(os.path.normpath(folder))
            self._add_folder()

    def _add_folder(self):
        text = self.path_var.get().strip().strip('"')
        if not text:
            return True
        folder = os.path.abspath(text)
        if not os.path.isdir(folder):
            messagebox.showwarning("Folder not found", f"This is not a folder:\n{text}")
            return False
        if folder not in self.folder_list.get(0, "end"):
            self.folder_list.insert("end", folder)
        self.path_var.set("")
        return True

    def _remove_folder(self):
        for index in reversed(self.folder_list.curselection()):
            self.folder_list.delete(index)

    # ------------------------------------------------------------------ scan

    def _start_scan(self):
        if self.busy or not self._add_folder():
            return
        roots = list(self.folder_list.get(0, "end"))
        if not roots:
            messagebox.showinfo("No folder", "Type or paste a folder path, or use Browse.")
            return
        self._clear_results()
        self.cancel.clear()
        self._set_busy(True)
        threading.Thread(target=self._scan_worker, args=(roots,), daemon=True).start()

    def _scan_worker(self, roots):
        try:
            result = find_duplicates(
                roots,
                progress=lambda text, fraction=None: self.messages.put(("progress", text, fraction)),
                cancelled=self.cancel.is_set,
            )
            self.messages.put(("scanned", result))
        except Cancelled:
            self.messages.put(("stopped", "Scan stopped."))
        except Exception as err:
            self.messages.put(("stopped", f"Scan failed: {err}"))

    def _poll(self):
        try:
            while True:
                message = self.messages.get_nowait()
                kind = message[0]
                if kind == "progress":
                    self.status_var.set(message[1])
                    self.progress.configure(value=message[2] or 0)
                elif kind == "scanned":
                    self._show_result(message[1])
                elif kind == "stopped":
                    self._set_busy(False)
                    self.status_var.set(message[1])
                elif kind == "deleted":
                    self._after_delete(message[1], message[2])
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _clear_results(self):
        self.tree.delete(*self.tree.get_children())
        self.files.clear()
        self.marked.clear()
        self.skipped = []
        self.result = None
        self.skipped_btn.pack_forget()
        self._show_compare(None, None)

    def _show_result(self, result):
        self.result = result
        self.skipped = result.skipped
        for group in result.groups:
            group_id = self.tree.insert("", "end", open=True, tags=("group",))
            for f in group:
                iid = self.tree.insert(group_id, "end", text=os.path.basename(f.path))
                self.files[iid] = f
            self._refresh_group(group_id)
        if self.skipped:
            self.skipped_btn.configure(text=f"⚠  {len(self.skipped):,} not checked")
            self.skipped_btn.pack(side="right", padx=(0, 8))
        self._set_busy(False)
        note = f", {result.empty_files:,} empty files ignored" if result.empty_files else ""
        self.status_var.set(
            f"Checked {result.total_files:,} files in {result.seconds:.1f} s{note}."
            if result.groups else
            f"No duplicates among {result.total_files:,} files{note}."
        )
        first = self.tree.get_children()
        if first:
            self.tree.selection_set(self.tree.get_children(first[0])[0])
            self.tree.focus_set()

    # ----------------------------------------------------------------- marks

    def _refresh_group(self, group_id):
        children = self.tree.get_children(group_id)
        if not children:
            return
        size = self.files[children[0]].size
        marked = sum(1 for iid in children if iid in self.marked)
        text = f"{len(children)} identical files  ·  {format_size(size)} each"
        self.tree.item(group_id, text=text,
                       values=(f"{marked} marked" if marked else "", "", "", ""))
        for index, iid in enumerate(children):
            f = self.files[iid]
            if iid in self.marked:
                decision, tags = "♻  DELETE", ("delete",)
            elif index == 0:
                decision, tags = "✔  keep (likely original)", ("original",)
            else:
                decision, tags = "✔  keep", ()
            self.tree.item(iid, tags=tags, values=(
                decision, os.path.dirname(f.path), format_time(f.modified), format_time(f.created)))

    def _refresh_all(self):
        for group_id in self.tree.get_children():
            self._refresh_group(group_id)
        self._update_totals()
        self._on_select()

    def _update_totals(self):
        groups = self.tree.get_children()
        copies = sum(len(self.tree.get_children(g)) - 1 for g in groups)
        space = sum(self.files[self.tree.get_children(g)[0]].size * (len(self.tree.get_children(g)) - 1)
                    for g in groups)
        self.summary_var.set(
            f"{len(groups):,} sets  ·  {copies:,} extra copies  ·  {format_size(space)}" if groups else "")
        marked_size = sum(self.files[iid].size for iid in self.marked)
        self.delete_btn.configure(
            text=f"♻  Delete {len(self.marked):,} marked  ({format_size(marked_size)})"
            if self.marked else "♻  Delete marked")
        if not self.busy:
            self.delete_btn.configure(state="normal" if self.marked else "disabled")

    def _selected_files(self):
        return [iid for iid in self.tree.selection() if iid in self.files]

    def _toggle_selected(self):
        if self.busy:
            return
        refused = False
        for iid in self._selected_files():
            if iid in self.marked:
                self.marked.discard(iid)
            else:
                siblings = self.tree.get_children(self.tree.parent(iid))
                if any(s != iid and s not in self.marked for s in siblings):
                    self.marked.add(iid)
                else:
                    refused = True
        self._refresh_all()
        if refused:
            self.status_var.set("One file of every set has to stay, so the last one was not marked.")

    def _on_double_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid in self.files:
            self.tree.selection_set(iid)
            self._toggle_selected()
            return "break"

    def _mark_all_copies(self):
        self.marked.clear()
        for group_id in self.tree.get_children():
            self.marked.update(self.tree.get_children(group_id)[1:])
        self._refresh_all()

    def _clear_marks(self):
        self.marked.clear()
        self._refresh_all()

    def _keep_only_this(self):
        for iid in self._selected_files():
            for sibling in self.tree.get_children(self.tree.parent(iid)):
                self.marked.add(sibling)
        for iid in self._selected_files():
            self.marked.discard(iid)
        self._refresh_all()

    # --------------------------------------------------------------- compare

    def _on_select(self, event=None):
        selection = self.tree.selection()
        if not selection:
            self._show_compare(None, None)
            return
        iid = selection[0]
        if iid not in self.files:
            children = self.tree.get_children(iid)
            if len(children) < 2:
                return
            iid = children[0]
        siblings = [s for s in self.tree.get_children(self.tree.parent(iid)) if s != iid]
        kept = [s for s in siblings if s not in self.marked]
        other = (kept or siblings)[0]
        self._show_compare(iid, other)

    def _describe(self, iid):
        f = self.files[iid]
        state = "marked for deletion" if iid in self.marked else "stays"
        return (f"{f.path}\n{format_size(f.size)}  ·  modified {format_time(f.modified)}"
                f"  ·  created {format_time(f.created)}  ·  {state}")

    def _show_compare(self, left, right):
        if left is None:
            for side, title in zip(self.sides, ("Selected file", "Its identical twin")):
                side.title.configure(text=title)
                side.picture.configure(image=self.blank, text="", compound="center")
                side.details.configure(text="")
                side.path = None
            return
        image, text = self._preview(self.files[left].path)
        self.preview_image = image
        titles = ("Selected file", "Identical file, every byte matches")
        for side, iid, title in zip(self.sides, (left, right), titles):
            side.title.configure(text=title)
            side.picture.configure(image=image or self.blank, text=text, compound="center")
            side.details.configure(text=self._describe(iid))
            side.path = self.files[iid].path

    def _preview(self, path):
        """Return (image, text) for the preview boxes; one of them is empty."""
        width, height = self.PREVIEW
        extension = os.path.splitext(path)[1].lower()
        try:
            if Image is not None and extension in PIL_IMAGES:
                with Image.open(path) as picture:
                    picture.draft("RGB", (width * 2, height * 2))
                    picture = ImageOps.exif_transpose(picture)
                    picture.thumbnail((width, height))
                    return ImageTk.PhotoImage(picture.convert("RGBA")), ""
            if Image is None and extension in TK_IMAGES:
                picture = tk.PhotoImage(file=path)
                shrink = math.ceil(max(picture.width() / width, picture.height() / height, 1))
                return picture.subsample(shrink), ""
            with open(path, "rb") as fh:
                data = fh.read(2048)
        except Exception as err:
            return None, f"No preview: {err}"
        if b"\0" not in data:
            lines = data.decode("utf-8", errors="replace").splitlines()[:14]
            return None, "\n".join(line[:70] for line in lines)
        if Image is None and extension in PIL_IMAGES:
            return None, "No built-in preview for this picture type.\nUse Open file to look at it."
        return None, "No preview for this file type.\nUse Open file to look at it."

    def _open(self, path):
        if path:
            try:
                os.startfile(path)
            except OSError as err:
                messagebox.showwarning("Cannot open", str(err))

    def _reveal(self, path):
        if path:
            subprocess.Popen(f'explorer /select,"{path}"')

    # ---------------------------------------------------------------- delete

    def _start_delete(self):
        if self.busy or not self.marked:
            return
        jobs = []
        for group_id in self.tree.get_children():
            children = self.tree.get_children(group_id)
            keepers = [self.files[iid].path for iid in children if iid not in self.marked]
            if not keepers:
                continue
            jobs.extend((iid, self.files[iid].path, keepers) for iid in children if iid in self.marked)
        size = sum(self.files[iid].size for iid, _, _ in jobs)
        if not messagebox.askyesno(
            "Delete marked files",
            f"Delete {len(jobs):,} marked files ({format_size(size)})?\n\n"
            "Each one is compared byte by byte with a file that stays, right before it is moved. "
            "A file that no longer matches is left alone.\n\n"
            f"They go to the \"{BIN_NAME}\" folder on their own drive. "
            "You can put them back any time with the Deleted files button.",
        ):
            return
        self.cancel.clear()
        self._set_busy(True)
        threading.Thread(target=self._delete_worker, args=(jobs,), daemon=True).start()

    def _delete_worker(self, jobs):
        moved, failed = [], []
        batch = datetime.now().strftime("%Y-%m-%d %H.%M.%S")
        for index, (iid, path, keepers) in enumerate(jobs):
            if self.cancel.is_set():
                break
            self.messages.put(("progress", f"Checking and moving {index + 1:,} of {len(jobs):,}…", index / len(jobs)))
            try:
                keeper = verified_keeper(path, keepers)
                move_to_bin(path, batch)
                moved.append(iid)
                with open(LOG_FILE, "a", encoding="utf-8") as log:
                    log.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\tdeleted\t{path}\tkept\t{keeper}\n")
            except Exception as err:
                failed.append((path, str(err)))
        self.messages.put(("deleted", moved, failed))

    def _after_delete(self, moved, failed):
        for iid in moved:
            self.tree.delete(iid)
            self.marked.discard(iid)
            del self.files[iid]
        for group_id in self.tree.get_children():
            children = self.tree.get_children(group_id)
            if len(children) < 2:
                for iid in children:
                    self.marked.discard(iid)
                    del self.files[iid]
                self.tree.delete(group_id)
        self._set_busy(False)
        self._refresh_all()
        self.status_var.set(f"Deleted {len(moved):,} files. They are in Deleted files if you want them back.")
        if failed:
            shown = "\n".join(f"{path}\n    {why}" for path, why in failed[:8])
            more = f"\n… and {len(failed) - 8} more" if len(failed) > 8 else ""
            messagebox.showwarning(
                "Some files were left alone",
                f"Moved {len(moved):,}. Left {len(failed):,} where they are:\n\n{shown}{more}")

    def _show_skipped(self):
        window = tk.Toplevel(self.root)
        window.title("Not checked")
        window.geometry("900x420")
        text = tk.Text(window, wrap="none", font=("Consolas", 9))
        scroll = ttk.Scrollbar(window, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.insert("end", "These were not compared, so they never appear as duplicates.\n\n")
        for path, why in self.skipped:
            text.insert("end", f"{path}\n    {why}\n")
        text.configure(state="disabled")


class BinWindow:
    """Lists the files in the bin and puts them back or sends them on."""

    def __init__(self, app):
        self.app = app
        self.items = {}
        window = self.window = tk.Toplevel(app.root)
        window.title("Deleted files")
        window.geometry("1050x520")
        window.transient(app.root)

        bar = ttk.Frame(window)
        bar.pack(fill="x", padx=10, pady=(10, 6))
        ttk.Button(bar, text="↩  Restore selected",
                   command=lambda: self._restore(self.tree.selection())).pack(side="left")
        ttk.Button(bar, text="↩  Restore all",
                   command=lambda: self._restore(self.tree.get_children())).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="\U0001F4C2  Show in bin folder", command=self._reveal).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="♻  Send selected to Windows Recycle Bin", style="Danger.TButton",
                   command=self._discard).pack(side="right")

        self.info_var = tk.StringVar()
        ttk.Label(window, textvariable=self.info_var).pack(side="bottom", anchor="w", padx=10, pady=(4, 10))

        holder = ttk.Frame(window)
        holder.pack(fill="both", expand=True, padx=10)
        self.tree = ttk.Treeview(holder, columns=("folder", "size", "deleted"), selectmode="extended")
        self.tree.heading("#0", text="File", anchor="w")
        self.tree.heading("folder", text="Was in", anchor="w")
        self.tree.heading("size", text="Size", anchor="w")
        self.tree.heading("deleted", text="Deleted", anchor="w")
        self.tree.column("#0", width=300, stretch=False)
        self.tree.column("folder", width=460)
        self.tree.column("size", width=90, stretch=False)
        self.tree.column("deleted", width=150, stretch=False)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.app._open(self._selected_path()))
        self._reload()

    def _reload(self, note=""):
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        for item in reversed(bin_items(self.app.folder_list.get(0, "end"))):
            iid = self.tree.insert("", "end", text=os.path.basename(item.original), values=(
                os.path.dirname(item.original), format_size(item.size), item.batch.replace(".", ":")))
            self.items[iid] = item
        size = format_size(sum(item.size for item in self.items.values()))
        summary = (f"{len(self.items):,} deleted files, {size}. They stay here until you restore them "
                   "or send them to the Windows Recycle Bin." if self.items else "Nothing here.")
        self.info_var.set(f"{note}  {summary}".strip())
        self.app._update_bin_button()

    def _selected_path(self):
        selection = self.tree.selection()
        return self.items[selection[0]].stored if selection else None

    def _reveal(self):
        self.app._reveal(self._selected_path())

    def _apply(self, iids, action, done):
        self.window.configure(cursor="watch")
        self.window.update_idletasks()
        count, failed = 0, []
        for iid in iids:
            item = self.items[iid]
            try:
                action(item)
                count += 1
            except Exception as err:
                failed.append((item.original, _reason(err) if isinstance(err, OSError) else str(err)))
        self.window.configure(cursor="")
        self._reload(f"{done} {count:,} file{'' if count == 1 else 's'}.")
        if failed:
            shown = "\n".join(f"{path}\n    {why}" for path, why in failed[:8])
            more = f"\n… and {len(failed) - 8} more" if len(failed) > 8 else ""
            messagebox.showwarning("Some files stayed in the bin", f"{shown}{more}", parent=self.window)

    def _restore(self, iids):
        if iids:
            self._apply(iids, restore_from_bin, "Restored")

    def _discard(self):
        iids = self.tree.selection()
        if iids and messagebox.askyesno(
            "Send to Windows Recycle Bin",
            f"Send {len(iids):,} selected files to the Windows Recycle Bin?\n\n"
            "They leave this list. Until you empty the Windows Recycle Bin you can still get them back from there.",
            parent=self.window,
        ):
            self._apply(iids, discard_from_bin, "Sent on")


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    try:
        root.iconbitmap(default=os.path.join(BUNDLE_DIR, "assets", "icon.ico"))
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
