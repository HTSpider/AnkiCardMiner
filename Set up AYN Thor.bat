@echo off
rem Puts Anki Card Miner on the AYN Thor, and sets it up so the cable is never needed again: after this, new
rem versions go onto the Thor by themselves over Wi-Fi, and Thor Hub.bat reaches it without the cable.
rem Plug the Thor into this PC with a USB cable first, with USB debugging switched on
rem (Settings > About > tap Build number 7 times, then Settings > System > Developer options).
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
  echo The Thor app hasn't been built yet. Building it now...
  call "%ROOT%thor-app\build.cmd" || exit /b 1
)

echo Waiting for the Thor on USB. If it asks whether to allow this PC, tick "Always allow" and tap Allow.
"%ADB%" wait-for-usb-device >nul 2>nul
"%ROOT%.venv\Scripts\python.exe" "%ROOT%miner\thor_link.py" setup || (pause & exit /b 1)
echo.
echo On the Thor, open Anki Card Miner: it goes to the bottom screen by itself.
echo On this PC, choose AYN Thor in Anki Card Miner's Settings, under Game.
echo From now on, updates reach the Thor over Wi-Fi while Anki Card Miner is open on the PC.
pause
