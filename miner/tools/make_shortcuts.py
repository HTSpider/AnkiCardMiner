"""Makes the Start menu and desktop shortcuts for Anki Card Miner, and a Start menu one for Thor Hub.
The launcher (Anki Card Miner.exe) runs this once, after setting up Python. Pinning a shortcut to the taskbar
keeps the app's own icon, and opening the app groups with the pin."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # miner
sys.path.insert(0, str(HERE))

import thor_hub  # noqa: E402
from windows_shell import APP_ID, set_shortcut_identity  # noqa: E402

PYTHONW = HERE.parent / ".venv" / "Scripts" / "pythonw.exe"


def make(link, script, icon, description, app_id):
    command = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = $env:TARGET; "
               "$s.Arguments = $env:ARGS; $s.WorkingDirectory = $env:WORKDIR; $s.IconLocation = $env:ICON; "
               "$s.Description = $env:DESCRIPTION; $s.Save()")
    env = dict(os.environ, LINK=str(link), TARGET=str(PYTHONW), ARGS=f'"{script}"', WORKDIR=str(HERE.parent),
               ICON=f"{icon},0", DESCRIPTION=description)
    subprocess.run(["powershell", "-NoProfile", "-Command", command], env=env, timeout=30, check=True,
                   creationflags=0x08000000)
    set_shortcut_identity(link, app_id)
    print(f"Made {link}")


def main():
    start_menu, desktop = (p.parent for p in thor_hub.shortcut_places())
    for folder in (start_menu, desktop):
        make(folder / "Anki Card Miner.lnk", HERE / "app.py", HERE / "icon.ico",
             "Mine Japanese from games, anime and Discord into Anki cards", APP_ID)
    make(start_menu / "Thor Hub.lnk", HERE / "thor_hub.py", HERE / "thor_hub.ico",
         "Show, control and send files to the AYN Thor over Wi-Fi", thor_hub.APP_ID)


if __name__ == "__main__":
    main()
