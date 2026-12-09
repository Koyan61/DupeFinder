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
import json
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
from urllib.parse import unquote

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

# Kept at the top of every deletion folder in the bin: which file stayed for each deleted one.
KEPT_LIST = "Kept originals.tsv"

# Folders a program keeps for itself. Their files often match byte for byte
# across projects, and removing one breaks the project, so they are not scanned.
NEVER_SCANNED = {
    ".git", ".svn", ".hg", ".godot", ".import", "node_modules", "__pycache__", ".vs", ".idea",
    "$recycle.bin", "system volume information",
}

# Results with more sets than this start collapsed, one row per set.
AUTO_EXPAND_SETS = 20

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


# Interface language: "en" or "tr". The English texts in the code are the keys of TURKISH.
LANGUAGE = "en"

_TURKISH_MARKS = str.maketrans(",.", ".,")

TURKISH = {
    # top bar and section 1
    "Find exact copies, compare them, delete them safely.": "Birebir kopyaları bulun, karşılaştırın, güvenle silin.",
    "Dark mode": "Koyu mod",
    "Light mode": "Açık mod",
    "Choose folders": "Klasörleri seçin",
    "Everything inside them is checked, subfolders too.": "İçlerindeki her şey taranır, alt klasörler de.",
    "Paste a folder path here, or press Browse": "Buraya bir klasör yolu yapıştırın ya da Gözat'a basın",
    "Browse": "Gözat",
    "Add to list": "Listeye ekle",
    "No folders yet. The folders you add are listed here.": "Henüz klasör yok. Eklediğiniz klasörler burada listelenir.",
    "Remove from list": "Listeden çıkar",
    "Smart search": "Akıllı arama",
    "Also finds which copies your projects really use, and keeps those.\nTakes longer, because it reads your project files.":
        "Projelerinizin gerçekten kullandığı kopyaları da bulur ve onları korur.\nProje dosyalarınızı okuduğu için daha uzun sürer.",
    "Find duplicates": "Kopyaları bul",
    "Stop": "Durdur",
    "Choose a folder to check": "Taranacak klasörü seçin",
    "Folder not found": "Klasör bulunamadı",
    "This is not a folder:\n{path}": "Bu bir klasör değil:\n{path}",
    "No folder": "Klasör yok",
    "Type or paste a folder path, or use Browse.": "Bir klasör yolu yazın ya da yapıştırın, veya Gözat'ı kullanın.",

    # section 2
    "Review": "İncele",
    "One row per set of identical files. Mark the copies you don't need. Click a column title to sort.":
        "Her satır, birbirinin aynısı olan dosyalardan bir grup. Gereksiz kopyaları işaretleyin. Sıralamak için sütun başlığına tıklayın.",
    "Mark all copies": "Tüm kopyaları işaretle",
    "Clear marks": "İşaretleri temizle",
    "Keep only this one": "Yalnızca bunu tut",
    "Mark / unmark  (Space)": "İşaretle / kaldır  (Boşluk)",
    "Collapse all": "Tümünü daralt",
    "Expand all": "Tümünü genişlet",
    "File": "Dosya",
    "Decision": "Karar",
    "Folder": "Klasör",
    "Last changed": "Son değişiklik",
    "Created here": "Burada oluşturulma",
    "Sets: {sets}  ·  Extra copies: {copies}  ·  {size}": "Grup: {sets}  ·  Fazla kopya: {copies}  ·  {size}",
    "(+{count} other names)": "(+{count} başka ad)",
    "(+1 other name)": "(+1 başka ad)",
    "(+{count} more folders)": "(+{count} klasör daha)",
    "(+1 more folder)": "(+1 klasör daha)",
    "{count} files  ·  {size} each": "{count} dosya  ·  her biri {size}",
    "  ·  {count} in use": "  ·  {count} kullanımda",
    "  ·  {count} marked": "  ·  {count} işaretli",
    "Delete": "Sil",
    "Delete  ·  in use!": "Sil  ·  kullanımda!",
    "Keep": "Tut",
    "Keep  ·  in use": "Tut  ·  kullanımda",
    "Keep  ·  likely original": "Tut  ·  muhtemelen asıl",
    "One file of every set has to stay, so the last one was not marked.":
        "Her gruptan bir dosya kalmak zorunda, bu yüzden sonuncusu işaretlenmedi.",

    # section 3
    "Compare": "Karşılaştır",
    "YOU SELECTED": "SEÇTİĞİNİZ",
    "COMPARED WITH": "KARŞILAŞTIRILAN",
    "Used by": "Kullanan",
    "Open file": "Dosyayı aç",
    "Show in folder": "Klasörde göster",
    "Click a file in Review to see it next to its identical twin.":
        "Birebir aynısıyla yan yana görmek için İncele'de bir dosyaya tıklayın.",
    "Identical: every byte matches ({size} each).   They differ only in {what}, shown in orange.":
        "Aynı: her bayt eşleşiyor (her biri {size}).   Yalnızca şunlar farklı, turuncu ile gösterilir: {what}.",
    "name": "ad",
    "folder": "klasör",
    "last change": "son değişiklik",
    "created date": "oluşturulma tarihi",
    "(the later one, as copies are)": "(daha yeni olan; kopyalarda böyle olur)",
    "In use, yet marked for deletion": "Kullanımda, ama silinmek üzere işaretli",
    "Marked for deletion": "Silinmek üzere işaretli",
    "In use  ·  stays": "Kullanımda  ·  kalıyor",
    "Likely original  ·  stays": "Muhtemelen asıl  ·  kalıyor",
    "Copy  ·  stays": "Kopya  ·  kalıyor",
    "(+{count} more)": "(+{count} tane daha)",
    "nothing found": "bulunamadı",
    "not checked (Smart search is off)": "bakılmadı (Akıllı arama kapalı)",
    "No preview: {error}": "Önizleme yok: {error}",
    "No built-in preview for this picture type.\nUse Open file to look at it.":
        "Bu resim türü için yerleşik önizleme yok.\nBakmak için Dosyayı aç'ı kullanın.",
    "No preview for this file type.\nUse Open file to look at it.":
        "Bu dosya türü için önizleme yok.\nBakmak için Dosyayı aç'ı kullanın.",
    "Cannot open": "Açılamıyor",

    # bottom bar, scanning and deleting
    "Add a folder, then press Find duplicates.": "Bir klasör ekleyin, sonra Kopyaları bul'a basın.",
    "Delete marked": "İşaretlileri sil",
    "Delete {count} marked  ({size})": "{count} işaretliyi sil  ({size})",
    "Deleted files": "Silinen dosyalar",
    "Deleted files  ({count} · {size})": "Silinen dosyalar  ({count} · {size})",
    "{count} not checked": "{count} taranmadı",
    "Listing files…  {count} found": "Dosyalar listeleniyor…  {count} bulundu",
    "Comparing file beginnings…  {done} of {total}": "Dosya başlangıçları karşılaştırılıyor…  {done} / {total}",
    "Reading full contents…  {done} of {total}": "İçeriğin tamamı okunuyor…  {done} / {total}",
    "Smart search: listing the copies…": "Akıllı arama: kopyalar listeleniyor…",
    "Smart search: reading files that may use the copies…  {count} read":
        "Akıllı arama: kopyaları kullanıyor olabilecek dosyalar okunuyor…  {count} okundu",
    "Scan stopped.": "Tarama durduruldu.",
    "Scan failed: {error}": "Tarama başarısız: {error}",
    "Checked {files} files in {seconds} s{note}.": "{files} dosya {seconds} sn içinde tarandı{note}.",
    "No duplicates among {files} files{note}.": "{files} dosya arasında kopya yok{note}.",
    ", empty files ignored: {count}": ", yok sayılan boş dosya: {count}",
    ", internal folders such as .git left alone: {count}": ", dokunulmayan .git gibi iç klasör: {count}",
    ". Smart search read {files} files; copies in use: {copies}":
        ". Akıllı arama {files} dosya okudu; kullanımdaki kopya: {copies}",
    "Delete marked files": "İşaretli dosyaları sil",
    'Delete the marked files ({count}, {size})?\n\n{warning}Each one is compared byte by byte with a file that stays, right before it is moved. A file that no longer matches is left alone.\n\nThey go to the "{bin}" folder on their own drive. You can put them back any time with the Deleted files button.':
        'İşaretli dosyalar silinsin mi ({count}, {size})?\n\n{warning}Her biri, taşınmadan hemen önce kalan bir dosyayla bayt bayt karşılaştırılır. Artık eşleşmeyen dosyaya dokunulmaz.\n\nDosyalar kendi sürücülerindeki "{bin}" klasörüne gider. Silinen dosyalar düğmesiyle istediğiniz zaman geri koyabilirsiniz.',
    "WARNING: other files use {count} of them. Whatever uses them will no longer find them.\n\n":
        "UYARI: Bunlardan {count} tanesini başka dosyalar kullanıyor. Onları kullananlar artık bulamayacak.\n\n",
    "Checking and moving {done} of {total}…": "Denetleniyor ve taşınıyor: {done} / {total}…",
    "Files deleted: {count}. They are in Deleted files if you want them back.":
        "Silinen dosya: {count}. Geri isterseniz Silinen dosyalar'da duruyorlar.",
    "… and {count} more": "… ve {count} tane daha",
    "Some files were left alone": "Bazı dosyalara dokunulmadı",
    "Moved {moved}. Left {left} where they are:\n\n{list}": "Taşınan: {moved}. Yerinde bırakılan: {left}:\n\n{list}",
    "Not checked": "Taranmayanlar",
    "These were not compared, so they never appear as duplicates.\n\n":
        "Bunlar karşılaştırılmadı, bu yüzden kopya olarak hiç görünmezler.\n\n",
    "bytes": "bayt",

    # reasons shown for single files
    "online-only cloud file, not downloaded": "yalnızca çevrimiçi bulut dosyası, indirilmedi",
    "changed while scanning": "tarama sırasında değişti",
    "same file on disk as {path} (hard link)": "diskte {path} ile aynı dosya (sabit bağlantı)",
    "no kept file with the same content exists any more": "aynı içeriğe sahip, kalan bir dosya artık yok",
    "the Recycle Bin is only supported on Windows": "Geri Dönüşüm Kutusu yalnızca Windows'ta desteklenir",
    "Windows could not move it to the Recycle Bin (code {code})":
        "Windows bunu Geri Dönüşüm Kutusu'na taşıyamadı (kod {code})",
    "another file is at the original place now": "asıl yerinde artık başka bir dosya var",

    # deleted files window
    "Restore selected": "Seçilenleri geri yükle",
    "Restore all": "Tümünü geri yükle",
    "Show in bin folder": "Çöp klasöründe göster",
    "Send selected to Windows Recycle Bin": "Seçilenleri Windows Geri Dönüşüm Kutusu'na gönder",
    "Was in": "Bulunduğu yer",
    "Size": "Boyut",
    "Deleted": "Silinme",
    "DELETED FILE": "SİLİNEN DOSYA",
    "THE FILE THAT WAS KEPT": "TUTULAN DOSYA",
    "Deleted  ·  in the bin": "Silindi  ·  çöpte",
    "Kept  ·  still there": "Tutuldu  ·  yerinde",
    "Missing": "Kayıp",
    "This file is no longer there.": "Bu dosya artık yerinde değil.",
    "Deleted files here: {count}, {size}. They stay until you restore them or send them to the Windows Recycle Bin.":
        "Buradaki silinmiş dosya: {count}, {size}. Geri yükleyene ya da Windows Geri Dönüşüm Kutusu'na gönderene kadar burada kalırlar.",
    "Nothing here.": "Burada bir şey yok.",
    "Click a deleted file to see it next to the file that was kept, before you remove it for good.":
        "Kalıcı olarak kaldırmadan önce, tutulan dosyayla yan yana görmek için silinen bir dosyaya tıklayın.",
    "Which file was kept is not written down for this one: it was deleted with an older version of Dupe Finder. Open it to check before you remove it.":
        "Bu dosya için hangi dosyanın tutulduğu kayıtlı değil: Dupe Finder'ın eski bir sürümüyle silinmiş. Kaldırmadan önce açıp kontrol edin.",
    "WARNING: the file that was kept is gone. The deleted file may be the only copy left. Restore it instead of removing it.":
        "UYARI: tutulan dosya artık yok. Silinen dosya elde kalan tek kopya olabilir. Kaldırmak yerine geri yükleyin.",
    "Checking that the two still match byte for byte…": "İkisinin hâlâ bayt bayt eşleştiği denetleniyor…",
    "Identical: every byte still matches. The deleted file is a true copy of the kept one, so removing it loses nothing.   Differences are shown in orange.":
        "Aynı: her bayt hâlâ eşleşiyor. Silinen dosya, tutulanın gerçek bir kopyası; kaldırınca hiçbir şey kaybolmaz.   Farklar turuncu ile gösterilir.",
    "WARNING: they no longer match. The kept file has changed since the deletion. Restore the deleted file if you still need what was in it.":
        "UYARI: artık eşleşmiyorlar. Tutulan dosya silme işleminden sonra değişmiş. İçindekine hâlâ ihtiyacınız varsa silinen dosyayı geri yükleyin.",
    "Could not compare them: {error}": "Karşılaştırılamadı: {error}",
    "Restored 1 file.": "1 dosya geri yüklendi.",
    "Restored {count} files.": "{count} dosya geri yüklendi.",
    "Sent on 1 file.": "1 dosya gönderildi.",
    "Sent on {count} files.": "{count} dosya gönderildi.",
    "Some files stayed in the bin": "Bazı dosyalar çöpte kaldı",
    "Send to Windows Recycle Bin": "Windows Geri Dönüşüm Kutusu'na gönder",
    "Send the selected files ({count}) to the Windows Recycle Bin?\n\nThey leave this list. Until you empty the Windows Recycle Bin you can still get them back from there.":
        "Seçili dosyalar ({count}) Windows Geri Dönüşüm Kutusu'na gönderilsin mi?\n\nBu listeden çıkarlar. Windows Geri Dönüşüm Kutusu'nu boşaltana kadar oradan geri alabilirsiniz.",
}


def tr(text, **values):
    """Return text in the interface language, with any {placeholders} filled in."""
    if LANGUAGE == "tr":
        text = TURKISH.get(text, text)
    return text.format(**values) if values else text


def num(n, digits=0):
    """Write a number with the language's thousands and decimal marks."""
    text = f"{n:,.{digits}f}"
    return text.translate(_TURKISH_MARKS) if LANGUAGE == "tr" else text


def windows_language():
    try:
        return "tr" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x1F else "en"
    except (AttributeError, OSError):
        return "en"


def format_size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{num(n, 0 if unit == 'bytes' else 1)} {tr(unit)}"
        n /= 1024


def format_time(t):
    return datetime.fromtimestamp(t).strftime("%d.%m.%Y %H:%M" if LANGUAGE == "tr" else "%Y-%m-%d %H:%M")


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
    total = empty = protected = 0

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
                        if entry.name.lower() in NEVER_SCANNED:
                            protected += 1
                        else:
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
                    skipped.append((entry.path, tr("online-only cloud file, not downloaded")))
                    continue
                if st.st_size == 0:
                    empty += 1
                    continue
                created = getattr(st, "st_birthtime", st.st_ctime)
                by_size[st.st_size].append(FileInfo(entry.path, st.st_size, st.st_mtime, created))
            tick(tr("Listing files…  {count} found", count=num(total)))

    candidates = [group for group in by_size.values() if len(group) > 1]
    count = sum(len(group) for group in candidates)
    by_head = defaultdict(list)
    done = 0
    for group in candidates:
        physical = {}
        for f in group:
            done += 1
            tick(tr("Comparing file beginnings…  {done} of {total}", done=num(done), total=num(count)), done / count)
            try:
                st = os.stat(f.path)
                if st.st_size != f.size:
                    skipped.append((f.path, tr("changed while scanning")))
                    continue
                # Two names for one file on disk (hard link) are not a copy.
                ident = (st.st_dev, st.st_ino)
                if st.st_ino and ident in physical:
                    skipped.append((f.path, tr("same file on disk as {path} (hard link)", path=physical[ident])))
                    continue
                physical[ident] = f.path
                with open(f.path, "rb") as fh:
                    head = fh.read(HEAD)
            except OSError as err:
                skipped.append((f.path, _reason(err)))
                continue
            if len(head) != min(f.size, HEAD):
                skipped.append((f.path, tr("changed while scanning")))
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
                            tr("Reading full contents…  {done} of {total}",
                               done=format_size(read_bytes), total=format_size(total_bytes)),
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
        protected_folders=protected,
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
    raise RuntimeError(tr("no kept file with the same content exists any more"))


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
        raise RuntimeError(tr("the Recycle Bin is only supported on Windows"))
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
        raise RuntimeError(tr("Windows could not move it to the Recycle Bin (code {code})", code=code))


def _drive_root(path):
    return os.path.splitdrive(os.path.abspath(path))[0] + os.sep


def bin_dir(path):
    """Return the bin folder of the drive that path is on."""
    return os.path.join(_drive_root(path), BIN_NAME)


def move_to_bin(path, batch, kept=None):
    """Move a file into its drive's bin, keeping its folder path below batch.

    kept is the identical file that stays; it is written down next to the
    deleted file so the two can be compared again later.
    """
    path = os.path.abspath(path)
    inside_drive = os.path.splitdrive(path)[1].lstrip(os.sep + "/")
    batch_dir = os.path.join(bin_dir(path), batch)
    target = os.path.join(batch_dir, inside_drive)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    os.rename(path, target)
    if kept:
        try:
            with open(os.path.join(batch_dir, KEPT_LIST), "a", encoding="utf-8") as fh:
                fh.write(f"{inside_drive}\t{kept}\n")
        except OSError:
            pass
    return target


def _kept_list(batch_dir):
    kept = {}
    try:
        with open(os.path.join(batch_dir, KEPT_LIST), encoding="utf-8") as fh:
            for line in fh:
                stored, _, original = line.rstrip("\n").partition("\t")
                if original:
                    kept[stored.lower()] = original
    except OSError:
        pass
    return kept


def bin_items(extra_paths=()):
    """List every file in the bins of all drives, oldest deletion first."""
    letters = [f"{c}:{os.sep}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]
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
            kept = _kept_list(batch_dir)
            for folder, _, names in os.walk(batch_dir):
                for name in sorted(names):
                    if folder == batch_dir and name == KEPT_LIST:
                        continue
                    stored = os.path.join(folder, name)
                    try:
                        size = os.path.getsize(stored)
                    except OSError:
                        continue
                    inside_drive = os.path.relpath(stored, batch_dir)
                    items.append(SimpleNamespace(
                        stored=stored,
                        original=os.path.join(drive, inside_drive),
                        batch=batch,
                        size=size,
                        kept=kept.get(inside_drive.lower()),
                    ))
    return items


def _remove_empty_bin_folders(item):
    bin_root = bin_dir(item.stored)
    batch_dir = os.path.normcase(os.path.join(bin_root, item.batch))
    folder = os.path.dirname(item.stored)
    while os.path.normcase(folder).startswith(batch_dir):
        try:
            if os.path.normcase(folder) == batch_dir and os.listdir(folder) == [KEPT_LIST]:
                os.remove(os.path.join(folder, KEPT_LIST))
            os.rmdir(folder)
        except OSError:
            return
        folder = os.path.dirname(folder)
    try:
        os.rmdir(bin_root)
    except OSError:
        pass


def restore_from_bin(item):
    """Put a binned file back where it was; never replaces an existing file."""
    if os.path.lexists(item.original):
        raise RuntimeError(tr("another file is at the original place now"))
    os.makedirs(os.path.dirname(item.original), exist_ok=True)
    os.rename(item.stored, item.original)
    _remove_empty_bin_folders(item)


def discard_from_bin(item):
    move_to_recycle_bin(item.stored)
    _remove_empty_bin_folders(item)


REFERENCE_READ_LIMIT = 16 * 1024 * 1024

# Pictures, sound, video, archives and programs do not name other files.
NOT_READ_FOR_REFERENCES = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico", ".psd", ".tga", ".dds",
    ".exr", ".hdr", ".heic",
    ".wav", ".mp3", ".ogg", ".flac", ".aac", ".m4a", ".wma", ".aiff", ".opus",
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v",
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".cab", ".pak",
    ".ttf", ".otf", ".woff", ".woff2",
    ".exe", ".dll", ".pdb", ".lib", ".pyc", ".msi", ".sys", ".bin", ".class",
    ".pdf", ".docx", ".xlsx", ".pptx",
}

# Caches and version history list every file they have seen, which is not a use.
CACHE_FOLDERS = NEVER_SCANNED
UNITY_CACHE_FOLDERS = {"library", "temp", "logs", "obj"}
UNREAL_CACHE_FOLDERS = {"intermediate", "saved", "deriveddatacache", "binaries"}

_PATH_STOP = re.compile(rb'[\x00-\x1f"<>|*?]')
_WORD_START = re.compile(r"[\s(\[{=,;:'`#!&+]")
_UNITY_GUID = re.compile(rb"guid: ([0-9a-f]{32})")
_WIDE_ASCII = re.compile(rb"([\x20-\x7e])\x00")
_UNREAL_PACKAGE = re.compile(rb"/Game/[^\x00-\x1f\"<>|*?.:']+")


def _unity_guid(path):
    try:
        with open(path + ".meta", "rb") as fh:
            found = _UNITY_GUID.search(fh.read(4096))
    except OSError:
        return None
    return found.group(1) if found else None


def _unreal_package(path):
    """Return the /Game/... name Unreal uses for an asset under a Content folder."""
    folder, name = os.path.split(path.lower())
    stem, ending = os.path.splitext(name)
    parts = folder.split(os.sep)
    if ending not in (".uasset", ".umap") or "content" not in parts:
        return None
    inner = len(parts) - 1 - parts[::-1].index("content")
    return "/".join(["/game"] + parts[inner + 1:] + [stem])


def _written_names(data, extensions, names):
    """Yield (file name, folders written before it) for every known name in data."""
    for match in extensions.finditer(data):
        end = match.end()
        piece = _PATH_STOP.split(data[max(0, end - 300):end])[-1]
        text = piece.decode("utf-8", errors="ignore").replace(chr(92), "/").lower()
        if "%" in text:
            text = unquote(text)
        *folders, last = text.split("/")
        for start in [0] + [found.end() for found in _WORD_START.finditer(last)]:
            if last[start:] in names:
                yield last[start:], folders[-6:]
                break


def _pointed_at(referrer, folders, candidates):
    """Pick which of the same-named files a mention means.

    The best match of the written folders wins, then the file nearest to the
    one that mentions it. A file does not count as using itself, and neither
    does its own companion file (name.ext.import, name.ext.meta).
    """
    ref_folder, ref_name = os.path.split(referrer.lower())
    here = ref_folder.split(os.sep)

    def is_own(path):
        folder, name = os.path.split(path.lower())
        return folder == ref_folder and (ref_name == name or ref_name.startswith(name + "."))

    best, winners = None, []
    for path in candidates:
        own = os.path.dirname(path.lower()).split(os.sep)
        written = 0
        for a, b in zip(reversed(own), reversed(folders)):
            if a != b:
                break
            written += 1
        near = 0
        for a, b in zip(own, here):
            if a != b:
                break
            near += 1
        score = (written, near)
        if best is None or score > best:
            best, winners = score, [path]
        elif score == best:
            winners.append(path)
    return [path for path in winners if not is_own(path)]


def find_usage(roots, groups, progress=None, cancelled=None):
    """Return {path: [files that mention it]} for the duplicate files in groups.

    Reads every file under roots that could name other files (scenes, scripts,
    project files, web pages, documents, engine assets) and looks for the
    duplicates' file names, for Unity's asset ids from their .meta files, and
    for the /Game/... names of Unreal assets.
    """
    progress = progress or (lambda text, fraction=None: None)
    cancelled = cancelled or (lambda: False)
    last_tick = [0.0]

    def tick(text):
        if cancelled():
            raise Cancelled()
        now = time.monotonic()
        if now - last_tick[0] >= 0.1:
            last_tick[0] = now
            progress(text, None)

    names = defaultdict(list)
    packages = defaultdict(list)
    guids = {}
    endings = set()
    set_of = {}
    for number, group in enumerate(groups):
        for f in group:
            set_of[f.path] = number
            name = os.path.basename(f.path).lower()
            ending = os.path.splitext(name)[1]
            if ending:
                names[name].append(f.path)
                endings.add(ending)
            guid = _unity_guid(f.path)
            if guid:
                guids[guid] = f.path
            package = _unreal_package(f.path)
            if package:
                packages[package].append(f.path)
            tick(tr("Smart search: listing the copies…"))
    if not names and not guids:
        return {}, 0

    ordered = sorted(endings, key=len, reverse=True) or [".\0"]
    plain = re.compile(
        b"(?:" + b"|".join(re.escape(e.encode("utf-8")) for e in ordered) + b")(?![A-Za-z0-9_])", re.IGNORECASE)
    wide = re.compile(
        b"|".join(re.escape(b"".join(bytes((c, 0)) for c in e.encode("ascii", "replace"))) for e in ordered),
        re.IGNORECASE)

    used = defaultdict(set)
    seen = set()
    read = 0

    def note(referrer, folders, candidates):
        # What a file says about its own identical copies is only its own name.
        own_set = set_of.get(referrer)
        for path in _pointed_at(referrer, folders, candidates):
            if own_set is None or set_of.get(path) != own_set:
                used[path].add(referrer)

    stack = [os.path.abspath(root) for root in roots]
    while stack:
        folder = stack.pop()
        key = os.path.normcase(folder)
        if key in seen or key == os.path.normcase(bin_dir(folder)):
            continue
        seen.add(key)
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue
        here = {entry.name.lower() for entry in entries}
        skipped = set(CACHE_FOLDERS)
        if "projectsettings" in here:
            skipped |= UNITY_CACHE_FOLDERS
        if any(name.endswith(".uproject") for name in here):
            skipped |= UNREAL_CACHE_FOLDERS
        for entry in entries:
            try:
                if _is_link(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() not in skipped:
                        stack.append(entry.path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if os.path.splitext(entry.name)[1].lower() in NOT_READ_FOR_REFERENCES:
                    continue
                st = entry.stat(follow_symlinks=False)
                if st.st_size == 0 or getattr(st, "st_file_attributes", 0) & CLOUD_ONLY:
                    continue
                with open(entry.path, "rb") as fh:
                    data = fh.read(REFERENCE_READ_LIMIT)
            except OSError:
                continue
            read += 1
            tick(tr("Smart search: reading files that may use the copies…  {count} read", count=num(read)))

            texts = [data]
            if wide.search(data):
                # Names stored two bytes per letter, as some programs and engines do.
                texts.append(_WIDE_ASCII.sub(rb"\1", data))
            for text in texts:
                for name, folders in _written_names(text, plain, names):
                    note(entry.path, folders, names[name])
            if packages:
                for found in set(_UNREAL_PACKAGE.findall(data)):
                    paths = packages.get(found.decode("utf-8", errors="ignore").lower())
                    if paths:
                        note(entry.path, [], paths)
            if guids:
                for guid in set(_UNITY_GUID.findall(data)):
                    if guid in guids:
                        note(entry.path, [], [guids[guid]])

    return {path: sorted(users) for path, users in used.items()}, read


SETTINGS_FILE = os.path.join(PROGRAM_DIR, "dupe_finder_settings.json")

THEMES = {
    "light": {
        "bg": "#f0f2f7", "surface": "#ffffff", "surface2": "#f6f7fb", "border": "#d9dde8",
        "text": "#1b1e28", "muted": "#687083", "disabled": "#a9afbd",
        "accent": "#4f63e0", "accent_hover": "#3f52c9", "accent_text": "#ffffff",
        "danger": "#d9412f", "danger_hover": "#c03525",
        "button": "#f4f5f9", "button_hover": "#e8ebf3", "button_press": "#dadeea",
        "select": "#dde3fb", "select_text": "#1b1e28",
        "group": "#eef1f8", "delete_bg": "#fdeceb", "delete_fg": "#b3261e", "original_fg": "#1a7f37",
        "preview": "#eef0f5", "scroll": "#c9cedb", "used_fg": "#3549c9",
        "used_bg": "#e4e8fd", "keep_bg": "#e3f5e8", "diff_fg": "#b35900", "marked_bg": "#fff0b0",
    },
    "dark": {
        "bg": "#14161b", "surface": "#1d2027", "surface2": "#252932", "border": "#333846",
        "text": "#e8eaf0", "muted": "#9aa2b3", "disabled": "#5b6272",
        "accent": "#6679f2", "accent_hover": "#7d8df5", "accent_text": "#ffffff",
        "danger": "#e0503f", "danger_hover": "#e86a5b",
        "button": "#2a2e39", "button_hover": "#343947", "button_press": "#3f4556",
        "select": "#333f80", "select_text": "#ffffff",
        "group": "#262a34", "delete_bg": "#3a2023", "delete_fg": "#ff9388", "original_fg": "#72d391",
        "preview": "#262a33", "scroll": "#454b5c", "used_fg": "#a3b0ff",
        "used_bg": "#272e58", "keep_bg": "#1c3325", "diff_fg": "#ffb561", "marked_bg": "#4f4312",
    },
}

# Glyphs of the icon font that ships with Windows.
ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
ICONS = {name: chr(code) for name, code in {
    "folder": 0xE8B7, "add": 0xE710, "remove": 0xE711, "search": 0xE721, "stop": 0xE71A,
    "check": 0xE73E, "clear": 0xE7A7, "star": 0xE734, "toggle": 0xE73A, "open": 0xE8A7,
    "reveal": 0xE838, "bin": 0xE81C, "delete": 0xE74D, "restore": 0xE7A7, "warning": 0xE7BA,
    "sun": 0xE706, "moon": 0xE708, "expand": 0xE70D, "collapse": 0xE70E, "box": 0xE739, "globe": 0xE774,
}.items()}


def windows_prefers_dark():
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as fh:
            settings = json.load(fh)
        return settings if isinstance(settings, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(settings, fh)
    except OSError:
        pass


def set_title_bar(window, dark):
    """Ask Windows for a dark or light title bar on this window."""
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except (AttributeError, OSError):
        pass


class Button(tk.Frame):
    """Flat button made of an icon glyph and a caption."""

    def __init__(self, parent, app, text="", icon="", command=None, kind="normal", pad=(12, 5)):
        super().__init__(parent, takefocus=1, highlightthickness=1)
        self.app = app
        self.command = command
        self.kind = kind
        self.enabled = True
        self.hover = self.pressed = False
        self.body = tk.Frame(self)
        self.body.pack(expand=True, padx=pad[0], pady=pad[1])
        self.icon = tk.Label(self.body, font=app.icon_font or app.font)
        self.caption = tk.Label(self.body, font=app.font)
        self.parts = (self, self.body, self.icon, self.caption)
        for part in self.parts:
            part.bind("<Enter>", self._enter)
            part.bind("<Leave>", self._leave)
            part.bind("<ButtonPress-1>", self._press)
            part.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", self._key)
        self.bind("<space>", self._key)
        app.buttons.append(self)
        self.set(text=text, icon=icon)
        self.restyle()

    def set(self, text=None, icon=None):
        if icon is not None:
            self.icon.configure(text=ICONS[icon] if icon and self.app.icon_font else "")
        if text is not None:
            self.source = text
            self.caption.configure(text=tr(text))
        self.icon.pack_forget()
        self.caption.pack_forget()
        has_icon = bool(self.icon.cget("text"))
        if has_icon:
            self.icon.pack(side="left")
        if self.caption.cget("text"):
            self.caption.pack(side="left", padx=(7 if has_icon else 0, 0))

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.restyle()

    def restyle(self):
        c = self.app.colors
        border = c["border"]
        if not self.enabled:
            bg, fg = c["button"], c["disabled"]
        elif self.kind == "outline":
            bg = c["button_hover"] if self.hover or self.pressed else c["surface"]
            fg = border = c["accent"]
        elif self.kind in ("primary", "danger"):
            base = "accent" if self.kind == "primary" else "danger"
            bg = border = c[base + "_hover"] if self.hover or self.pressed else c[base]
            fg = c["accent_text"]
        else:
            bg = c["button_press"] if self.pressed else c["button_hover"] if self.hover else c["button"]
            fg = c["text"]
        self.configure(bg=bg, highlightbackground=border, highlightcolor=c["text"],
                       cursor="hand2" if self.enabled else "arrow")
        self.body.configure(bg=bg)
        self.icon.configure(bg=bg, fg=fg)
        self.caption.configure(bg=bg, fg=fg)

    def _inside(self, event):
        return self.winfo_containing(event.x_root, event.y_root) in self.parts

    def _enter(self, event):
        self.hover = True
        self.restyle()

    def _leave(self, event):
        if not self._inside(event):
            self.hover = self.pressed = False
            self.restyle()

    def _press(self, event):
        if self.enabled:
            self.pressed = True
            self.restyle()

    def _release(self, event):
        fire = self.enabled and self.pressed and self._inside(event)
        self.pressed = False
        self.restyle()
        if fire and self.command:
            self.command()

    def _key(self, event):
        if self.enabled and self.command:
            self.command()


class App:
    PREVIEW = (250, 165)

    def __init__(self, root):
        self.root = root
        self.messages = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.files = {}
        self.marked = set()
        self.shown = {}
        self.used = {}
        self.skipped = []
        self.result = None
        self.preview_image = None

        global LANGUAGE
        self.settings = load_settings()
        LANGUAGE = self.settings.get("language")
        if LANGUAGE not in ("en", "tr"):
            LANGUAGE = windows_language()
        self.theme = self.settings.get("theme")
        if self.theme not in THEMES:
            self.theme = "dark" if windows_prefers_dark() else "light"
        self.smart = bool(self.settings.get("smart"))
        self.colors = THEMES[self.theme]
        self.themed = {}
        self.worded = {}
        self.sort = None
        self.status_text = lambda: ""
        self.buttons = []
        self.windows = [root]
        Font = tkinter.font.Font
        families = set(tkinter.font.families())
        icon_family = next((name for name in ICON_FONTS if name in families), None)
        self.font = Font(family="Segoe UI", size=10)
        self.small_font = Font(family="Segoe UI", size=9)
        self.bold_font = Font(family="Segoe UI", size=10, weight="bold")
        self.small_bold = Font(family="Segoe UI", size=9, weight="bold")
        self.title_font = Font(family="Segoe UI", size=15, weight="bold")
        self.icon_font = Font(family=icon_family, size=11) if icon_family else None

        root.title("Dupe Finder")
        root.geometry(f"1280x{min(980, root.winfo_screenheight() - 110)}")
        root.minsize(1000, 700)
        self._build()
        self._apply_theme()
        self._set_busy(False)
        root.after(80, self._poll)

    # ----------------------------------------------------------------- theme

    def paint(self, widget, **roles):
        """Colour a plain Tk widget from the theme and keep it in step with it."""
        self.themed.setdefault(widget, {}).update(roles)
        widget.configure(**{option: self.colors[key] for option, key in roles.items()})
        return widget

    def frame(self, parent, bg="surface", **options):
        return self.paint(tk.Frame(parent, **options), bg=bg)

    def label(self, parent, bg="surface", fg="text", **options):
        """A themed text label. A text given here is kept so it can be shown in the other language."""
        options.setdefault("font", self.font)
        source = options.get("text")
        if source:
            options["text"] = tr(source)
        widget = self.paint(tk.Label(parent, **options), bg=bg, fg=fg)
        if source:
            self.worded[widget] = source
        return widget

    def card(self, parent, number, title, hint=""):
        outer = self.paint(tk.Frame(parent, highlightthickness=1), bg="surface",
                           highlightbackground="border", highlightcolor="border")
        head = self.frame(outer)
        head.pack(fill="x", padx=16, pady=(12, 8))
        self.label(head, bg="accent", fg="accent_text", text=str(number), font=self.bold_font, width=2).pack(side="left")
        self.label(head, text=title, font=self.bold_font).pack(side="left", padx=(9, 0))
        if hint:
            self.label(head, fg="muted", font=self.small_font, text=hint).pack(side="left", padx=(12, 0), pady=(2, 0))
        return outer, head

    def compare_side(self, parent, role, rows):
        """Build one panel of a comparison: stripe, preview, label, name, facts and buttons."""
        panel = self.frame(parent, bg="surface2")
        stripe = self.paint(tk.Frame(panel, width=6), bg="border")
        stripe.pack(side="left", fill="y")
        picture = self.paint(
            tk.Label(panel, image=self.blank, compound="center", height=self.PREVIEW[1],
                     width=self.PREVIEW[0], justify="left", font=("Consolas", 8),
                     wraplength=self.PREVIEW[0] - 12),
            bg="preview", fg="muted")
        picture.pack(side="left", padx=(10, 0), pady=10)
        info = self.frame(panel, bg="surface2")
        info.pack(side="left", fill="both", expand=True, padx=12, pady=10)
        top = self.frame(info, bg="surface2")
        top.pack(fill="x")
        self.label(top, bg="surface2", fg="muted", font=self.small_bold, text=role).pack(side="left")
        chip = self.label(top, bg="surface2", fg="muted", font=self.small_bold, padx=9, pady=2)
        chip.pack(side="right")
        name = self.label(info, bg="surface2", font=self.bold_font, anchor="w", justify="left")
        name.pack(fill="x", pady=(5, 3))
        facts = self.frame(info, bg="surface2")
        facts.pack(fill="x")
        facts.columnconfigure(1, weight=1)
        values = {}
        for line, (key, caption) in enumerate(rows):
            self.label(facts, bg="surface2", fg="muted", font=self.small_font, text=caption,
                       anchor="w").grid(row=line, column=0, sticky="nw", padx=(0, 12))
            values[key] = self.label(facts, bg="surface2", font=self.small_font, anchor="w", justify="left")
            values[key].grid(row=line, column=1, sticky="we")
        wrapped = [name, *values.values()]
        info.bind("<Configure>", lambda e, labels=wrapped: [
            label.configure(wraplength=max(e.width - (0 if label is labels[0] else 96), 80)) for label in labels])
        buttons = self.frame(info, bg="surface2")
        buttons.pack(side="bottom", anchor="w", pady=(10, 0))
        side = SimpleNamespace(panel=panel, stripe=stripe, picture=picture, chip=chip, name=name,
                               values=values, path=None, image=None)
        Button(buttons, self, "Open file", "open", lambda: self._open(side.path)).pack(side="left")
        Button(buttons, self, "Show in folder", "reveal", lambda: self._reveal(side.path)).pack(side="left", padx=(8, 0))
        return side

    def fill_side(self, side, status, name, facts, colours, path, preview=None):
        """Show one file in a panel. colours names the palette colour of the name and of each fact."""
        words, chip_bg, chip_fg, stripe = status
        side.chip.configure(text=tr(words))
        self.paint(side.chip, bg=chip_bg, fg=chip_fg)
        self.paint(side.stripe, bg=stripe)
        side.image, text = preview if preview is not None else (None, "")
        side.picture.configure(image=side.image or self.blank, text=text)
        side.name.configure(text=name)
        self.paint(side.name, fg=colours.get("name", "text"))
        for key, value in side.values.items():
            value.configure(text=facts.get(key, ""))
            self.paint(value, fg=colours.get(key, "text"))
        side.path = path

    def clear_side(self, side):
        self.fill_side(side, ("", "surface2", "muted", "border"), "", {}, {}, None)

    def add_window(self, window):
        self.windows.append(window)
        self.paint(window, bg="bg")
        set_title_bar(window, self.theme == "dark")

    def _toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.settings["theme"] = self.theme
        save_settings(self.settings)
        self._apply_theme()

    def _apply_theme(self):
        self.colors = c = THEMES[self.theme]
        dark = self.theme == "dark"
        self.themed = {widget: roles for widget, roles in self.themed.items() if widget.winfo_exists()}
        for widget, roles in self.themed.items():
            widget.configure(**{option: c[key] for option, key in roles.items()})
        self.buttons = [button for button in self.buttons if button.winfo_exists()]
        for button in self.buttons:
            button.restyle()
        self.theme_btn.set(text="Light mode" if dark else "Dark mode", icon="sun" if dark else "moon")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=c["surface"], foreground=c["text"], font=self.font,
                        bordercolor=c["border"], lightcolor=c["surface"], darkcolor=c["surface"],
                        troughcolor=c["surface2"])
        style.configure("Treeview", background=c["surface"], fieldbackground=c["surface"], foreground=c["text"],
                        rowheight=int(self.font.metrics("linespace") * 1.8), borderwidth=0)
        style.map("Treeview", background=[("selected", c["select"])], foreground=[("selected", c["select_text"])])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Treeview.Heading", background=c["surface2"], foreground=c["muted"], font=self.small_font,
                        relief="flat", borderwidth=0, padding=(8, 6))
        style.map("Treeview.Heading", background=[("active", c["button_hover"])])
        style.configure("TEntry", fieldbackground=c["surface2"], foreground=c["text"], insertcolor=c["text"],
                        bordercolor=c["border"], lightcolor=c["surface2"], darkcolor=c["surface2"], padding=(8, 5))
        style.map("TEntry", bordercolor=[("focus", c["accent"])],
                  lightcolor=[("focus", c["surface2"])], darkcolor=[("focus", c["surface2"])])
        style.configure("Horizontal.TProgressbar", troughcolor=c["button_press"], background=c["accent"],
                        bordercolor=c["button_press"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=6)
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Vertical.TScrollbar", background=c["scroll"], troughcolor=c["surface"],
                        bordercolor=c["surface"], lightcolor=c["scroll"], darkcolor=c["scroll"],
                        gripcount=0, width=10, arrowsize=10)
        style.map("Vertical.TScrollbar", background=[("active", c["muted"])])

        self.tree.tag_configure("group", background=c["group"], foreground=c["text"], font=self.bold_font)
        self.tree.tag_configure("group_marked", background=c["marked_bg"], foreground=c["text"], font=self.bold_font)
        self.tree.tag_configure("delete", foreground=c["delete_fg"], background=c["delete_bg"])
        self.tree.tag_configure("original", foreground=c["original_fg"])
        self.tree.tag_configure("used", foreground=c["used_fg"])
        self.windows = [window for window in self.windows if window.winfo_exists()]
        for window in self.windows:
            set_title_bar(window, dark)

    # ---------------------------------------------------------------- layout

    def _build(self):
        root = self.root
        self.paint(root, bg="bg")
        self.blank = tk.PhotoImage(width=1, height=1)

        header = self.frame(root, bg="bg")
        header.pack(fill="x", padx=16, pady=(12, 4))
        self.label(header, bg="bg", text="Dupe Finder", font=self.title_font).pack(side="left")
        self.label(header, bg="bg", fg="muted",
                   text="Find exact copies, compare them, delete them safely.").pack(side="left", padx=12, pady=(6, 0))
        self.theme_btn = Button(header, self, command=self._toggle_theme)
        self.theme_btn.pack(side="right")
        self.language_btn = Button(header, self, "Türkçe" if LANGUAGE == "en" else "English", "globe",
                                   self._toggle_language)
        self.language_btn.pack(side="right", padx=(0, 8))

        card, _ = self.card(root, 1, "Choose folders", "Everything inside them is checked, subfolders too.")
        card.pack(fill="x", padx=16, pady=6)
        row = self.frame(card)
        row.pack(fill="x", padx=16, pady=(0, 10))
        self.path_var = tk.StringVar()
        entry = ttk.Entry(row, textvariable=self.path_var, font=self.font)
        entry.pack(side="left", fill="both", expand=True)
        entry.bind("<Return>", lambda e: self._add_folder())
        Button(row, self, "Browse", "folder", self._browse).pack(side="left", padx=(8, 0))
        Button(row, self, "Add to list", "add", self._add_folder).pack(side="left", padx=(8, 0))

        # Greyed hint inside the empty path box.
        hint = self.label(entry, bg="surface2", fg="disabled", text="Paste a folder path here, or press Browse")
        typing = [False]

        def show_hint(focused=None):
            if focused is not None:
                typing[0] = focused
            if typing[0] or self.path_var.get():
                hint.place_forget()
            else:
                hint.place(x=9, rely=0.5, anchor="w")

        hint.bind("<Button-1>", lambda e: entry.focus_set())
        entry.bind("<FocusIn>", lambda e: show_hint(True), add="+")
        entry.bind("<FocusOut>", lambda e: show_hint(False), add="+")
        self.path_var.trace_add("write", lambda *_: show_hint())
        show_hint()

        row = self.frame(card)
        row.pack(fill="x", padx=16, pady=(0, 12))
        self.folder_list = self.paint(
            tk.Listbox(row, height=2, activestyle="none", relief="flat", borderwidth=0,
                       highlightthickness=1, font=self.font),
            bg="surface2", fg="text", selectbackground="select", selectforeground="select_text",
            highlightbackground="border", highlightcolor="border")
        self.folder_list.pack(side="left", fill="both", expand=True)
        self.folder_hint = self.label(self.folder_list, bg="surface2", fg="disabled",
                                      text="No folders yet. The folders you add are listed here.")
        self.remove_btn = Button(row, self, "Remove from list", "remove", self._remove_folder)
        self.remove_btn.pack(side="left", anchor="n", padx=(8, 0))
        self._update_folder_hint()

        row = self.frame(card)
        row.pack(fill="x", padx=16, pady=(0, 14))
        self.smart_btn = Button(row, self, "Smart search", "toggle" if self.smart else "box",
                                self._toggle_smart, kind="primary" if self.smart else "outline")
        self.smart_btn.pack(side="left")
        self.label(row, fg="muted", font=self.small_font, justify="left",
                   text="Also finds which copies your projects really use, and keeps those.\n"
                        "Takes longer, because it reads your project files.").pack(side="left", padx=(12, 0))
        self.scan_btn = Button(row, self, "Find duplicates", "search", self._start_scan, kind="primary", pad=(30, 8))
        self.scan_btn.pack(side="right")
        self.stop_btn = Button(row, self, "Stop", "stop", self.cancel.set, pad=(14, 8))
        self.stop_btn.pack(side="right", padx=(0, 8))

        footer = self.frame(root, bg="bg")
        footer.pack(side="bottom", fill="x", padx=16, pady=(6, 14))
        self.delete_btn = Button(footer, self, "Delete marked", "delete", self._start_delete, kind="danger")
        self.delete_btn.pack(side="right")
        self.bin_btn = Button(footer, self, "Deleted files", "bin", self._show_bin)
        self.bin_btn.pack(side="right", padx=(0, 8))
        self.skipped_btn = Button(footer, self, "", "warning", self._show_skipped)
        self.progress = ttk.Progressbar(footer, length=180, maximum=1.0)
        self.progress.pack(side="left")
        self.status_var = tk.StringVar()
        self.label(footer, bg="bg", fg="muted", textvariable=self.status_var).pack(side="left", padx=10)
        self.say(lambda: tr("Add a folder, then press Find duplicates."))

        card, head = self.card(root, 3, "Compare")
        card.pack(side="bottom", fill="x", padx=16, pady=6)
        self.verdict = self.label(head, fg="muted", anchor="w")
        self.verdict.pack(side="left", padx=(14, 0))
        body = self.frame(card)
        body.pack(fill="x", padx=16, pady=(0, 14))
        body.columnconfigure(0, weight=1, uniform="side")
        body.columnconfigure(1, weight=1, uniform="side")
        self.sides = []
        rows = (("folder", "Folder"), ("modified", "Last changed"), ("created", "Created here"), ("used", "Used by"))
        for column, role in ((0, "YOU SELECTED"), (1, "COMPARED WITH")):
            side = self.compare_side(body, role, rows)
            side.panel.grid(row=0, column=column, sticky="nsew", padx=(0, 8) if column == 0 else (8, 0))
            self.sides.append(side)
        self._show_compare(None, None)

        card, head = self.card(root, 2, "Review", "One row per set of identical files. Mark the copies you don't need. Click a column title to sort.")
        card.pack(fill="both", expand=True, padx=16, pady=6)
        self.summary_var = tk.StringVar()
        self.label(head, fg="muted", textvariable=self.summary_var).pack(side="right")
        bar = self.frame(card)
        bar.pack(fill="x", padx=16, pady=(0, 8))
        self.review_buttons = [
            Button(bar, self, "Mark all copies", "check", self._mark_all_copies),
            Button(bar, self, "Clear marks", "clear", self._clear_marks),
            Button(bar, self, "Keep only this one", "star", self._keep_only_this),
            Button(bar, self, "Mark / unmark  (Space)", "toggle", self._toggle_selected),
        ]
        for button in self.review_buttons:
            button.pack(side="left", padx=(0, 8))
        fold_buttons = [
            Button(bar, self, "Collapse all", "collapse", lambda: self._set_all_open(False)),
            Button(bar, self, "Expand all", "expand", lambda: self._set_all_open(True)),
        ]
        for button in fold_buttons:
            button.pack(side="right", padx=(8, 0))
        self.review_buttons += fold_buttons

        holder = self.frame(card)
        holder.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        columns = ("decision", "folder", "modified", "created")
        self.tree = ttk.Treeview(holder, columns=columns, selectmode="extended")
        self._label_headings()
        self.tree.column("#0", width=290, stretch=False)
        self.tree.column("decision", width=310, stretch=False)
        self.tree.column("folder", width=310)
        self.tree.column("modified", width=124, stretch=False)
        self.tree.column("created", width=124, stretch=False)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y", padx=(4, 0))
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<space>", self._on_space)
        self.tree.bind("<Double-1>", self._on_double_click)

    def say(self, compose):
        """Show a status line. compose is called again when the language changes."""
        self.status_text = compose
        self.status_var.set(compose())

    def _toggle_language(self):
        global LANGUAGE
        LANGUAGE = "tr" if LANGUAGE == "en" else "en"
        self.settings["language"] = LANGUAGE
        save_settings(self.settings)
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        self._relabel()
        self.root.configure(cursor="")

    def _relabel(self):
        """Write every visible text again in the current language."""
        self.worded = {widget: source for widget, source in self.worded.items() if widget.winfo_exists()}
        for widget, source in self.worded.items():
            widget.configure(text=tr(source))
        self.buttons = [button for button in self.buttons if button.winfo_exists()]
        for button in self.buttons:
            button.set(text=button.source)
        self.language_btn.set(text="Türkçe" if LANGUAGE == "en" else "English")
        self._label_headings()
        for iid, f in self.files.items():
            self.tree.set(iid, "modified", format_time(f.modified))
            self.tree.set(iid, "created", format_time(f.created))
        self.shown.clear()
        self._refresh_all()
        self._update_summary()
        self._update_bin_button()
        if self.skipped:
            self.skipped_btn.set(text=tr("{count} not checked", count=num(len(self.skipped))))
        self.status_var.set(self.status_text())
        self.windows = [window for window in self.windows if window.winfo_exists()]
        for window in self.windows:
            relabel = getattr(window, "relabel", None)
            if relabel:
                relabel()

    def _label_headings(self):
        names = (("#0", "File"), ("decision", "Decision"), ("folder", "Folder"),
                 ("modified", "Last changed"), ("created", "Created here"))
        for column, name in names:
            arrow = ""
            if self.sort and self.sort[0] == column:
                arrow = "   ▼" if self.sort[1] else "   ▲"
            self.tree.heading(column, text=tr(name) + arrow, anchor="w",
                              command=lambda column=column: self._sort_by(column))

    def _sort_by(self, column):
        """Order the sets by a column; a second click on the same title turns the order round."""
        if self.busy:
            return
        descending = self.sort == (column, False)
        self.sort = (column, descending)

        def key(group_id):
            children = self.tree.get_children(group_id)
            first = self.files[children[0]]
            if column == "#0":
                return os.path.basename(first.path).lower()
            if column == "folder":
                return os.path.dirname(first.path).lower()
            if column == "modified":
                return first.modified
            if column == "created":
                return first.created
            marked = sum(1 for iid in children if iid in self.marked)
            return (-marked, -first.size * (len(children) - 1))

        for index, group_id in enumerate(sorted(self.tree.get_children(), key=key, reverse=descending)):
            self.tree.move(group_id, "", index)
        self._label_headings()
        selection = self.tree.selection()
        if selection:
            self.tree.see(selection[0])

    def _set_busy(self, busy):
        self.busy = busy
        for button in (self.scan_btn, self.remove_btn, self.bin_btn, self.smart_btn, *self.review_buttons):
            button.set_enabled(not busy)
        self.stop_btn.set_enabled(busy)
        if not busy:
            self.progress.configure(value=0)
            self._update_bin_button()
        self._update_totals()

    def _update_bin_button(self):
        items = bin_items(self.folder_list.get(0, "end"))
        size = format_size(sum(item.size for item in items))
        self.bin_btn.set(text=tr("Deleted files  ({count} · {size})", count=num(len(items)), size=size)
                         if items else "Deleted files")

    def _show_bin(self):
        if not self.busy:
            BinWindow(self)

    # --------------------------------------------------------------- folders

    def _browse(self):
        folder = filedialog.askdirectory(title=tr("Choose a folder to check"))
        if folder:
            self.path_var.set(os.path.normpath(folder))
            self._add_folder()

    def _add_folder(self):
        text = self.path_var.get().strip().strip('"')
        if not text:
            return True
        folder = os.path.abspath(text)
        if not os.path.isdir(folder):
            messagebox.showwarning(tr("Folder not found"), tr("This is not a folder:\n{path}", path=text))
            return False
        if folder not in self.folder_list.get(0, "end"):
            self.folder_list.insert("end", folder)
        self.path_var.set("")
        self._update_folder_hint()
        return True

    def _remove_folder(self):
        for index in reversed(self.folder_list.curselection()):
            self.folder_list.delete(index)
        self._update_folder_hint()

    def _update_folder_hint(self):
        if self.folder_list.size():
            self.folder_hint.place_forget()
        else:
            self.folder_hint.place(x=8, y=5)

    # ------------------------------------------------------------------ scan

    def _toggle_smart(self):
        self.smart = not self.smart
        self.smart_btn.kind = "primary" if self.smart else "outline"
        self.smart_btn.set(icon="toggle" if self.smart else "box")
        self.smart_btn.restyle()
        self.settings["smart"] = self.smart
        save_settings(self.settings)

    def _start_scan(self):
        if self.busy or not self._add_folder():
            return
        roots = list(self.folder_list.get(0, "end"))
        if not roots:
            messagebox.showinfo(tr("No folder"), tr("Type or paste a folder path, or use Browse."))
            return
        self._clear_results()
        self.cancel.clear()
        self._set_busy(True)
        threading.Thread(target=self._scan_worker, args=(roots, self.smart), daemon=True).start()

    def _scan_worker(self, roots, smart):
        try:
            report = lambda text, fraction=None: self.messages.put(("progress", text, fraction))
            result = find_duplicates(roots, progress=report, cancelled=self.cancel.is_set)
            result.used, result.files_read = {}, None
            if smart and result.groups:
                started = time.monotonic()
                result.used, result.files_read = find_usage(
                    roots, result.groups, progress=report, cancelled=self.cancel.is_set)
                result.seconds += time.monotonic() - started
                # A copy that something uses is the one to keep, so it leads its set.
                for group in result.groups:
                    group.sort(key=lambda f: (f.path not in result.used, original_rank(f)))
            self.messages.put(("scanned", result))
        except Cancelled:
            self.messages.put(("stopped", lambda: tr("Scan stopped.")))
        except Exception as err:
            self.messages.put(("stopped", lambda err=err: tr("Scan failed: {error}", error=err)))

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
                    self.say(message[1])
                elif kind == "deleted":
                    self._after_delete(message[1], message[2])
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _clear_results(self):
        self.tree.delete(*self.tree.get_children())
        self.files.clear()
        self.marked.clear()
        self.shown.clear()
        self.used = {}
        self.sort = None
        self._label_headings()
        self.skipped = []
        self.result = None
        self.summary_var.set("")
        self.skipped_btn.pack_forget()
        self._show_compare(None, None)

    def _show_result(self, result):
        self.result = result
        self.skipped = result.skipped
        self.used = getattr(result, "used", None) or {}
        expand = len(result.groups) <= AUTO_EXPAND_SETS
        for group in result.groups:
            group_id = self.tree.insert("", "end", open=expand, tags=("group",))
            for f in group:
                iid = self.tree.insert(group_id, "end", text=os.path.basename(f.path), values=(
                    "", os.path.dirname(f.path), format_time(f.modified), format_time(f.created)))
                self.files[iid] = f
            self._refresh_group(group_id)
        self._update_summary()
        if self.skipped:
            self.skipped_btn.set(text=tr("{count} not checked", count=num(len(self.skipped))))
            self.skipped_btn.pack(side="right", padx=(0, 8))
        self._set_busy(False)
        self.say(self._scan_status)
        groups = self.tree.get_children()
        if groups:
            first = self.tree.get_children(groups[0])[0] if expand else groups[0]
            self.tree.selection_set(first)
            self.tree.focus(first)
            self.tree.focus_set()

    def _scan_status(self):
        result = self.result
        if result is None:
            return ""
        note = ""
        if result.empty_files:
            note += tr(", empty files ignored: {count}", count=num(result.empty_files))
        if getattr(result, "protected_folders", 0):
            note += tr(", internal folders such as .git left alone: {count}", count=num(result.protected_folders))
        if getattr(result, "files_read", None) is not None:
            note += tr(". Smart search read {files} files; copies in use: {copies}",
                       files=num(result.files_read), copies=num(len(self.used)))
        if result.groups:
            return tr("Checked {files} files in {seconds} s{note}.", files=num(result.total_files),
                      seconds=num(result.seconds, 1), note=note)
        return tr("No duplicates among {files} files{note}.", files=num(result.total_files), note=note)

    # ----------------------------------------------------------------- marks

    def _refresh_group(self, group_id):
        children = self.tree.get_children(group_id)
        if not children:
            return
        files = [self.files[iid] for iid in children]
        original = files[0]
        marked = sum(1 for iid in children if iid in self.marked)

        # The set's own row describes the file, so a collapsed set still says what it is.
        name = os.path.basename(original.path)
        names = {os.path.basename(f.path).lower() for f in files}
        if len(names) > 1:
            name += "   " + (tr("(+{count} other names)", count=len(names) - 1) if len(names) > 2
                             else tr("(+1 other name)"))
        folders = list(dict.fromkeys(os.path.dirname(f.path) for f in files))
        folder = folders[0]
        if len(folders) > 1:
            folder += "   " + (tr("(+{count} more folders)", count=len(folders) - 1) if len(folders) > 2
                               else tr("(+1 more folder)"))
        count = tr("{count} files  ·  {size} each", count=len(children), size=format_size(original.size))
        in_use = sum(1 for f in files if f.path in self.used)
        if in_use:
            count += tr("  ·  {count} in use", count=in_use)
        if marked:
            count += tr("  ·  {count} marked", count=marked)
        self.tree.item(group_id, text=name, values=(count, folder, format_time(original.modified), ""),
                       tags=("group_marked",) if marked else ("group",))

        for index, iid in enumerate(children):
            state = (iid in self.marked, index == 0)
            if self.shown.get(iid) == state:
                continue
            self.shown[iid] = state
            if self.files[iid].path in self.used:
                decision, tags = ("Delete  ·  in use!", ("delete",)) if state[0] else ("Keep  ·  in use", ("used",))
            elif state[0]:
                decision, tags = "Delete", ("delete",)
            elif state[1]:
                decision, tags = "Keep  ·  likely original", ("original",)
            else:
                decision, tags = "Keep", ()
            self.tree.item(iid, tags=tags)
            self.tree.set(iid, "decision", tr(decision))

    def _refresh_all(self, group_ids=None):
        for group_id in (self.tree.get_children() if group_ids is None else group_ids):
            self._refresh_group(group_id)
        self._update_totals()
        self._on_select()

    def _update_summary(self):
        groups = self.tree.get_children()
        copies = space = 0
        for group_id in groups:
            children = self.tree.get_children(group_id)
            copies += len(children) - 1
            space += self.files[children[0]].size * (len(children) - 1)
        self.summary_var.set(
            tr("Sets: {sets}  ·  Extra copies: {copies}  ·  {size}", sets=num(len(groups)), copies=num(copies),
               size=format_size(space)) if groups else "")

    def _update_totals(self):
        marked_size = sum(self.files[iid].size for iid in self.marked)
        self.delete_btn.set(
            text=tr("Delete {count} marked  ({size})", count=num(len(self.marked)), size=format_size(marked_size))
            if self.marked else "Delete marked")
        self.delete_btn.set_enabled(bool(self.marked) and not self.busy)

    def _selected_files(self):
        return [iid for iid in self.tree.selection() if iid in self.files]

    def _toggle_selected(self):
        """Mark or unmark the selected rows; on a set's row, all of its copies."""
        if self.busy:
            return
        selection = set(self.tree.selection())
        touched = set()
        refused = False
        for group_id in selection:
            if group_id in self.files:
                continue
            children = self.tree.get_children(group_id)
            if any(iid in self.marked for iid in children):
                self.marked.difference_update(children)
            else:
                self.marked.update(self._spare_copies(children))
            touched.add(group_id)
        for iid in selection:
            if iid not in self.files:
                continue
            group_id = self.tree.parent(iid)
            if group_id in selection:
                continue
            touched.add(group_id)
            if iid in self.marked:
                self.marked.discard(iid)
            elif any(s != iid and s not in self.marked for s in self.tree.get_children(group_id)):
                self.marked.add(iid)
            else:
                refused = True
        self._refresh_all(touched)
        if refused:
            self.say(lambda: tr("One file of every set has to stay, so the last one was not marked."))

    def _spare_copies(self, children):
        """The rows of a set that marking the whole set takes: not the first, and nothing in use."""
        return [iid for iid in children[1:] if self.files[iid].path not in self.used]

    def _on_space(self, event):
        self._toggle_selected()
        return "break"

    def _on_double_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid in self.files:
            self.tree.selection_set(iid)
            self._toggle_selected()
            return "break"

    def _set_all_open(self, is_open):
        groups = self.tree.get_children()
        for group_id in groups:
            self.tree.item(group_id, open=is_open)
        if not is_open:
            # Rows that are now hidden hand their selection to their set.
            selection = list(dict.fromkeys(self.tree.parent(iid) or iid for iid in self.tree.selection()))
            self.tree.selection_set(selection)
            if selection:
                self.tree.focus(selection[0])
                self.tree.see(selection[0])

    def _mark_all_copies(self):
        self.marked.clear()
        for group_id in self.tree.get_children():
            self.marked.update(self._spare_copies(self.tree.get_children(group_id)))
        self._refresh_all()

    def _clear_marks(self):
        self.marked.clear()
        self._refresh_all()

    def _keep_only_this(self):
        touched = set()
        for iid in self._selected_files():
            touched.add(self.tree.parent(iid))
            for sibling in self.tree.get_children(self.tree.parent(iid)):
                self.marked.add(sibling)
        for iid in self._selected_files():
            self.marked.discard(iid)
        self._refresh_all(touched)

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
        # A copy is shown next to the file its set keeps; that file next to its first copy.
        siblings = self.tree.get_children(self.tree.parent(iid))
        other = siblings[0] if siblings[0] != iid else siblings[1]
        self._show_compare(iid, other)

    def _status(self, iid):
        """Return a file's standing as (words, chip background, chip text, stripe) colour names."""
        in_use = self.files[iid].path in self.used
        if iid in self.marked:
            return ("In use, yet marked for deletion" if in_use else "Marked for deletion",
                    "delete_bg", "delete_fg", "danger")
        if in_use:
            return "In use  ·  stays", "used_bg", "used_fg", "accent"
        if self.tree.index(iid) == 0:
            return "Likely original  ·  stays", "keep_bg", "original_fg", "original_fg"
        return "Copy  ·  stays", "button_press", "text", "scroll"

    def _used_by(self, f):
        users = self.used.get(f.path)
        if users:
            more = "  " + tr("(+{count} more)", count=len(users) - 1) if len(users) > 1 else ""
            return os.sep.join(users[0].split(os.sep)[-2:]) + more
        if self.result is not None and getattr(self.result, "files_read", None) is not None:
            return tr("nothing found")
        return tr("not checked (Smart search is off)")

    def _show_compare(self, left, right):
        if left is None:
            self.verdict.configure(text=tr("Click a file in Review to see it next to its identical twin."))
            self.paint(self.verdict, fg="muted")
            for side in self.sides:
                self.clear_side(side)
            return
        pair = [self.files[left], self.files[right]]
        preview = self._preview(pair[0].path)
        facts = [{
            "name": os.path.basename(f.path),
            "folder": os.path.dirname(f.path),
            "modified": format_time(f.modified),
            "created": format_time(f.created),
        } for f in pair]
        words = {"name": "name", "folder": "folder", "modified": "last change", "created": "created date"}
        differs = [key for key in words if facts[0][key] != facts[1][key]]
        self.verdict.configure(text=tr(
            "Identical: every byte matches ({size} each).   They differ only in {what}, shown in orange.",
            size=format_size(pair[0].size), what=", ".join(tr(words[key]) for key in differs)))
        self.paint(self.verdict, fg="original_fg")
        first_created = min(f.created for f in pair)
        for side, iid, f, fact in zip(self.sides, (left, right), pair, facts):
            colours = {key: "diff_fg" for key in differs}
            colours["used"] = "used_fg" if f.path in self.used else "muted"
            if f.created - first_created > 60:
                fact["created"] += "   " + tr("(the later one, as copies are)")
            fact["used"] = self._used_by(f)
            self.fill_side(side, self._status(iid), fact["name"], fact, colours, f.path, preview)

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
            return None, tr("No preview: {error}", error=err)
        if b"\0" not in data:
            lines = data.decode("utf-8", errors="replace").splitlines()[:11]
            return None, "\n".join(line[:38] for line in lines)
        if Image is None and extension in PIL_IMAGES:
            return None, tr("No built-in preview for this picture type.\nUse Open file to look at it.")
        return None, tr("No preview for this file type.\nUse Open file to look at it.")

    def _open(self, path):
        if path:
            try:
                os.startfile(path)
            except OSError as err:
                messagebox.showwarning(tr("Cannot open"), str(err))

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
        in_use = sum(1 for _, path, _ in jobs if path in self.used)
        warning = tr("WARNING: other files use {count} of them. Whatever uses them will no longer find them.\n\n",
                     count=num(in_use)) if in_use else ""
        if not messagebox.askyesno(
            tr("Delete marked files"),
            tr("Delete the marked files ({count}, {size})?\n\n{warning}"
               "Each one is compared byte by byte with a file that stays, right before it is moved. "
               "A file that no longer matches is left alone.\n\n"
               "They go to the \"{bin}\" folder on their own drive. "
               "You can put them back any time with the Deleted files button.",
               count=num(len(jobs)), size=format_size(size), warning=warning, bin=BIN_NAME),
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
            self.messages.put(("progress", tr("Checking and moving {done} of {total}…", done=num(index + 1),
                                              total=num(len(jobs))), index / len(jobs)))
            try:
                keeper = verified_keeper(path, keepers)
                move_to_bin(path, batch, keeper)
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
            self.shown.pop(iid, None)
            del self.files[iid]
        for group_id in self.tree.get_children():
            children = self.tree.get_children(group_id)
            if len(children) < 2:
                for iid in children:
                    self.marked.discard(iid)
                    self.shown.pop(iid, None)
                    del self.files[iid]
                self.tree.delete(group_id)
        self._set_busy(False)
        self._update_summary()
        self._refresh_all()
        count = len(moved)
        self.say(lambda: tr("Files deleted: {count}. They are in Deleted files if you want them back.",
                            count=num(count)))
        if failed:
            shown = "\n".join(f"{path}\n    {why}" for path, why in failed[:8])
            more = "\n" + tr("… and {count} more", count=len(failed) - 8) if len(failed) > 8 else ""
            messagebox.showwarning(
                tr("Some files were left alone"),
                tr("Moved {moved}. Left {left} where they are:\n\n{list}", moved=num(len(moved)),
                   left=num(len(failed)), list=shown + more))

    def _show_skipped(self):
        window = tk.Toplevel(self.root)
        window.title(tr("Not checked"))
        window.geometry("900x420")
        self.add_window(window)
        text = self.paint(
            tk.Text(window, wrap="none", font=("Consolas", 9), relief="flat", borderwidth=0, padx=12, pady=10),
            bg="surface", fg="text", insertbackground="text", selectbackground="select",
            selectforeground="select_text")
        scroll = ttk.Scrollbar(window, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.insert("end", tr("These were not compared, so they never appear as duplicates.\n\n"))
        for path, why in self.skipped:
            text.insert("end", f"{path}\n    {why}\n")
        text.configure(state="disabled")


class BinWindow:
    """Lists the files in the bin, compares each with the file that was kept, and puts them back or sends them on."""

    def __init__(self, app):
        self.app = app
        self.items = {}
        self.checks = queue.Queue()
        self.shown = 0
        window = self.window = tk.Toplevel(app.root)
        window.title(tr("Deleted files"))
        window.relabel = self._relabel
        window.geometry(f"1200x{min(800, window.winfo_screenheight() - 140)}")
        window.minsize(960, 620)
        window.transient(app.root)
        app.add_window(window)

        bar = app.frame(window, bg="bg")
        bar.pack(fill="x", padx=16, pady=(14, 8))
        Button(bar, app, "Restore selected", "restore",
               lambda: self._restore(self.tree.selection())).pack(side="left")
        Button(bar, app, "Restore all", "restore",
               lambda: self._restore(self.tree.get_children())).pack(side="left", padx=(8, 0))
        Button(bar, app, "Show in bin folder", "reveal", self._reveal).pack(side="left", padx=(8, 0))
        Button(bar, app, "Send selected to Windows Recycle Bin", "delete", self._discard,
               kind="danger").pack(side="right")

        self.info_var = tk.StringVar()
        app.label(window, bg="bg", fg="muted", textvariable=self.info_var).pack(
            side="bottom", anchor="w", padx=16, pady=(8, 14))

        compare = app.paint(tk.Frame(window, highlightthickness=1), bg="surface",
                            highlightbackground="border", highlightcolor="border")
        compare.pack(side="bottom", fill="x", padx=16, pady=(10, 0))
        self.verdict = app.label(compare, fg="muted", anchor="w", justify="left")
        self.verdict.pack(fill="x", padx=14, pady=(10, 8))
        body = app.frame(compare)
        body.pack(fill="x", padx=14, pady=(0, 12))
        body.columnconfigure(0, weight=1, uniform="side")
        body.columnconfigure(1, weight=1, uniform="side")
        self.sides = [
            app.compare_side(body, "DELETED FILE", (("folder", "Was in"), ("modified", "Last changed"),
                                                    ("created", "Created here"), ("deleted", "Deleted"))),
            app.compare_side(body, "THE FILE THAT WAS KEPT", (("folder", "Folder"), ("modified", "Last changed"),
                                                              ("created", "Created here"))),
        ]
        self.sides[0].panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.sides[1].panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        holder = app.paint(tk.Frame(window, highlightthickness=1), bg="surface",
                           highlightbackground="border", highlightcolor="border")
        holder.pack(fill="both", expand=True, padx=16)
        self.tree = ttk.Treeview(holder, columns=("folder", "size", "deleted"), selectmode="extended")
        self._label_headings()
        self.tree.column("#0", width=300, stretch=False)
        self.tree.column("folder", width=460)
        self.tree.column("size", width=90, stretch=False)
        self.tree.column("deleted", width=160, stretch=False)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.app._open(self._selected_path()))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_selected())
        self._reload()
        self._poll()

    def _label_headings(self):
        for column, name in (("#0", "File"), ("folder", "Was in"), ("size", "Size"), ("deleted", "Deleted")):
            self.tree.heading(column, text=tr(name), anchor="w")

    def _relabel(self):
        self.window.title(tr("Deleted files"))
        self._label_headings()
        self._reload()

    def _reload(self, note=""):
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        for item in reversed(bin_items(self.app.folder_list.get(0, "end"))):
            iid = self.tree.insert("", "end", text=os.path.basename(item.original), values=(
                os.path.dirname(item.original), format_size(item.size), item.batch.replace(".", ":")))
            self.items[iid] = item
        size = format_size(sum(item.size for item in self.items.values()))
        summary = tr("Deleted files here: {count}, {size}. They stay until you restore them "
                     "or send them to the Windows Recycle Bin.", count=num(len(self.items)), size=size
                     ) if self.items else tr("Nothing here.")
        self.info_var.set(f"{note}  {summary}".strip())
        self.app._update_bin_button()
        self._show_selected()

    # --------------------------------------------------------------- compare

    def _say(self, text, colour):
        self.verdict.configure(text=tr(text))
        self.app.paint(self.verdict, fg=colour)

    def _show_selected(self):
        """Show the selected deleted file next to the file that was kept in its place."""
        app = self.app
        self.shown += 1
        selection = self.tree.selection()
        item = self.items.get(selection[0]) if selection else None
        if item is None:
            self._say("Click a deleted file to see it next to the file that was kept, before you remove it for good.",
                      "muted")
            for side in self.sides:
                app.clear_side(side)
            return

        def facts_of(path, folder):
            try:
                st = os.stat(path)
            except OSError:
                return {"folder": folder}
            return {"folder": folder, "modified": format_time(st.st_mtime),
                    "created": format_time(getattr(st, "st_birthtime", st.st_ctime))}

        deleted = facts_of(item.stored, os.path.dirname(item.original))
        deleted["deleted"] = item.batch.replace(".", ":")
        deleted_name = os.path.basename(item.original)
        status = ("Deleted  ·  in the bin", "delete_bg", "delete_fg", "danger")
        if not item.kept:
            app.fill_side(self.sides[0], status, deleted_name, deleted, {}, item.stored, app._preview(item.stored))
            app.clear_side(self.sides[1])
            self._say("Which file was kept is not written down for this one: it was deleted with an older version "
                      "of Dupe Finder. Open it to check before you remove it.", "diff_fg")
            return
        kept_name, kept_folder = os.path.basename(item.kept), os.path.dirname(item.kept)
        if not os.path.isfile(item.kept):
            app.fill_side(self.sides[0], status, deleted_name, deleted, {}, item.stored, app._preview(item.stored))
            app.fill_side(self.sides[1], ("Missing", "delete_bg", "delete_fg", "danger"), kept_name,
                          {"folder": kept_folder}, {"name": "delete_fg", "folder": "delete_fg"}, None,
                          (None, tr("This file is no longer there.")))
            self._say("WARNING: the file that was kept is gone. The deleted file may be the only copy left. "
                      "Restore it instead of removing it.", "delete_fg")
            return
        kept = facts_of(item.kept, kept_folder)
        differs = [key for key in ("folder", "modified", "created") if deleted.get(key) != kept.get(key)]
        colours = {key: "diff_fg" for key in differs}
        if deleted_name != kept_name:
            colours["name"] = "diff_fg"
        app.fill_side(self.sides[0], status, deleted_name, deleted, colours, item.stored, app._preview(item.stored))
        app.fill_side(self.sides[1], ("Kept  ·  still there", "keep_bg", "original_fg", "original_fg"), kept_name,
                      kept, colours, item.kept, app._preview(item.kept))
        self._say("Checking that the two still match byte for byte…", "muted")
        threading.Thread(target=self._check, args=(self.shown, item.stored, item.kept), daemon=True).start()

    def _check(self, number, stored, kept):
        try:
            same = os.path.getsize(stored) == os.path.getsize(kept) and same_content(stored, kept)
        except OSError as err:
            same = _reason(err)
        self.checks.put((number, same))

    def _poll(self):
        if not self.window.winfo_exists():
            return
        try:
            while True:
                number, same = self.checks.get_nowait()
                if number != self.shown:
                    continue
                if same is True:
                    self._say("Identical: every byte still matches. The deleted file is a true copy of the kept one, "
                              "so removing it loses nothing.   Differences are shown in orange.", "original_fg")
                elif same is False:
                    self._say("WARNING: they no longer match. The kept file has changed since the deletion. "
                              "Restore the deleted file if you still need what was in it.", "delete_fg")
                else:
                    self._say(tr("Could not compare them: {error}", error=same), "diff_fg")
        except queue.Empty:
            pass
        self.window.after(120, self._poll)

    # --------------------------------------------------------------- actions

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
        self._reload(tr(done[0]) if count == 1 else tr(done[1], count=num(count)))
        if failed:
            shown = "\n".join(f"{path}\n    {why}" for path, why in failed[:8])
            more = "\n" + tr("… and {count} more", count=len(failed) - 8) if len(failed) > 8 else ""
            messagebox.showwarning(tr("Some files stayed in the bin"), f"{shown}{more}", parent=self.window)

    def _restore(self, iids):
        if iids:
            self._apply(iids, restore_from_bin, ("Restored 1 file.", "Restored {count} files."))

    def _discard(self):
        iids = self.tree.selection()
        if iids and messagebox.askyesno(
            tr("Send to Windows Recycle Bin"),
            tr("Send the selected files ({count}) to the Windows Recycle Bin?\n\n"
               "They leave this list. Until you empty the Windows Recycle Bin you can still get them back from there.",
               count=num(len(iids))),
            parent=self.window,
        ):
            self._apply(iids, discard_from_bin, ("Sent on 1 file.", "Sent on {count} files."))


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
