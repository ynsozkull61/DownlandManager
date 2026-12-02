@echo off
cd /d "%~dp0"
echo HizliIndir icin gerekli paketler kuruluyor / guncelleniyor...
py -m pip install -U -r requirements.txt || python -m pip install -U -r requirements.txt
if not exist icon.ico (py tools\make_icons.py || python tools\make_icons.py)
echo.
echo Kurulum tamamlandi. Baslatmak icin "Baslat.bat" dosyasina cift tiklayin.
pause
