@echo off
cd /d "%~dp0"
py -m pip install -U pyinstaller -r requirements.txt || python -m pip install -U pyinstaller -r requirements.txt
py -m PyInstaller --noconfirm --windowed --name HizliIndir --icon icon.ico --collect-all yt_dlp --collect-all yt_dlp_ejs --collect-all imageio_ffmpeg HizliIndir.pyw
for /f "delims=" %%d in ('py -c "import deno; print(deno.find_deno_bin())"') do copy /y "%%d" dist\HizliIndir\ >nul
echo.
echo EXE hazir: dist\HizliIndir\HizliIndir.exe
pause
