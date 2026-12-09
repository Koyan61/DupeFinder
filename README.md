<p align="center">
  <img src="assets/icon.png" width="96" alt="Dupe Finder icon">
</p>

<h1 align="center">Dupe Finder</h1>

<p align="center">
  <b>Find the copies you forgot about. Compare them side by side. Delete them without fear.</b>
</p>

<p align="center">
  <a href="https://github.com/Koyan61/DupeFinder/releases/latest/download/DupeFinder.exe"><b>⬇ Download Dupe Finder for Windows</b></a>
  &nbsp;·&nbsp; <a href="https://github.com/Koyan61/DupeFinder/releases">All versions</a>
</p>

<p align="center">
  <a href="https://github.com/Koyan61/DupeFinder/releases/latest"><img alt="Latest version" src="https://img.shields.io/github/v/release/Koyan61/DupeFinder?label=version"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4">
  <img alt="Size 13 MB" src="https://img.shields.io/badge/size-13%20MB-success">
  <a href="LICENSE"><img alt="License: PolyForm Shield 1.0.0" src="https://img.shields.io/badge/license-PolyForm%20Shield-blue"></a>
</p>

![Dupe Finder showing five sets of identical files, with the copies marked for deletion and a photo compared side by side with its copy](docs/screenshot.png)

## What it does

You copy a photo to the desktop, a document to a USB folder, a download lands twice. Months later you no longer
know which files are spare. Dupe Finder checks every file in the folders you give it, of any type, and shows
you the ones that exist more than once.

| | |
|---|---|
| 🔍 **Finds exact copies** | Two files are duplicates only when every single byte is the same. The name, date and file type do not matter. |
| 🖼️ **Lets you compare** | Click a file to see it next to its twin: picture preview, full path, size and dates. Open either one, or show it in its folder. |
| ⭐ **Suggests the original** | In every set, the file that looks like the original (oldest, no "Copy" or "(1)" in the name) is listed first and kept by default. |
| ♻ **Deletes safely** | Copies you mark go to the program's own bin first. Put them back with one click, any time. |
| 🧠 **Smart search** | Tick it and Dupe Finder also reads your project files to see which copies are really used: a sound in a game scene, a picture on a web page. Those are kept, and only the spare copies are suggested. |
| 🌙 **Light and dark mode** | Follows your Windows setting when it starts. Switch with one click; your choice is remembered. |
| 🌐 **English and Türkçe** | Starts in your Windows language. The button in the top bar switches the whole program on the spot, numbers and dates included. |
| 🗂️ **Any size, any folder** | Scan one folder or several drives at once. Only files that could be copies are read in full, so big scans stay quick. |

![Dupe Finder in dark mode with the same five sets of identical files](docs/screenshot-dark.png)

![Dupe Finder in Turkish: a marked set highlighted in yellow, sorted by the Decision column](docs/screenshot-tr.png)

## Why you can trust it with your files

- **It never guesses.** Same size, then same first 64 KB, then the same SHA-256 of the whole file. Only files that pass all three are shown.
- **It checks again before deleting.** Right before a copy is moved, it is compared byte by byte with a file that stays. If anything changed since the scan, the file is left alone.
- **One file of every set always stays.** The program refuses to mark the last one.
- **Nothing is erased.** Deleting moves the file into a bin folder. From there you restore it, or send it on to the Windows Recycle Bin.
- **Restoring never overwrites.** If another file now sits at the original place, the restore is refused.
- **It leaves program internals alone.** Folders such as `.git`, `node_modules`, `.godot` and `__pycache__` are never scanned. Their files often match byte for byte between projects, and removing one breaks the project.
- **It is not fooled by links.** Shortcuts, junctions and hard links are not reported as copies of themselves.
- **It does not touch the cloud.** Online-only OneDrive files are skipped, not downloaded. Skipped and unreadable files are listed.
- **Private.** Everything runs on your computer. No account, no upload, no tracking.

## Get started

1. **[Download DupeFinder.exe](https://github.com/Koyan61/DupeFinder/releases/latest/download/DupeFinder.exe).**
2. Double-click it. The first start takes a few seconds while it unpacks itself.
   Windows may say "Windows protected your PC" because the program isn't code-signed: click **More info**, then **Run anyway**.

That's all: one 13 MB file, no installation, no admin rights. Keep it on your desktop or a USB stick.

## How to use it

1. **Choose folders:** paste a folder path or press **Browse**. Add as many as you like, then press **Find duplicates**.
2. **Review:** every set of identical files is one row, biggest waste first, showing the file's name, how many copies
   there are, their size and where they are. Open a set to see each file, and click a file to compare it with its twin.
   - **Space** on a file marks or unmarks it. **Space** on a set's row marks all of its copies, or unmarks them all.
     Select several rows with Shift or Ctrl first to do many at once. A double-click on a file works too.
   - **Mark all copies** keeps only the suggested original of every set. **Clear marks** undoes all marks.
   - **Collapse all** and **Expand all** fold and unfold every set. Big results start folded.
   - A set that has marked files gets a yellow row, so you can spot it while the list is folded.
   - Click a column title to sort the sets by name, folder or date; click it again to turn the order round.
     **Decision** puts the sets with the most marks first.
3. **Compare:** the file you clicked is shown on the left and the file it is compared with on the right, each with a
   coloured label: green for the likely original, blue for a copy that is in use, red for one marked for deletion, grey
   for a copy that stays. Everything that differs between the two (folder, name, dates) is written in orange.
4. **Delete marked:** the marked copies move to the bin.

**About the two dates:** *Last changed* is when the file's content was last edited. *Created here* is when this file
appeared in this folder. A copy keeps the first and gets a new second, so a copy's *Created here* is usually later than
its *Last changed*. That is one of the ways the likely original is picked.

## Smart search

Two identical files are not always spare. The sound effect in your asset folder and the one inside your game are the
same bytes, but the game needs its copy. With **Smart search** ticked, the scan takes longer and also finds out which
copies are in use:

- It reads every file in the scanned folders that can name other files (scenes, scripts, project and settings files,
  web pages, documents, engine assets) and looks for the copies' file names.
- It knows Unity's asset ids (from `.meta` files) and Unreal's `/Game/...` asset names.
- When several files share a name, the mention goes to the one whose folders match what is written, then to the
  nearest one. So two projects that each use their own `sounds/hit.wav` both keep theirs.
- A file's own companion (`hit.wav.import`, `tex.png.meta`) and caches or history (`.git`, `.godot`, Unity's `Library`,
  Unreal's `Intermediate` and `Saved`, `node_modules`) do not count as a use.

A copy in use is shown in blue as **Keep · in use**, leads its set, and the Compare panel says what uses it.
**Mark all copies** and **Space** on a set never mark it. You can still mark it by hand; the delete question then warns you.

What it cannot know:

- It finds names, not behaviour. A file that a program opens by a name it builds while running is not seen.
- Only the folders you scan are read. Something outside them may still use a file.
- A file that nothing names is not protected even if it matters, such as a project's own settings file.
- A backup copy of a whole project uses its own files, so those show as in use too.
- Only the first 16 MB of each file is read.

## The bin

![The Deleted files window: a deleted photo selected, shown next to the file that was kept, with the note that every byte still matches](docs/screenshot-bin.png)

Deleted files go to a folder called `Dupe Finder Bin` at the top of the drive they were on, so deleting is
instant even for large files. Press **Deleted files** to see them.

- **Click a deleted file** to see it next to the file that was kept in its place. Dupe Finder compares the two again,
  byte by byte, and tells you whether they still match. If the kept file has changed or is gone, it warns you, so you
  never remove the last good copy by mistake.
- **Select several at once:** Shift + click takes a range, Ctrl + click adds one, and **Select all** (Ctrl+A) takes
  everything. Thousands of files are restored or sent on in a few seconds.
- **Restore selected / Restore all** puts files back exactly where they were.
- **Send selected to Windows Recycle Bin** removes them from the bin. They free disk space once you empty the Windows Recycle Bin.

Inside the bin, each file keeps its full folder path under a folder named after the time it was deleted
(`D:\Dupe Finder Bin\2026-12-09 02.30.57\Downloads\Thesis final (1).pdf`), so you can also put files back by hand in Explorer.
A small list in each of those folders, `Kept originals.tsv`, records which file stayed for each deleted one.
Every deletion is also written to `deleted_files_log.txt` next to the program, with the file that was kept.
The theme and language you picked and the Smart search tick are kept in `dupe_finder_settings.json` in the same place.

## Good to know

- Only exact copies are found. A photo that was resized, cropped, re-saved or sent through a chat app is a different file and is not matched.
- Empty files are ignored.
- Files in the bin still take disk space until you send them on and empty the Windows Recycle Bin.

## System requirements

| | |
|---|---|
| System | Windows 10 or 11, 64-bit |
| Needs | Nothing else. Python and the picture library are inside the program. |

## Run or build from source

The program is [`dupe_finder.py`](dupe_finder.py). Its texts are in [`lang/en.json`](lang/en.json) and
[`lang/tr.json`](lang/tr.json), and its version number in [`VERSION`](VERSION); see the [changelog](CHANGELOG.md).

- **Run:** install [Python](https://www.python.org/downloads/) 3.8 or newer, then double-click `Start Dupe Finder.bat`.
  Optional: `pip install Pillow` for JPEG, WebP, BMP and TIFF previews (PNG and GIF work without it).
- **Build the exe:** `pip install pyinstaller Pillow`, then run `build.bat`. The result is `dist/DupeFinder.exe`.
- **Icon:** `assets/make_icon.py` draws `icon-master.png` and the smaller sizes from it.

## License

Dupe Finder is free to use, at home, at school and at work. The source code is available under the
[PolyForm Shield License 1.0.0](LICENSE): read it, change it and share it for any purpose except offering a competing product.

Made by **BAKKAL**.

The button icons are glyphs of the Segoe Fluent Icons / Segoe MDL2 Assets font that is part of Windows.
The font is used from your system and is not included in this project. The app icon is original work.
