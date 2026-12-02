@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw HizliIndir.pyw %*) || (start "" pythonw HizliIndir.pyw %*)
