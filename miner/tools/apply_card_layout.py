"""Puts the card layout in anki-card into Anki's "Japaneese" note type.

    apply_card_layout.py --preview <note id> ...   writes preview pages of real notes, changing nothing
    apply_card_layout.py --apply                   saves the current layout to user-data, then applies the new one
    apply_card_layout.py --restore <backup.json>   puts a saved layout back
"""
import base64
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CARD = ROOT / "anki-card"
BACKUPS = ROOT / "user-data"
NOTE_TYPE = "Japaneese"
TEMPLATE = "Card 1"
FONTS = ["_ZenKakuGothicNew-Regular.ttf", "_ZenKakuGothicNew-Bold.ttf"]
# How Anki draws a [sound:] tag, so previews show the same play button.
PLAY_BUTTON = ('<a class="replay-button soundLink" href="#" draggable="false"><svg class="playImage" viewBox="0 0 64 64" '
               'version="1.1"><circle cx="32" cy="32" r="29"></circle><path d="M56.502,32.301l-37.502,20.101l0.329,-40.804'
               'l37.173,20.703Z"></path></svg></a>')


def ask(action, **params):
    body = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    with urllib.request.urlopen("http://127.0.0.1:8765", body, timeout=30) as response:
        reply = json.load(response)
    if reply["error"]:
        raise RuntimeError(reply["error"])
    return reply["result"]


def templates():
    script = (CARD / "card.js").read_text(encoding="utf-8")
    front, back = ((CARD / name).read_text(encoding="utf-8").replace("/* CARD_SCRIPT */", script)
                   for name in ("front.html", "back.html"))
    return front, back, (CARD / "style.css").read_text(encoding="utf-8")


def render(template, fields, tags, deck):
    """Enough of Anki's template language for these templates: sections, inverted sections and fields."""
    def section(match):
        inverted, name, inner = match[1] == "^", match[2], match[3]
        filled = bool(fields.get(name, "").strip())
        return inner if filled != inverted else ""
    for _ in range(3):  # sections can sit inside each other
        template = re.sub(r"\{\{([#^])([^}]+)\}\}(.*?)\{\{/\2\}\}", section, template, flags=re.S)
    values = {**fields, "Tags": html.escape(" ".join(tags)), "Deck": html.escape(deck)}
    return re.sub(r"\{\{([^}#^/]+)\}\}", lambda m: values.get(m[1].strip(), ""), template)


def preview(note_ids, out):
    front, back, css = templates()
    font_css = "".join(f'@font-face {{ font-family: "ACM Gothic"; src: url("data:font/ttf;base64,'
                       f'{base64.b64encode((CARD / name).read_bytes()).decode()}"); font-weight: {weight}; }}'
                       for name, weight in zip(FONTS, (400, 700)))
    notes = ask("notesInfo", notes=[int(n) for n in note_ids])
    decks = {}
    for card in ask("cardsInfo", cards=[c for n in notes for c in n["cards"]]):
        decks[card["note"]] = card["deckName"]
    sides = []
    for note in notes:
        fields = {name: value["value"] for name, value in note["fields"].items()}
        for name, value in fields.items():
            fields[name] = re.sub(r"\[sound:[^\]]+\]", PLAY_BUTTON, value)

            def inline(match):
                data = ask("retrieveMediaFile", filename=match[1])
                kind = "gif" if match[1].endswith(".gif") else "png"
                return f'src="data:image/{kind};base64,{data}" data-name="{match[1]}"' if data else match[0]
            fields[name] = re.sub(r'src="([^"]+)"', inline, fields[name])
        for side in (front, back):
            body = render(side, fields, note["tags"], decks.get(note["noteId"], ""))
            # Previews keep each image's file name, which the pixel-art rule looks for.
            body = body.replace('data-name="koto_battle', 'class="acm-pixel" data-name="koto_battle')
            sides.append(body)
    css = css.replace('.acm-shot img[src^="koto_battle"]', '.acm-shot img[src^="koto_battle"], .acm-shot img.acm-pixel')
    page = ["<!doctype html><meta charset=utf-8><style>", css.replace('@font-face', '@font-face-off'), font_css,
            "body{margin:0} .grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0}</style>"]
    for mode in ("", " nightMode"):
        page.append('<div class="grid">')
        page += [f'<div class="card{mode}">{side}</div>' for side in sides]
        page.append("</div>")
    out.write_text("".join(page), encoding="utf-8")
    print("Preview written to", out)


def apply():
    model = {"templates": ask("modelTemplates", modelName=NOTE_TYPE), "css": ask("modelStyling", modelName=NOTE_TYPE)["css"]}
    BACKUPS.mkdir(exist_ok=True)
    saved = BACKUPS / f"anki-layout-backup-{time.strftime('%Y-%m-%d_%H%M%S')}.json"
    saved.write_text(json.dumps(model, ensure_ascii=False, indent=1), encoding="utf-8")
    print("Old layout saved to", saved)
    for name in FONTS:
        ask("storeMediaFile", filename=name, data=base64.b64encode((CARD / name).read_bytes()).decode())
    front, back, css = templates()
    ask("updateModelTemplates", model={"name": NOTE_TYPE, "templates": {TEMPLATE: {"Front": front, "Back": back}}})
    ask("updateModelStyling", model={"name": NOTE_TYPE, "css": css})
    print("New layout applied to", NOTE_TYPE)


def restore(path):
    model = json.loads(Path(path).read_text(encoding="utf-8"))
    ask("updateModelTemplates", model={"name": NOTE_TYPE, "templates": model["templates"]})
    ask("updateModelStyling", model={"name": NOTE_TYPE, "css": model["css"]})
    print("Layout restored from", path)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--preview"]:
        preview(sys.argv[2:], CARD / "preview.html")
    elif sys.argv[1:2] == ["--apply"]:
        apply()
    elif sys.argv[1:2] == ["--restore"]:
        restore(sys.argv[2])
    else:
        print(__doc__)
