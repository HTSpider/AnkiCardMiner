"""Covers and details for the Library: anime from AniList, games from IGDB. Everything is kept in user-data so it's fetched once."""
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

ANILIST_URL = "https://graphql.anilist.co"
IGDB_URL = "https://api.igdb.com/v4/games"
TWITCH_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
IGDB_IMAGE = "https://images.igdb.com/igdb/image/upload/t_cover_big/{}.jpg"
AGENT = {"User-Agent": "Mozilla/5.0 (Anki Card Miner)"}  # AniList's image server refuses requests without one
ANIME_FIELDS = """id title { english romaji native } seasonYear episodes genres averageScore
  studios(isMain: true) { nodes { name } } coverImage { extraLarge color } bannerImage"""


def _post_json(url, body, headers=None, timeout=20):
    data = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body
    request = urllib.request.Request(url, data, {**AGENT, "Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _download(url, out):
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=30) as response:
        Path(out).write_bytes(response.read())


class Library:
    def __init__(self, folder, settings):
        self.folder = Path(folder)
        self.covers = self.folder / "covers"
        self.covers.mkdir(parents=True, exist_ok=True)
        self.file = self.folder / "library.json"
        self.settings = settings
        try:
            self.data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("anime", {})  # AniList id -> details
        self.data.setdefault("titles", {})  # a title or tag as written -> AniList id
        self.data.setdefault("games", {})  # game name -> details
        self._token = None

    def save(self):
        self.file.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")

    # ----- Anime -----

    def _store_anime(self, media):
        entry = {
            "id": media["id"],
            "title": media["title"].get("english") or media["title"].get("romaji"),
            "native": media["title"].get("native"),
            "year": media.get("seasonYear"),
            "episodes": media.get("episodes"),
            "genres": media.get("genres") or [],
            "score": media.get("averageScore"),
            "studio": ((media.get("studios") or {}).get("nodes") or [{}])[0].get("name"),
            "color": (media.get("coverImage") or {}).get("color") or "#7aa2ff",
        }
        for kind, url in (("cover", (media.get("coverImage") or {}).get("extraLarge")), ("banner", media.get("bannerImage"))):
            if url:
                out = self.covers / f"anime_{media['id']}_{kind}{Path(urllib.parse.urlparse(url).path).suffix or '.jpg'}"
                try:
                    if not out.exists():
                        _download(url, out)
                    entry[kind] = out.name
                except OSError:
                    pass
        self.data["anime"][str(media["id"])] = entry
        self.save()
        return entry

    def anime(self, anilist_id):
        """Details for one show, fetched from AniList the first time."""
        key = str(int(anilist_id))
        if key not in self.data["anime"]:
            try:
                reply = _post_json(ANILIST_URL, {"query": f"query ($id: Int) {{ Media(id: $id, type: ANIME) {{ {ANIME_FIELDS} }} }}",
                                                 "variables": {"id": int(anilist_id)}})
                self._store_anime(reply["data"]["Media"])
            except (OSError, ValueError, KeyError, TypeError):
                return None
        return self.data["anime"].get(key)

    def anime_by_title(self, title):
        """Finds a show from a name, such as one taken from a card's tag. The answer is remembered."""
        if title in self.data["titles"]:
            found = self.data["titles"][title]
            return self.data["anime"].get(str(found)) if found else None
        try:
            reply = _post_json(ANILIST_URL, {"query": f"query ($q: String) {{ Media(search: $q, type: ANIME) {{ {ANIME_FIELDS} }} }}",
                                             "variables": {"q": title}})
            entry = self._store_anime(reply["data"]["Media"])
        except (OSError, ValueError, KeyError, TypeError):
            return None  # not remembered, so it's tried again next time
        self.data["titles"][title] = entry["id"]
        self.save()
        return entry

    def link_title(self, title, anilist_id):
        if title and anilist_id and self.data["titles"].get(title) != int(anilist_id):
            self.data["titles"][title] = int(anilist_id)
            self.save()

    # ----- Games -----

    def _igdb(self, body):
        client, secret = self.settings.get("igdbClientId"), self.settings.get("igdbClientSecret")
        if not client or not secret:
            return None
        if not self._token or self._token[1] < time.time():
            query = urllib.parse.urlencode({"client_id": client, "client_secret": secret, "grant_type": "client_credentials"})
            request = urllib.request.Request(f"{TWITCH_TOKEN_URL}?{query}", method="POST")
            with urllib.request.urlopen(request, timeout=20) as response:
                token = json.load(response)
            self._token = (token["access_token"], time.time() + token["expires_in"] - 60)
        request = urllib.request.Request(IGDB_URL, body.encode("utf-8"), {"Client-ID": client, "Authorization": f"Bearer {self._token[0]}"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)

    def game(self, name):
        """Details and box art for a game, looked up on IGDB the first time."""
        entry = self.data["games"].get(name)
        if entry and (entry.get("cover") or entry.get("looked")):
            return entry
        entry = {"name": name}
        try:
            quoted = name.replace('"', "")
            found = self._igdb(f'search "{quoted}"; fields name, first_release_date, platforms.name, cover.image_id, '
                               f'involved_companies.company.name, involved_companies.developer; limit 5;') or []
            # The closest name wins, so "Koto Battle" picks the game rather than a card set that mentions it.
            found.sort(key=lambda g: (not g.get("cover"), not g.get("name", "").lower().startswith(name.lower()[:6])))
            if found:
                game = found[0]
                entry.update({"title": game.get("name"), "platforms": [p["name"] for p in game.get("platforms", [])],
                              "year": time.gmtime(game["first_release_date"]).tm_year if game.get("first_release_date") else None,
                              "developer": next((c["company"]["name"] for c in game.get("involved_companies", []) if c.get("developer")), None)})
                if game.get("cover"):
                    out = self.covers / f"game_{re.sub(r'[^A-Za-z0-9]+', '_', name)}_cover.jpg"
                    if not out.exists():
                        _download(IGDB_IMAGE.format(game["cover"]["image_id"]), out)
                    entry["cover"] = out.name
            entry["looked"] = True  # stops asking again for a game IGDB doesn't know
        except (OSError, ValueError, KeyError, TypeError):
            pass  # no key or no internet: try again next time
        self.data["games"][name] = entry
        self.save()
        return entry

    def picture(self, name):
        path = self.covers / name if name else None
        return path.read_bytes() if path and path.exists() else None
