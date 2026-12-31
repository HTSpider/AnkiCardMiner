# Anki Card Miner

Finds Japanese in what you play and watch, shows every word with its reading and meaning, tells you which
words are already in Anki, and adds a card when you press Add.

The tabs along the top switch between its parts:

- **Lines** shows every line you've saved, newest first. The buttons above them show only Anime, Manga, Game or Discord lines, and
  **Save line** saves from what's playing in Kotatsu or Seanime, or from your console. Click a line to open it with its words.
  Beside them are your Anki numbers and **Learn next**: words you keep meeting in your lines that have no card yet. Hover over one to see its meanings, press **+** to add it, or **✓** to mark it as known everywhere in the app.
- **Library** shows every show, manga and game you've mined from, with covers from AniList and box art from IGDB.
  Click one for its page: its saved lines by episode, chapter or day, and its words in Anki. A goal set in Kotatsu is on top, with a button that adds today's words.
- **Anki** shows how your cards are doing, your reviews over the last two weeks, and your worst leeches.
  **New example** on a leech finds a line with that word, first in your saved lines, then in the subtitles of the
  episodes you've watched and the other episodes in their folders, and puts its scene, GIF and voice on the card.
  The first search through a folder takes a little while, as each episode's subtitles are read once.
- **Settings** holds everything else: the deck for new cards, card audio, the glossary, Jimaku, the game's name,
  the IGDB key and the Claude models.

An open line has the others in a list on its left. Nothing plays until you press **Play line**.

These keys work while the app is in front: **↑** and **↓** move through your lines, **S** saves a line,
and **Space** plays an anime line. **Esc** closes whatever is open.

After adding a card, deleting a line or marking a word as known, the message at the bottom offers **Undo** for a few
seconds. Settings save as soon as you change them.
The dot at the top right shows whether Anki is open, and **↻** checks Anki again for new cards.

## Setting it up on your own PC

You need Windows, [Python 3.13](https://www.python.org), [Anki](https://apps.ankiweb.net) with the
[AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on, and [ffmpeg](https://ffmpeg.org) on your PATH.

1. Make the Python environment in this folder:
   ```
   py -3.13 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Build the dictionary. Download `jmdict-eng-*.json.zip` from
   [jmdict-simplified](https://github.com/scriptin/jmdict-simplified/releases), then run:
   ```
   .venv\Scripts\python miner\tools\build_dictionary.py path\to\jmdict-eng.json.zip
   .venv\Scripts\pip install wordfreq
   .venv\Scripts\python miner\tools\build_frequency.py
   ```
3. Open Anki, then double-click `Start Anki Card Miner.bat`.
4. Open **Settings** and connect your own accounts and choices (see below).

## Your own integrations

Everything that links the app to your accounts and devices is in **Settings**, and saves as soon as you change it.
It's stored in `user-data\settings.json` on your PC, which is never uploaded.

| What | Where in Settings | What to do |
|---|---|---|
| **Anki** decks | Cards | Pick the deck for new word cards and the deck for grammar cards. Words already in either deck are marked "in deck". |
| **Anki** note type | Cards | Pick the note type cards are made with. Any note type works. |
| **Card fields** | Cards, beside each part of the card | Pick which field of your note type gets the word, meaning, reading, sentence, translation, picture and audio. Choose **Not used** for any you don't want. The app guesses these when you change note type. |
| **Claude** | Claude | Install [Claude Code](https://claude.com/claude-code) and sign in to your Claude plan. Then pick the models here. |
| **Jimaku** (Japanese subtitles) | Anime | Make a free account at [jimaku.cc](https://jimaku.cc) and paste the API key from its Account page. |
| **IGDB** (game box art) | Game | Make an app at [dev.twitch.tv](https://dev.twitch.tv/console/apps) and paste its client ID and secret. |
| **New 2DS XL** | Game | Type the console's address as NTR shows it, and the name of the game you're playing. |
| **Seanime** | – | Run `.venv\Scripts\python seanime-plugin\build.py --install` once, then allow the plugin in Seanime's Extensions page. |
| **Discord** | – | Install the [YomiCord](https://github.com/HTSpider/YomiCord) Vencord plugin. It finds the app by itself. |
| **Kotatsu** | – | [Kotatsu](https://github.com/HTSpider/Kotatsu) finds the app by itself while both are open. |

To use this app's card design, run `.venv\Scripts\python miner\tools\apply_card_layout.py --apply` with Anki open.
It updates the note type chosen in Settings, and saves the old design in `user-data` first.

## Anki in the background

AnkiConnect is part of Anki, so cards can only be checked and added while Anki is running. Two switches in
**Settings** take care of that:

- **Open Anki with this app** opens it minimised if it isn't already running.
- **Start Anki with Windows** adds a shortcut to Windows' Startup folder, so Anki is always there.
  Turn it off to remove the shortcut.

When Anki is closed, the tabs still open instantly and show what they last knew.

## Discord

In Discord, right-click a message with Japanese:

- **Look up with YomiCord** opens a pop-up with the app's breakdown: each word's reading, meaning and whether it's
  already in Anki, with **Add** buttons, and a Grammar tab. Cards made there match the app's other cards.
  If the app is closed, YomiCord's own lookup opens instead, and **Classic view** opens it any time.

The message shows in Lines, with a picture of it for its card. Select part of a message first to
use just that part. Cards from Discord are tagged with who sent the message and the channel, like
`discord::from::Kenta` and `discord::in::雑談`, and show "Kenta · #雑談" on the back. Messages from a DM show only the name.

This needs the app open, and YomiCord built into Vencord. YomiCord's code lives in `Vencord\src\userplugins\yomiCord`.
After changing it, run `pnpm build` in the Vencord folder and restart Discord.

## How to run the New 2DS XL Game Miner

1. Start NTR on the console with BootNTR Selector, then start the game.
2. Open **Anki**.
3. Double-click **Anki Card Miner** on your desktop, or **Start Anki Card Miner.bat** in the app's folder, and choose **Game** in **Lines**. Keep 3DSnickerStream closed, because only one program can receive the video.
4. The small screen at the top left shows the console live, with a label saying when it's connected. When someone is talking in the game, press **Save line** under it.

If 3DSnickerStream is open, the app reads from its window instead. That only works for the top screen, with Layout on **Top only** and Filter on **Sharp**.

To keep it on your taskbar, open the app and right-click its taskbar button, then choose **Pin to taskbar**.

## AYN Thor

The Thor has its own Anki Card Miner app. It sits on the Thor's **bottom screen** and reads the Japanese on the **top screen** as you play, in any game, emulator or Android app. Tap a word to see its meaning, then **Add** to make a card, just like on the PC. Cards get a picture of the top screen, the sentence, its translation, and the game's own sound from when the line appeared.

### Setting it up once

1. On the Thor, switch on USB debugging: **Settings > About**, tap **Build number** 7 times, then **Settings > System > Developer options > USB debugging**.
2. Plug the Thor into this PC and double-click **Set up AYN Thor.bat** in the app's folder. Allow the PC on the Thor if it asks, with **Always allow**. That's the only time it needs the cable: after this, updates reach the Thor over Wi-Fi by themselves.
3. On the PC, open Anki Card Miner's **Settings** and choose **AYN Thor** under **Console**. Keep the Thor and the PC on the same Wi-Fi. The first time, Windows may ask whether to allow the app on your network: choose **Allow**.

### Playing

- Open **Anki Card Miner** on the Thor. It moves itself to the bottom screen.
- New lines show by themselves once they've finished appearing. **Save line** keeps the line in **Lines** on the PC, filed under the game.
- **Tap a word** for its meaning, and **Add** to make a card. **Undo** appears afterwards.
- **Grammar** asks Claude for the line's grammar points, each with **Add**.
- **Fix text** corrects a misread line.
- **Tap the translation** to show it.
- **▢ Reading area:** drag a box around the game's text box, so menus and status bars aren't read. **Whole screen** goes back to reading everything.
- **⚙ Settings:** the game you're playing (it changes on the PC too), and whether new lines are read by themselves. With that off, **Read screen** reads the top screen when you tap it.
- The label at the top left says **PC: game name** when the PC can be reached. Away from home the Thor still reads lines, and **Save line** keeps them on the Thor until it finds your PC again. Word meanings, grammar and adding cards need the PC.
- On the PC, **Save line** and the small live screen use the Thor's top screen.

3DS games in Azahar normally use the Thor's bottom screen for the 3DS's bottom screen. To mine them, try an Azahar layout that puts both 3DS screens on the top screen, so this app can have the bottom one.

### Thor Hub (over Wi-Fi)

Open **Thor Hub** from the Start menu or the desktop (right-click its taskbar button > **Pin to taskbar** to keep it there) for a window that shows the Thor and does things with it over Wi-Fi, no cable:

- **Text to the Thor:** type or paste text and press **Copy to Thor** (Ctrl+Enter), or **Send PC clipboard** for whatever you last copied. Then long-press a text box on the Thor and choose **Paste**. Japanese works. **Type it** types plain English straight into the open text box instead.
- **Screens:** the Thor's **Top**, **Bottom** or **Both** screens play as big as the window, and the mouse and keyboard work on them. The bar above has **Stop**, the volume, **Sound on Thor** or **Sound on PC** with its delay, a screenshot, a recording and full screen. Pictures and recordings go to **Downloads\From Thor**.
- **Files:** browse the Thor, **Send files** or drag files from Explorer onto the window, and **Copy to PC** what you pick.
- **Apps:** wake, lock, home, back, volume and restart. **Install an app** puts any .apk on the Thor, and **Update now** beside Anki Card Miner does what Set up AYN Thor.bat does, without the cable.

The cable is only needed once, for **Set up AYN Thor.bat**. It also switches on the Thor's **Wireless debugging** and lets the Thor app keep it on after a restart. If the Thor asks *Allow wireless debugging on this network?*, tick **Always allow**. From then on, whenever this PC has a newer Thor app, it goes onto the Thor by itself over Wi-Fi while Anki Card Miner is open on the PC (or when Thor Hub connects), with no tap on the Thor. It never updates while Anki Card Miner is on the Thor's screen, because the update would close it: it waits until you put the app away. The hub keeps the battery and connection up to date by itself, and reconnects if the Wi-Fi drops (unless you pressed **Disconnect**). If the Thor ever can't be found, pair it from the hub with a code from **Developer options > Wireless debugging**. That doesn't need the cable either. If the shortcuts go missing, run `.venv\Scripts\python.exe miner\thor_hub.py --shortcuts`. The screens use [scrcpy](https://github.com/Genymobile/scrcpy): `winget install Genymobile.scrcpy`. Copy to Thor needs the Thor's Anki Card Miner app from Dec 2026 or later.

## Physical manga (Book pages)

Read a real manga book in Japanese, and take photos of pages with words you want. Then tap a speech bubble on the photo: it's read, and its words show up like any other line, ready to **Add**. You can mine a page straight after taking the photo, or keep reading and mine all the photos at the end of a chapter.

It works on the PC and in Anki Card Miner on your phone. Each works on its own. Whenever both are open on the same Wi-Fi, they share everything: books, photos, which pages are done, and the bubbles you've read. Bubbles read on the phone also show in the PC's **Lines**.

### Setting up your phone once

1. On the phone, switch on USB debugging: **Settings > About phone**, tap **Build number** 7 times, then **Settings > System > Developer options > USB debugging**.
2. Plug the phone into this PC and double-click **Set up phone.bat** in the app's folder. Allow the PC on the phone if it asks. Run it again any time to update the app.
3. Install AnkiDroid on the phone, open it once and sign in to AnkiWeb, so cards from the phone reach your PC's Anki.

### On the phone

- **New book**, then **Take photo**. The photo opens straight away: tap a speech bubble to read it, or drag a box around it. Go back with **◀** to keep reading, and the page waits as **To mine**.
- **Add photos** adds photos you've already taken with the camera app.
- Two fingers zoom and move the page.
- Each bubble opens with its words, translation and **Grammar**, like a game line. **◀ Page** goes back to the page. Bubbles you've read have a green box.
- **Mark done** when a page is finished. Type the page number in the box at the top. The next photo is numbered after it.
- With the PC open, bubbles are read by the PC's manga reader, which is the best at manga. Without it, the phone reads them itself.

### On the PC

- In **Lines**, choose **Manga** and press **Book pages**. It shows how many pages are still to mine.
- Click a page, then click a speech bubble or drag a box around it. The bubble opens as a line. **Back to page** takes you back.
- **Add photos** adds photos from the PC, if you took them some other way. **◀** and **▶**, or the arrow keys, go through the pages.
- Cards are tagged with the book's name (like `manga::Yotsuba_1`), and the book shows in the **Library**.
- The first time it's used, the manga reader downloads itself (about 450 MB). After that it's ready about 15 seconds after the app opens.

## Using it

- **Save line** reads the current box. It waits until the text has finished appearing.
- **Add next line** adds the next box to the same sentence, for sentences that run over several boxes. Tabs then appear above the sentence. Each **Box** tab shows just that box's picture, sentence, words and translation, and **All** shows everything. A card gets the picture, sentence and translation from its word's own box.
- **The speaker button** in the pop-up plays the word.
- **Glossary** lists names and game words. Add or remove them there and write your own notes, which show in the pop-up.
- **Top / Bottom** chooses which screen to capture.
- **Hover over a word** in the sentence, or a row in the word list, to see the pop-up. **Click** to keep it open, then click elsewhere or press Esc to close it.
- **Add to...** makes one card with the game picture, sentence, translation, reading, meaning and audio if available. Nothing is ever added without pressing this.
- **View in Anki** opens a card that already exists in Anki's browser.
- **Wrong word? Try one of these** lists other possible words. The app remembers what you pick, and the translation uses it.
- **Select letters** in the sentence with the mouse to look up exactly those letters, which helps when a word was split badly.
- **Not in the dictionary:** type your own reading and meaning in the pop-up to make a card anyway.
- **Know** marks a word as known in this app only. It changes nothing in Anki.
- **Mark as name** stops a character or place name being looked up as a dictionary word.
- **Hover to see the translation** shows an English translation of the sentence while the pointer is over it. Machine translation is often wrong on game text.
- **Click the translation** to see how the line is built: each part in the colour of its English. Point at a part to see its pieces: where each comes from, what it adds, and what they make together.
- **Sentence** (next to **Grammar**) builds the line up one piece at a time, with **Add** beside each new word. The card's back then has the
  translation and a short note on what the word is doing in the line. Claude's Opus model does this once per line and it's kept. New lines, and saved
  manga and anime lines, get it by themselves; other saved lines when you click. Turn it off with **Pick the meaning that fits** in Settings.
- **Ask about this line** sends your question to Claude, along with the line and the app's word guesses. Each box has its own conversation.
- **Meanings in the word list** are chosen by Claude to fit this line. When that differs from the usual meaning, **Most common** appears below it. The chosen meaning goes on the card first. AI can be wrong, so check anything that looks odd. Turn this off in **AI settings**, where you can also choose a model.
- **Grammar** (next to **Words** in the middle panel) lists a line's grammar points when you press **Find grammar**. Each shows whether it's in your decks, and **Add to Grammer** makes a card with the box's picture, sentence and translation. **Know** marks a point as known in this app only, and **new** hides anything known or in a deck. Each line is only asked about once.
- **Your card** shows exactly which Anki card an "in deck" label matched. After changing cards in Anki, press **Refresh decks**.
- **Claude: week 12% · session 28%** in the top bar shows how much of your plan's limits are used, including by Claude Code. Hover over it to see when they reset. Checking it sends no message to Claude.
- **AI settings** has two model choices. Questions and meaning checks default to Haiku, which is lightest on your limit. Grammar and **Ask again with a stronger model** default to Claude Code's default model.
- **Menus and other text:** drag a rectangle over the text on the game picture to read it.
- Letters with an **orange outline** are ones the app isn't sure about. **Click one to fix it:** you'll see the game's pixels, suggestions that make real words, and a kana chart. The app learns your choice straight away, and you can undo it.
- **Wrong letter?** in a word's pop-up does the same for mistakes that weren't outlined.
- **Typing a correction:** you can also press **Edit text**, change the text and press **Read this text**. If the number of letters stays the same, the app offers to learn them.
- **Deleting a line:** hover over it in the list on the left and press **×**.
- **Ask Claude about this line** opens a panel on the right. Press Esc or × to close it.

## Anime Miner

### Setting it up once

1. In the app's folder, run `.venv\Scripts\python.exe seanime-plugin\build.py --install`. This puts the **Anki Card Miner** plugin into Seanime. Run it again after changing the plugin.
2. Restart Seanime. Open **Extensions**, find **Anki Card Miner**, and allow what it asks for. It only reads what's playing and talks to this app on your PC.
3. Optional: for automatic Japanese subtitles, make a free account on jimaku.cc, copy your API key from its Account page, and paste it into **Anime settings** in this app.

### Watching

1. Open the app and choose **Anime** in **Lines**. Put it beside Seanime so you can reach its **Save line** button.
2. Play an episode saved on your PC in Seanime's own player.
3. When you hear a line you want, click **Save line** in this app, or the 💾 button in Seanime's top bar. The video keeps playing.
   A message in Seanime and in the app says what was saved.
4. Afterwards, click a saved line in the list on the left. It opens with a picture of the line, with the Japanese
   written on it. **Play line** plays its GIF, from just before it's said to just after, together with the voice. Its words and grammar show the same as a game line.
   **Hover to see the translation** shows the English subtitle, and press **Play line** to hear it again.
5. Cards made from an anime line get that GIF, the show's recording of the line, and the English subtitle as
   the translation. To hear the word's own audio instead, or both, change **Sound on anime cards** in **Settings > Cards**. They're tagged with the show's name, such as `anime::Frieren`.
   HDR episodes are converted to normal colours, so pictures look the way the show does on screen.

### Japanese on hover in Seanime

While an episode plays fullscreen in Seanime, move the pointer onto the middle of the subtitles and they switch to
Japanese. Move it away and your usual track comes back. The control bar
stays hidden while you do. Episodes without a Japanese track inside get the Japanese subtitles the app found,
beside the file or on Jimaku. A click on the subtitles still pauses and plays. If Japanese shows as boxes, set
Seanime's subtitle font as described under "If something's off".

### Where the Japanese comes from

The app looks in this order, as soon as an episode starts:

1. A subtitle file beside the episode whose name starts the same, such as `Episode 01.ja.srt` beside `Episode 01.mkv`.
   A `subs` folder beside the episode works too.
2. A Japanese subtitle track inside the video file.
3. Jimaku, if you've added a key. It uses the anime and episode number Seanime reports.

English comes from a file beside the episode or a track inside it. **Anime settings** shows what was found.
If you add a file after the episode started, press **Look again** beside **Missing subtitles**.

### If something's off

- **Saved lines are a line early or late:** downloaded subtitles are sometimes timed for a different release. Change
  **Subtitle timing** in Anime settings. A positive number means the subtitles show later.
- **"This one is streaming":** only episodes saved on your PC can be mined, because the picture and audio are cut from the file.
- **"Seanime isn't playing anything":** check the plugin is on in Seanime's Extensions page.
- **Japanese subtitles show as boxes in Seanime:** Seanime's player font has no Japanese letters. A Japanese font,
  `Noto Sans JP.otf`, is in Seanime's `assets` folder. In the player, open the settings gear, then **Subtitle Styles**,
  turn it on, and set **Font** to `Noto Sans JP.otf`. This only changes how Seanime shows subtitles. Saving lines works either way.

## Covers for games

Game box art comes from IGDB, which needs a free key from Twitch: make an app at dev.twitch.tv and paste its
client ID and secret into **Settings > Game**. Without a key, games show a plain tile.

Anime covers come from AniList and need no key. Each cover is downloaded once, into `user-data\covers`.

## What it needs

- The console on the same Wi-Fi with NTR running. Its address goes in **Settings > Game**.
- The Anime Miner needs ffmpeg and Seanime 3.2 or newer.
- Jimaku is only asked for subtitles when an episode has none on your PC and you've added a key.
- Anki has to be open with the AnkiConnect add-on, or the app can't check decks or add cards.
- The AI features need Claude Code installed and signed in to your Claude plan, and they share that plan's usage limit. Questions, and each line whose meanings are checked, are sent to Anthropic. Claude gets no tools, so game text can't make it touch your files.
- Adding a card sends that word and its reading to JapanesePod101 to fetch audio.
- Showing a translation or adding a card sends that sentence to Google Translate's free, unofficial address, or MyMemory if Google doesn't answer. Nothing else leaves the PC.
- The app listens on your home network for the Thor and the phone app (ports 8771 and 8772), and only answers devices on it. The Thor only shows its screen to the PC it found.
- Book pages are read on the PC by manga-ocr, which runs on the PC itself. Its model is downloaded once from Hugging Face.

## How the folder is laid out

| Folder | What it holds |
|---|---|
| `user-data` | **Everything that's yours.** This is the folder to keep safe. |
| `miner` | The program itself |
| `seanime-plugin` | The plugin that lets Seanime talk to the app |
| `thor-app` | The AYN Thor app. Its signing key is kept out of git |
| `data` | The dictionary, which can be rebuilt |
| `tests` | Checks that the app still works, with screenshots to test on |

Inside `user-data`:

| File or folder | What it holds |
|---|---|
| `captures` | Game lines from Save line, and anime lines with their pictures, GIFs and audio |
| `backups` | Your daily backups, and `backups\media` with a copy of every anime picture, GIF and audio clip, and `backups\books` with your book photos |
| `font.npz` | The game letters the app has learned |
| `names.json` | Names and game words |
| `choices.json` | Words you picked over the first suggestion |
| `notes.json` | Your glossary notes |
| `chats.json` | Your conversations with Claude |
| `grammar.json` | Grammar points Claude has already found |
| `meanings.json` | Meanings Claude has already chosen |
| `known.json` | Words you marked as known |
| `settings.json` | Your settings, including your Jimaku key |
| `errors.log` | What went wrong and where in the code, newest 500 lines, without card text |
| `subtitles` | Subtitles copied out of episodes or downloaded from Jimaku, so they're only fetched once |
| `library.json`, `covers` | Show and game details and covers, so AniList and IGDB are only asked once |
| `anki-layout-backup-*.json` | Earlier card layouts, saved each time a new one is applied |

## Backups

Each day you open the app, it saves a zip in `user-data\backups` holding your learned letters, names,
notes, word choices, known words, settings and game captures. It keeps the last 7.

Anime pictures, GIFs and audio clips are too big to zip every day, so each one is copied once into
`user-data\backups\media` instead. When you delete a line, its copy goes too. Your photos of book pages are copied
once into `user-data\backups\books` the same way, and their bubbles and page numbers are in the zip.

These are on the same drive as the app, so copy the `user-data` folder elsewhere now and then to protect
against a failed drive.

To restore: close the app, unzip a backup, and copy its files back into `user-data`. Put the contents of its
`captures` folder, and of `backups\media`, into `user-data\captures`. Put the contents of `backups\books` into
`user-data\books\pages`.

## For developers

The code has a local Git history, with personal data left out. To rebuild `.venv`, make a Python 3.13 virtual
environment there and install `requirements.txt`. To restore personal data, use a zip from `user-data\backups`.

The code is in `miner`. `app.py` is the program and `index.html` is its screen. `paths.py` says where
everything lives. `capture.py` finds the dialogue box, `font_match.py` reads the letters, `words.py` splits
the words using `data\jmdict.sqlite`, `anki.py` talks to AnkiConnect, `translate.py` translates sentences,
`subtitles.py` finds and reads anime subtitles, `books.py` keeps book pages, finds speech bubbles and merges changes from the phone, `manga_reader.py` reads bubbles with manga-ocr, `manga_page.py` finds and reads all the speech on a page for Kotatsu (with `windows_text.py`, the text reader built into Windows), `library.py` looks up shows on AniList and games on IGDB, `discord.py` draws Discord messages as card pictures, `seanime.py` talks to the Seanime plugin and cuts pictures,
GIFs and audio with ffmpeg, and `ntr.py` receives the console's video, following the protocol in the
open-source Snickerstream viewer. `fonts` holds Noto Sans JP, under the SIL Open Font License, for the
Japanese written on anime pictures.

The tests are `tests\test_*.py`. Run one with `.venv\Scripts\python.exe tests\test_anime.py`. Set
`PYTHONIOENCODING=utf-8` first, or the Japanese they print can stop them. The `test_step*.py` files are the
early experiments the app grew from.

To rebuild the dictionary, download a `jmdict-eng` zip from the jmdict-simplified project and run
`miner\tools\build_dictionary.py <zip>`, then `miner\tools\build_frequency.py`, which needs the `wordfreq` package.

JMdict is by the Electronic Dictionary Research and Development Group, used under its CC BY-SA licence.
Word frequencies come from wordfreq.
