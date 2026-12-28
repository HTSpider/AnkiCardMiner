@echo off
rem Builds the phone / Thor app and puts it on GitHub as a release (tag phone-<versionCode>), so phones and the Thor
rem update themselves even when the PC is off. Needs build.cmd's tools and the GitHub CLI (gh) signed in.
set "HERE=%~dp0"
call "%HERE%build.cmd" || exit /b 1
for /f %%V in ('powershell -NoProfile -Command "(Get-Content -Raw '%HERE%AnkiCardMinerThor.json' | ConvertFrom-Json).elements[0].versionCode"') do set "CODE=%%V"
copy /Y "%HERE%AnkiCardMinerThor.apk" "%HERE%app\build\AnkiCardMiner.apk" >nul
gh release create "phone-%CODE%" "%HERE%app\build\AnkiCardMiner.apk" -R HTSpider/AnkiCardMiner --title "Phone app %CODE%" --notes "Anki Card Miner / Manga Scanner for Android phones and the AYN Thor. Installed copies update themselves." || exit /b 1
echo Published phone-%CODE%
