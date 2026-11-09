"""Tests the Claude features with a fake Claude Code, so it uses none of the plan's limit."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import paths
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import ai
import app

HERE = Path(__file__).parent
IMAGE = HERE / "test_images" / "3DSnickerStream-2026-11-01_16-19-56.png"
failures = 0
calls = []
reply = {"result": "もつ means to have here.", "structured_output": {"picks": []}, "is_error": False}
status = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}
return_code = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


class Finished:
    def __init__(self, stdout, returncode=0, stderr=""):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr


def fake_run(command, input, env, cwd, **options):
    calls.append({"command": command, "input": input, "env": env, "cwd": cwd, "options": options})
    if command[1:3] == ["auth", "status"]:
        return Finished(json.dumps(status))
    return Finished(json.dumps(reply), return_code)


ai.subprocess.run = fake_run
ai.find_claude = lambda: "fake-claude.exe"

temp = Path(tempfile.mkdtemp())
app.CAPTURES = temp / "captures"
app.CAPTURES.mkdir()
app.HISTORY_FILE = app.CAPTURES / "history.json"
for name, attribute in (("known", "KNOWN_FILE"), ("choices", "CHOICES_FILE"), ("names", "NAMES_FILE"), ("notes", "NOTES_FILE"),
                        ("settings", "SETTINGS_FILE"), ("meanings", "MEANINGS_FILE"), ("chats", "CHATS_FILE"), ("grammar", "GRAMMAR_FILE")):
    setattr(app, attribute, temp / f"{name}.json")
app.FONT_FILE = temp / "font.npz"
shutil.copy(paths.USER_DATA / "font.npz", app.FONT_FILE)
shutil.copy(paths.USER_DATA / "names.json", app.NAMES_FILE)
api = app.Api()

# Reading the usage report.
REPORT = """You are currently using your subscription to power your Claude Code usage

Current session: 28% used · resets Nov 2, 1:50am (Europe/London)
Current week (all models): 12% used · resets Nov 5, 3am (Europe/London)

Last 24h · 183 requests
  91%  Give simple subagents a cheaper model"""
usage = ai.parse_usage(REPORT)
check("the week's percentage is read", usage["week"] == {"percent": 12, "resets": "Nov 5, 3am (Europe/London)"}, str(usage["week"]))
check("the session's percentage is read", usage["session"]["percent"] == 28)
check("other percentages in the report are ignored", usage["week"]["percent"] != 91 and usage["session"]["percent"] != 91)
check("an unfamiliar report gives no number, not a wrong one", ai.parse_usage("Something new: 50%") == {"week": None, "session": None})
reply["result"] = REPORT
calls.clear()
check("the app reads it from Claude Code", api.claude_usage()["week"]["percent"] == 12)
check("the check is just the usage command", calls[-1]["command"][-1] == "/usage" and "--system-prompt" not in calls[-1]["command"])
reply["result"] = "もつ means to have here."

# Sign-in checks.
check("a Pro sign-in is accepted", api.ai_status()["available"] and api.ai_status()["plan"] == "pro")
status["authMethod"] = "api-key"
check("an API-key sign-in is refused, so nothing is billed by surprise", not api.ai_status(True)["available"])
status.update(authMethod="claude.ai", loggedIn=False)
check("being signed out is explained", "signed in" in api.ai_status(True)["problem"])
status["loggedIn"] = True
api.ai_status(True)
original_find = ai.find_claude
ai.find_claude = lambda: None
check("a missing Claude Code is explained", "wasn't found" in api.ai_status(True)["problem"])
ai.find_claude = original_find
api.ai_status(True)

# The safety settings on every real request.
calls.clear()
line = api.read_file(str(IMAGE))
print("Line:", line["sentence"])
api.pick_meanings(None)
request = calls[-1]
arguments = request["command"]
print("Prompt starts:", request["input"][:120].replace("\n", " | "))
check("no tools are available", arguments[arguments.index("--tools") + 1] == "")
check("personal settings aren't loaded", arguments[arguments.index("--setting-sources") + 1] == "")
check("no plug-in servers are loaded", "--strict-mcp-config" in arguments)
check("nothing is saved as a Claude Code session", "--no-session-persistence" in arguments)
check("API credentials are removed, so it uses the plan", "ANTHROPIC_API_KEY" not in request["env"] and "ANTHROPIC_AUTH_TOKEN" not in request["env"])
check("it runs in an empty folder, not the project", Path(request["cwd"]).resolve() != HERE.resolve())
check("the game text goes by input, not on the command line", line["sentence"] in request["input"] and not any(line["sentence"] in a for a in arguments))
check("structured answers are requested", "--json-schema" in arguments)

# Choosing meanings: じしん should be able to become 自信.
row_number = next(i for i, row in enumerate(line["words"]) if row["text"] == "じしん")
number = candidate = None
for part in request["input"].split("\n\n"):
    if part.startswith("Word ") and part.split("\n")[0].endswith(": じしん"):
        number = int(part.split()[1].rstrip(":"))
        candidate = next(i for i, text in enumerate(part.split("\n")[1:]) if "自信" in text)
reply["structured_output"] = {"picks": [{"word": number, "candidate": candidate}, {"word": 999, "candidate": 0}]}
api.meanings = {}
calls.clear()
picked = api.pick_meanings(None)
print("Picks:", picked["picks"])
check("the pick is for the right word", any(p["row"] == row_number and p["word"] == "自信" for p in picked["picks"]))
check("an impossible word number is ignored", len(picked["picks"]) == 1)
translated = []
app.translate = lambda text: translated.append(text) or "EN"
api.translation_for(None)
check("the translation uses the AI's chosen word", "自信" in translated[-1] and "自身" not in translated[-1], translated[-1])
api.choices["じしん"] = {"word": "地震", "swap": True}
api.translation_for(None)
check("the player's own choice beats the AI's", "地震" in translated[-1], translated[-1])
del api.choices["じしん"]
count = len(calls)
check("the same line uses no more of the limit", api.pick_meanings(None)["picks"] == picked["picks"] and len(calls) == count)
fresh = app.Api()
fresh.account = api.account
fresh.read_file(str(IMAGE))
check("saved picks survive a restart", fresh.pick_meanings(None)["picks"] == picked["picks"] and len(calls) == count)

# The chat.
calls.clear()
answer = api.ask_ai("What is もつ doing here?", None)
check("the question gets an answer", answer.get("answer") == "もつ means to have here.")
system = calls[-1]["command"][calls[-1]["command"].index("--system-prompt") + 1]
check("Claude is told the line", line["sentence"] in system)
check("Claude is given the word guesses", "バトル" in system)
api.ask_ai("And じしん?", None)
check("a follow-up includes the conversation", "What is もつ doing here?" in calls[-1]["input"] and "もつ means to have here." in calls[-1]["input"] and "And じしん?" in calls[-1]["input"])
check("an empty question sends nothing", "error" in api.ask_ai("   ", None))

# Saved chats.
restarted = app.Api()
saved = restarted.get_chats().get(line["sentence"], [])
check("a conversation survives a restart", len(saved) == 4 and saved[0] == {"kind": "you", "text": "What is もつ doing here?"} and saved[1]["kind"] == "claude", str(saved[:1]))
restarted.account = api.account
restarted.read_file(str(IMAGE))
calls.clear()
restarted.ask_ai("One more?", None)
check("a saved conversation carries on", "What is もつ doing here?" in calls[-1]["input"])
api.chats = restarted.chats
restarted.stream.stop()

# Searching every capture, not just the newest ones.
real_history = api.history
one_file = real_history[0]["file"]
api.history = [{"file": one_file, "sentence": f"ふつうのぶん{i}", "time": i} for i in range(200)]
api.history[150]["sentence"] = "とくべつなことば"
check("the list stops at the newest ones", len(api.get_history()) == app.HISTORY_SHOWN)
found = api.get_history("とくべつ")
check("search finds a capture past that", len(found) == 1 and found[0]["sentence"] == "とくべつなことば")
check("search ignores spaces", len(api.get_history("とくべつ な")) == 1)
check("search with no match is empty", api.get_history("みつからない") == [])
api.history = real_history

# Deleting a capture removes its chat, unless another capture has the same text.
copy = {**api.history[0], "file": "copy.png"}
api.history.insert(0, copy)
api.delete_capture("copy.png")
check("a chat stays while another capture has that text", line["sentence"] in api.chats)
api.delete_capture(api.history[0]["file"])
check("deleting the last one removes its chat", line["sentence"] not in api.chats and line["sentence"] not in app.read_json(app.CHATS_FILE, {}))
line = api.read_file(str(IMAGE))

# Model choice.
def model_used():
    arguments = calls[-1]["command"]
    return arguments[arguments.index("--model") + 1] if "--model" in arguments else ""


api.ask_ai("Hi", None)
check("questions use Haiku by default", model_used() == "haiku")
api.meanings = {}
reply["structured_output"] = {"picks": []}
api.pick_meanings(None)
check("meaning checks use Haiku by default", model_used() == "haiku")
reply["result"] = "A stronger answer."
question_count = len(api.chats[line["sentence"]])
again = api.ask_again(None)
check("Ask again uses the stronger model", model_used() == "")
check("Ask again replaces the answer", again.get("answer") == "A stronger answer." and len(api.chats[line["sentence"]]) == question_count and api.chats[line["sentence"]][-1][1] == "A stronger answer.")
check("Ask again doesn't resend the old answer", "もつ means" not in calls[-1]["input"].split("Latest question")[-1])
reply["result"] = "fine"
api.save_ai_settings("sonnet", "opus", True)
api.ask_ai("Hi again", None)
check("a chosen quick model is used", model_used() == "sonnet")
api.save_ai_settings("not-a-model", "also-not", True)
check("an unknown model is ignored", api.ai_status()["quickModel"] == "sonnet" and api.ai_status()["strongModel"] == "opus")
api.save_ai_settings("haiku", "", True)

# Grammar.
POINT = {"pattern": "〜たら", "in_line": "なかったら", "meaning": "if; when", "explanation": "It sets the condition.",
         "example_japanese": "雨がふったら、いえにいます。", "example_english": "If it rains, I'll stay home."}
calls.clear()
check("looking for saved grammar never asks Claude", api.get_grammar(None) == {"points": None} and not calls)
reply["structured_output"] = {"points": [POINT]}
# An empty deck, so the real deck's cards can't hide this test's grammar.
deck_before = api.deck.index
api.deck.index = {}
found = api.find_grammar(None)
check("grammar is found", found["points"][0]["pattern"] == "〜たら" and found["points"][0]["deck"] is None)
check("grammar uses the stronger model", model_used() == "")
check("grammar asks for a structured answer", "--json-schema" in calls[-1]["command"])
check("no tools for grammar either", calls[-1]["command"][calls[-1]["command"].index("--tools") + 1] == "")
count = len(calls)
check("the same line isn't asked about twice", api.find_grammar(None)["points"][0]["pattern"] == "〜たら" and len(calls) == count)
check("saved grammar comes back without asking", api.get_grammar(None)["points"][0]["pattern"] == "〜たら" and len(calls) == count)
later = app.Api()
later.account = api.account
later.deck.index = {}
later.read_file(str(IMAGE))
check("saved grammar survives a restart", later.get_grammar(None)["points"][0]["pattern"] == "〜たら")
later.stream.stop()
api.deck.index = deck_before

# Matching grammar already in the deck.
real_index = api.deck.index
api.deck.index = {"たら": [("Grammer", 30, 111)], "ている": [("Grammer", 5, 222)], "〜ば": [("Grammer", 9, 333)]}
check("〜たら matches たら", api.deck.grammar_status("〜たら")["note"] == 111)
check("～ている matches ている", api.deck.grammar_status("～ている")["note"] == 222)
check("ば matches 〜ば", api.deck.grammar_status("ば")["note"] == 333)
check("a list of forms matches any", api.deck.grammar_status("〜なら／〜たら")["note"] == 111)
check("other grammar doesn't match", api.deck.grammar_status("〜ので") is None)
hidden = api.get_grammar(None)
check("grammar already in the deck isn't shown again", hidden["points"] == [] and hidden["alreadyInDeck"] == 1, str(hidden))
check("it's hidden even though the line and example are new", api.grammar[line["sentence"]][0]["pattern"] == "〜たら")
check("a pattern naming two forms matches either", api.deck.grammar_status("〜なんだ (〜たら)")["note"] == 111)

# Claude is told what's already in the grammar deck, so it finds other points.
api.deck.index = {"〜なんだ(〜なのだ)": [("Grammer", 9, 444)], "〜なんだ": [("Grammer", 9, 444)], "たら": [("Words ive found", 30, 111)]}
check("the grammar deck's patterns are listed", api.deck.grammar_cards() == ["〜なんだ", "〜なんだ(〜なのだ)"], str(api.deck.grammar_cards()))
saved_grammar = api.grammar
api.grammar = {}
calls.clear()
api.find_grammar(None)
told = calls[-1]["command"][calls[-1]["command"].index("--system-prompt") + 1]
check("Claude is told the grammar already on cards", "already has cards" in told and "- 〜なんだ" in told)
check("words-deck cards aren't sent as grammar", "- たら" not in told)
api.grammar = saved_grammar
api.deck.index = {}
check("a deleted card stops matching on the next look", api.get_grammar(None)["points"][0]["deck"] is None)

# Knowing a grammar point.
point = api.get_grammar(None)["points"][0]
check("a point starts as not known", point["known"] is False and point["knownKey"] == "grammar:たら")
api.set_known(point["knownKey"], True)
check("Know is remembered", api.get_grammar(None)["points"][0]["known"] is True)
check("Know is saved", "grammar:たら" in app.read_json(app.KNOWN_FILE, []))
check("knowing grammar doesn't mark the word たら known", "たら" not in api.known)
api.set_known(point["knownKey"], False)
check("Forget undoes it", api.get_grammar(None)["points"][0]["known"] is False)

# Sound-only matches: a card reading はし shouldn't mark 橋 or 箸 as in the deck.
api.deck.index = {"はし": [("Words ive found", 3, 7)], "猫": [("Words ive found", 4, 8)], "から": [("Grammer", 5, 9)]}
check("a kana card doesn't match a kanji word", api.deck.word_status(["橋"], ["はし"], False) is None)
check("a kanji card still matches", api.deck.word_status(["猫"], ["ねこ"], False)["card"] == "猫")
check("a word usually in kana still matches by kana", api.deck.word_status(["此れ"], ["から"], True)["card"] == "から")
check("a kana-only word still matches", api.deck.word_status([], ["から"], False)["card"] == "から")

# A bad refresh says so, and doesn't pretend the labels are current.
real_refresh_call = api.deck.refresh
api.deck.refresh = lambda: False
check("a failed refresh is reported", api.reload_decks()["refreshed"] is False)
api.deck.refresh = real_refresh_call
api.deck.index = real_index

# Grammar cards. Nothing is really sent to Anki here.
sent = []
real_ask, real_refresh = app.anki.ask, api.deck.refresh
app.anki.ask = lambda action, **params: sent.append(params) or 42
api.deck.refresh = lambda: True
audio_calls = []
real_audio = app.anki.fetch_audio
app.anki.fetch_audio = lambda word, reading: audio_calls.append(word)
app.translate = lambda text: f"EN[{text}]"
result = api.add_grammar_card(POINT, None)
note = sent[-1]["note"]
print("Grammar card:", {key: value[:90] for key, value in note["fields"].items()})
check("the card goes to the Grammer deck", note["deckName"] == "Grammer" and result["note"] == 42)
check("the front is the pattern", note["fields"]["Vocab (Front)"] == "〜たら")
check("the meaning, explanation and example are on the back", all(text in note["fields"]["Meaning (Back)"] for text in ("if; when", "It sets the condition.", "雨がふったら")))
check("the sentence is there with the grammar in bold", "<b>なかったら</b>" in note["fields"]["Source Sentence"])
check("the card has the picture", note["picture"][0]["fields"] == ["Image"])
check("the card has a translation", note["fields"]["Translation"].startswith("EN["))
check("no audio is fetched for a grammar pattern", not audio_calls and "audio" not in note)
app.anki.ask, api.deck.refresh, app.anki.fetch_audio = real_ask, real_refresh, real_audio
reply["structured_output"] = "nonsense"
api.grammar = {}
check("a garbled grammar answer is handled", "error" in api.find_grammar(None))
reply["structured_output"] = {"points": []}
api.grammar = {}
check("a line with no grammar is fine", api.find_grammar(None)["points"] == [])

# Problems are explained.
reply.update(is_error=True, result="Claude usage limit reached, resets at 5pm")
check("reaching the limit is explained", "usage limit" in api.ask_ai("Hi", None).get("error", ""))
reply.update(result="Please run /login to authenticate")
check("being signed out mid-use is explained", "signed in" in api.ask_ai("Hi", None).get("error", ""))
reply.update(is_error=False, result="fine", structured_output="nonsense")
api.meanings = {}
out = api.pick_meanings(None)
check("a garbled answer is handled", "error" in out and out["picks"] == [])


def too_slow(*args, **kwargs):
    raise subprocess.TimeoutExpired("claude", 1)


ai.subprocess.run = too_slow
check("a timeout is explained", "too long" in api.ask_ai("Hi", None).get("error", ""))
ai.subprocess.run = fake_run
reply.update(structured_output={"picks": []})
api.meanings = {}
api.settings["autoMeanings"] = False
calls.clear()
check("turning automatic meanings off sends nothing", api.pick_meanings(None) == {"picks": []} and not calls)

api.stream.stop()
fresh.stream.stop()
shutil.rmtree(temp, ignore_errors=True)
print("\nFailures:", failures)
