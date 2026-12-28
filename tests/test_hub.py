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

# ----- Learn next leaves out grammar -----
for word, pos, grammar in [("んだ", ["exp"], True), ("でる", ["exp", "aux-v", "v1"], True), ("では", ["conj"], True), ("か", ["prt"], True),
                           ("せっかく", ["adv", "n"], False), ("力", ["n"], False), ("出る", ["v1", "exp"], False)]:
    check(f"{word} {'is' if grammar else 'is not'} grammar", app.is_grammar_word(word, {"senses": [{"pos": pos}]}) == grammar)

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

# ----- Discord messages from YomiCord -----
import json as _json
import seanime
import urllib.request
check("Messages without Japanese are refused", "error" in api.save_discord_line({"text": "hello there"}))
seanime.PORT = 8772
api._bridge.start()
body = _json.dumps({"text": "では晩御飯の後で一緒にゲームしようか", "message": "では晩御飯の後で一緒にゲームしようか", "author": "Kenta",
                    "channel": "雑談", "server": "Japanese study", "id": "123", "time": 1793760000}).encode()
reply = _json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8772/discord", body, {"Content-Type": "application/json"}), timeout=10))
check("YomiCord's message is saved", reply.get("sentence") == "では晩御飯の後で一緒にゲームしようか", reply)
check("The same message isn't saved twice", "already saved" in api.save_discord_line(_json.loads(body)).get("error", ""))
saved = api.get_history("", "discord")
check("Messages are listed under Discord only", len(saved) == 1 and not any(i.get("source") == "discord" for i in api.get_history("", "game")))
check("Each message gets a picture", (app.CAPTURES / saved[0]["file"]).read_bytes()[1:4] == b"PNG")
opened = api.open_capture(saved[0]["file"])
check("A message opens with its words", opened.get("source") == "discord" and any(w["text"] == "晩御飯" for w in opened["words"]),
      [w["text"] for w in opened.get("words", [])])
check("It knows where it was said", opened["server"] == "Japanese study" and opened["channel"] == "雑談" and opened["author"] == "Kenta")
looked = _json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8772/discord/lookup", body, {"Content-Type": "application/json"}), timeout=30))
check("YomiCord's lookup reuses the saved message", looked.get("file") == saved[0]["file"] and len(api.get_history("", "discord")) == 1)
check("The lookup sends back the words", any(r["text"] == "晩御飯" and r["options"] for r in looked.get("rows", [])), [r["text"] for r in looked.get("rows", [])])
item = api.history[0]
check("Discord cards say who sent them and where", api._tags_for(item) == ["yomicord", "discord", "discord::from::Kenta", "discord::in::雑談"], api._tags_for(item))
check("DM cards only say who sent them", api._tags_for({**item, "channel": "Direct message"}) == ["yomicord", "discord", "discord::from::Kenta"])
app.QUEUE = temp / "queue"
app.QUEUE.mkdir(exist_ok=True)
(app.QUEUE / "1_discord.json").write_text(_json.dumps({"kind": "discord", "text": "明日は雨が降るらしいよ", "author": "Kenta", "channel": "雑談",
                                                        "id": "456", "savedAt": 1793760100}), encoding="utf-8")
api._add_queued(app.QUEUE / "1_discord.json")
waited = next((h for h in api.history if h.get("messageId") == "456"), None)
check("A message saved while the app was closed is added", waited and waited["sentence"] == "明日は雨が降るらしいよ" and waited["time"] == 1793760100, waited)
check("Its waiting file is cleared", not any(app.QUEUE.iterdir()))
if waited:
    api.delete_capture(waited["file"])
check("Anime cards keep their show tags", api._tags_for({"source": "anime", "show": "Cyberpunk: Edgerunners 2", "mediaId": 195539})
      == ["anime::Cyberpunk_Edgerunners_2", "anilist::195539"])
check("Game cards keep the game's tag", api._tags_for({"game": "Koto Battle"}) == ["koto-battle"])
check("Unknown YomiCord requests are refused", "error" in api.discord_request("/discord/nope", {}))
api.history[0]["example"] = True
api.discard_example(item["file"])
check("An unused example line is removed", not api.get_history("", "discord"))
api.set_deck("Words ive found")
check("The chosen deck is remembered for YomiCord", api._deck() == "Words ive found")
api._bridge.server.shutdown()

# ----- The console's newest picture -----
check("No console means no live picture", api.live_frame("top") is None)

shutil.rmtree(temp, ignore_errors=True)
print("All passed" if not failures else f"{failures} failed")
