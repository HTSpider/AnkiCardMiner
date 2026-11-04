"""Tests the pieces behind Today, Library and Anki that work without Anki or the internet."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import shutil
import tempfile
from pathlib import Path

import anki
import app
import library

failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


temp = Path(tempfile.mkdtemp())

# ----- Meanings shown in lists -----
yomitan = ('<div class="yomitan-glossary"><ol><li><i>(1, n, vs, JMdict [2026-07-07])</i> <span><ul data-sc-content="glossary">'
           '<li>meeting up</li><li>gathering</li><li>assembly</li></ul></span></li></ol>'
           '<div data-sc-content="example-sentence">隊長は部下に直ちに集合するように命令した。</div></div>')
check("Yomitan meanings keep only the glosses", app.short_meaning(yomitan) == "meeting up; gathering; assembly", app.short_meaning(yomitan))
check("Plain meanings split on list items", app.short_meaning("<ol><li>camera</li></ol>") == "camera")
check("Entities become characters", app.short_meaning("(おくり) to send&nbsp;") == "(おくり) to send", repr(app.short_meaning("(おくり) to send&nbsp;")))
check("At most four meanings", app.short_meaning("<ol>" + "".join(f"<li>m{i}</li>" for i in range(8)) + "</ol>") == "m0; m1; m2; m3")
check("Style blocks are ignored", app.short_meaning("<style>span{cursor:help}</style>sigh") == "sigh")

# ----- Games -----
for name in ("KNOWN_FILE", "CHATS_FILE", "SETTINGS_FILE", "MEANINGS_FILE", "CHOICES_FILE", "NOTES_FILE", "GRAMMAR_FILE"):
    setattr(app, name, temp / Path(getattr(app, name)).name)
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
app.USER_DATA = temp
api = app.Api()
check("Koto Battle keeps its old tag", api._game_tag("Koto Battle") == "koto-battle")
check("Other games get a game tag", api._game_tag("Pokémon Crystal") == "game::Pokémon_Crystal", api._game_tag("Pokémon Crystal"))
check("An empty game name is refused", "error" in api.set_game("   "))
api.set_game("  Dragon   Quest V ")
check("The game name is tidied and remembered", api._game_name() == "Dragon Quest V" and app.read_json(app.SETTINGS_FILE, {})["currentGame"] == "Dragon Quest V")
check("Old boxes without a game count as Koto Battle", api._game_name({"file": "x.png"}) == "Dragon Quest V" and api._game_name({"game": "Koto Battle"}) == "Koto Battle")

# ----- Cards can carry several tags -----
note = anki.build_note("Words ive found", "カメラ", "カメラ", [{"gloss": ["camera"]}], "古いカメラ", "カメラ", b"png", None, "",
                       None, ["anime::Cyberpunk_Edgerunners_2", "anilist::195539"])
check("Anime cards get the show and its AniList id", note["tags"] == ["anime::Cyberpunk_Edgerunners_2", "anilist::195539"])
check("Their pictures are named for anime", note["picture"][0]["filename"].startswith("anime_"))
game_note = anki.build_note("Words ive found", "魔法", "まほう", [{"gloss": ["magic"]}], "まほう", "まほう", b"png", None, "", None, "game::Dragon_Quest_V")
check("Game cards get the game's tag", game_note["tags"] == ["game::Dragon_Quest_V"] and game_note["picture"][0]["filename"].startswith("game_"))

# ----- The Library remembers lookups, and copes with no key or no internet -----
lib = library.Library(temp / "lib", {})
entry = lib.game("Some Game")
check("A game with no IGDB key still gets an entry", entry["name"] == "Some Game" and "cover" not in entry)
check("The Library is saved to disk", (temp / "lib" / "library.json").exists())
lib.link_title("Karakai Jouzu no Takagi-san", 99468)
check("A show's other names point at the same AniList id", library.Library(temp / "lib", {}).data["titles"]["Karakai Jouzu no Takagi-san"] == 99468)

# ----- The console's newest picture -----
check("No console means no live picture", api.live_frame("top") is None)

shutil.rmtree(temp, ignore_errors=True)
print("All passed" if not failures else f"{failures} failed")
