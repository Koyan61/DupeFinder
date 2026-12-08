@echo off
rem Builds dist\DupeFinder.exe. Needs: pip install pyinstaller Pillow
python -m PyInstaller --onefile --windowed --clean --noconfirm --name DupeFinder ^
  --exclude-module numpy --exclude-module PIL._avif dupe_finder.py
