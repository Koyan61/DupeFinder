@echo off
rem Builds dist/DupeFinder.exe. Needs: pip install pyinstaller Pillow
python -m PyInstaller --onefile --windowed --clean --noconfirm --name DupeFinder ^
  --icon assets/icon.ico --add-data assets/icon.ico;assets --add-data lang;lang --add-data VERSION;. ^
  --exclude-module numpy --exclude-module PIL._avif dupe_finder.py
