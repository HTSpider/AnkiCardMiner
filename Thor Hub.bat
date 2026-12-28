@echo off
rem Thor Hub: show or control the AYN Thor's screens, send it files and more, over Wi-Fi.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" miner\thor_hub.py
