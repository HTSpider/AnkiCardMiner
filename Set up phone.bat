@echo off
rem Puts Anki Card Miner on your Android phone, or updates it, for mining physical manga (Book pages).
rem Plug the phone into this PC with a USB cable first, with USB debugging switched on
rem (Settings > About phone > tap Build number 7 times, then Settings > System > Developer options > USB debugging).
setlocal
set "ROOT=%~dp0"
rem The same adb the hub uses: from the Android SDK, or the one that comes with scrcpy.
set "ADB=adb"
for /f "usebackq delims=" %%A in (`call "%ROOT%.venv\Scripts\python.exe" "%ROOT%miner\thor_link.py" adb`) do set "ADB=%%A"
set "APK=%ROOT%thor-app\AnkiCardMinerThor.apk"

if not exist "%APK%" (
  echo Downloading the app from GitHub...
  powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; $u='https://github.com/HTSpider/AnkiCardMiner/releases/latest/download'; Invoke-WebRequest \"$u/AnkiCardMinerThor.apk\" -OutFile '%APK%'; Invoke-WebRequest \"$u/AnkiCardMinerThor.json\" -OutFile '%ROOT%thor-app\AnkiCardMinerThor.json'" >nul 2>nul
)
if not exist "%APK%" (
  echo The app hasn't been built yet. Building it now...
  call "%ROOT%thor-app\build.cmd" || exit /b 1
)

"%ADB%" wait-for-usb-device >nul 2>nul
echo Installing Anki Card Miner on your phone...
"%ADB%" -d install -r -g "%APK%" || (echo Couldn't install. Check the phone is plugged in and allowed this PC. & pause & exit /b 1)
echo.
echo Done. On your phone, open Anki Card Miner. Keep the phone and this PC on the same Wi-Fi,
echo and your book pages are kept the same on both whenever both apps are open.
pause
