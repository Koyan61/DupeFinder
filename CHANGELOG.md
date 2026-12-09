# Changelog

The version number lives in the `VERSION` file. The program's title bar and the release name read it from there.

## 1.6.1

- Deleted files and Not checked no longer open a second window when one is already open. Pressing the button again brings the open window to the front and refreshes it.

## 1.6.0

- The Deleted files window is a normal window now: it can be minimised and maximised.
- **Select all** button and Ctrl+A in Deleted files. A line under the buttons explains Shift and Ctrl + click.
- Restoring or sending on thousands of files no longer freezes the window, shows its progress, and is much faster.
- Interface texts moved into `lang/en.json` and `lang/tr.json`.
- The title bar shows the version.

## 1.5.0

- Türkçe and English, switched with one button and remembered.
- Click a column title to sort the sets.
- Sets with marked files get a yellow row.

## 1.4.0

- Deleted files: click a deleted file to compare it with the file that was kept, with a fresh byte-by-byte check.

## 1.3.0

- Folders such as `.git`, `node_modules` and `.godot` are never scanned.
- Clearer Choose folders section and a colour-coded Compare.
- Dates renamed to Last changed and Created here.

## 1.2.0

- Smart search: finds which copies other files use and keeps them.
- Set rows describe the file; Space marks whole sets; Collapse all and Expand all.

## 1.1.0

- New look with light and dark themes.

## 1.0.1

- App icon.

## 1.0.0

- First release: byte-exact duplicate finder with side-by-side compare and a restorable bin.
