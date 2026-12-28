@echo off
rem Builds "Anki Card Miner.exe" in the main folder from Launcher.cs, with the C# compiler that comes with Windows.
set "HERE=%~dp0"
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize+ ^
  /win32icon:"%HERE%..\miner\icon.ico" /out:"%HERE%..\Anki Card Miner.exe" ^
  /r:System.Windows.Forms.dll /r:System.Drawing.dll "%HERE%Launcher.cs" || exit /b 1
echo Built "%HERE%..\Anki Card Miner.exe"
