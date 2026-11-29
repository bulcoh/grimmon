@echo off
REM 윈도우용 딸깍 빌드 (윈도우 PC에서 실행). Python 3.12 설치 필요: python.org
cd /d %~dp0
py -3.12 -m venv .venv || (echo Python 3.12 를 설치하세요 & pause & exit /b 1)
call .venv\Scripts\activate
pip install -q -r requirements.txt pyinstaller
rmdir /s /q build dist 2>nul
pyinstaller --noconfirm --clean --windowed --name Grimmon --add-data "assets;assets" --hidden-import pynput.mouse._win32 --hidden-import pynput.keyboard._win32 --hidden-import pynput._util.win32 --icon assets\icon.ico --hidden-import pynput._util.win32_vks --exclude-module tkinter --exclude-module unittest --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQml --exclude-module PySide6.QtPdf --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtSvg main.py
del /q dist\Grimmon\_internal\PySide6\opengl32sw.dll 2>nul
rmdir /s /q dist\Grimmon\_internal\PySide6\translations 2>nul
for %%F in (dist\Grimmon\_internal\PySide6\Qt6Quick*.dll dist\Grimmon\_internal\PySide6\Qt6Qml*.dll dist\Grimmon\_internal\PySide6\Qt6Pdf*.dll dist\Grimmon\_internal\PySide6\Qt6Svg*.dll dist\Grimmon\_internal\PySide6\Qt6VirtualKeyboard*.dll) do del /q "%%F" 2>nul
powershell -Command "Compress-Archive -Path dist\Grimmon -DestinationPath Grimmon-win.zip -Force"
powershell -Command "(Get-FileHash Grimmon-win.zip -Algorithm SHA256).Hash.ToLower() | Out-File -Encoding ascii Grimmon-win.zip.sha256"
echo 완료: Grimmon-win.zip (+ Grimmon-win.zip.sha256 도 릴리즈에 같이 올리세요)
pause
