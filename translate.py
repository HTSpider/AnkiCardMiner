"""Full-sentence machine translation. Only called when the player asks, or adds a card."""
import json
import urllib.parse
import urllib.request

GOOGLE_URL = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=ja&tl=en&dt=t&q={text}"
MYMEMORY_URL = "https://api.mymemory.translated.net/get?langpair=ja|en&q={text}"


def _google(text):
    with urllib.request.urlopen(GOOGLE_URL.format(text=urllib.parse.quote(text)), timeout=10) as response:
        return "".join(part[0] for part in json.load(response)[0] if part[0])


def _mymemory(text):
    with urllib.request.urlopen(MYMEMORY_URL.format(text=urllib.parse.quote(text)), timeout=10) as response:
        return json.load(response)["responseData"]["translatedText"]


def translate(text):
    """Returns English, or None if neither service answered."""
    for service in (_google, _mymemory):
        try:
            result = service(text)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        if result:
            return result
    return None
