@echo off
rem Builds the Thor app (thor-app\AnkiCardMinerThor.apk). Needs JDK 21 and the Android SDK.
set "HERE=%~dp0"
if not defined JAVA_HOME for /d %%J in ("C:\Program Files\Microsoft\jdk-21*") do set "JAVA_HOME=%%~fJ"
if not defined ANDROID_HOME set "ANDROID_HOME=E:\dev\android-sdk"
call "%HERE%gradlew.bat" -p "%HERE%." assembleRelease --no-daemon -q || exit /b 1
copy /Y "%HERE%app\build\outputs\apk\release\app-release.apk" "%HERE%AnkiCardMinerThor.apk" >nul
rem Its version number: the PC tells the phone and the Thor, which then update themselves.
copy /Y "%HERE%app\build\outputs\apk\release\output-metadata.json" "%HERE%AnkiCardMinerThor.json" >nul
rem The Thor's instant mouse toggle (Select + Start), a separate small app: see mousetoggle\build.gradle.
copy /Y "%HERE%mousetoggle\build\outputs\apk\release\mousetoggle-release.apk" "%HERE%ThorMouseToggle.apk" >nul
rem The Thor's volume slider in Cocoon's look: see volume\build.gradle.
copy /Y "%HERE%volume\build\outputs\apk\release\volume-release.apk" "%HERE%ThorVolume.apk" >nul
echo Built %HERE%AnkiCardMinerThor.apk
