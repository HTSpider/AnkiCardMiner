"""Where everything lives. The program is in miner, and everything that's yours is in user-data."""
from pathlib import Path

CODE = Path(__file__).parent
ROOT = CODE.parent
USER_DATA = ROOT / "user-data"  # captures, backups, settings and what you've taught the app
DATA = ROOT / "data"  # the dictionary, which can be rebuilt
