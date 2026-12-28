"""Builds the plugin file Seanime loads, with the code from anki-card-miner.js inside it.

Run with --install to also copy it into Seanime's extensions folder. Restart Seanime afterwards.
"""
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "anki-card-miner.json"

manifest = {
    "id": "anki-card-miner",
    "name": "Anki Card Miner",
    "version": "1.4.0",
    "manifestURI": "",
    "language": "javascript",
    "type": "plugin",
    "description": "Save the line being spoken to the Anki Card Miner app with one click.",
    "author": "HTSpider",
    "icon": "",
    "website": "",
    "lang": "multi",
    "payload": (HERE / "anki-card-miner.js").read_text(encoding="utf-8"),
    "plugin": {
        "version": "1",
        "permissions": {
            "scopes": ["playback", "system"],
            "allow": {
                "writePaths": ["$CACHE/AnkiCardMiner/**"],
                "networkAccess": {
                    "allowedDomains": ["localhost:8770"],
                    "reasoning": "Sends what's playing to the Anki Card Miner app on this PC, and nowhere else.",
                },
            },
        },
    },
}

OUT.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
print("Built", OUT)
if "--install" in sys.argv:
    target = Path(os.environ["APPDATA"]) / "Seanime" / "extensions" / OUT.name
    shutil.copyfile(OUT, target)
    print("Installed", target)
