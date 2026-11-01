# Japanese Game Miner

Reads the Japanese text from Koto Battle on your console, shows every word with its reading
and meaning, tells you which words are already in Anki, and adds a card when you press Add.

## How to run it

1. Start NTR on the console with BootNTR Selector, then start the game.
2. Open **Anki**.
3. Double-click **Japanese Game Miner** on your desktop, or **Start Japanese Game Miner.bat** in this folder. Keep 3DSnickerStream closed, because only one program can receive the video.
4. The label next to **Screen** shows when the console is connected. When someone is talking in the game, press **Read Screen**.

If 3DSnickerStream is open, the app reads from its window instead. That only works for the top screen, with Layout on **Top only** and Filter on **Sharp**.

To keep it on your taskbar, open the app and right-click its taskbar button, then choose **Pin to taskbar**.

## Using it

- **Read Screen** reads the current box. It waits until the text has finished appearing.
- **Join next box** adds the next box to the same sentence, for sentences that run over several boxes. Tabs then appear above the sentence. Each **Box** tab shows just that box's picture, sentence, words and translation, and **All** shows everything. A card gets the picture, sentence and translation from its word's own box.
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
- **Show translation** reveals an English translation of the sentence. Machine translation is often wrong on game text.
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
- **Captures:** hover over one in the list on the right and press **×** to delete it.

## What it needs

- The console at 192.168.x.x with NTR running. To change the address, edit `CONSOLE_IP` in `ntr.py`.
- Anki has to be open with the AnkiConnect add-on, or the app can't check decks or add cards.
- The AI features need Claude Code installed and signed in to your Claude plan, and they share that plan's usage limit. Questions, and each line whose meanings are checked, are sent to Anthropic. Claude gets no tools, so game text can't make it touch your files.
- Adding a card sends that word and its reading to JapanesePod101 to fetch audio.
- Showing a translation or adding a card sends that sentence to Google Translate's free, unofficial address, or MyMemory if Google doesn't answer. Nothing else leaves the PC.

## Files you might want

| File or folder | What it holds |
|---|---|
| `font.npz` | The game letters the app has learned |
| `names.json` | Names and game words |
| `choices.json` | Words you picked over the first suggestion |
| `notes.json` | Your glossary notes |
| `chats.json` | Your conversations with Claude |
| `grammar.json` | Grammar points Claude has already found |
| `meanings.json` | Meanings Claude has already chosen |
| `known.json` | Words you marked as known |
| `backups` | Your daily backups |
| `captures` | Pictures and sentences from Read Screen |
| `test_images` | Your screenshots for testing |

## Backups

Each day you open the app, it saves a zip in the `backups` folder holding your learned letters, names,
notes, word choices, known words and captures. It keeps the last 7. These are on the same drive as the
app, so copy one elsewhere to protect against a failed drive.

To restore: close the app, unzip a backup, and copy its files back into this folder. Put the contents of
its `captures` folder into `captures`.

## For developers

The code has a local Git history, with personal data left out. To rebuild `.venv`, make a Python 3.13 virtual
environment there and install `requirements.txt`. To restore personal data, use a zip from `backups`.

Python 3.13, with its packages listed in `requirements.txt` and installed in `.venv`. `app.py` is the
program and `index.html` is its screen. `capture.py` finds the dialogue box, `font_match.py` reads the
letters, `words.py` splits the words using `data/jmdict.sqlite`, `anki.py` talks to AnkiConnect,
`translate.py` translates sentences, and `ntr.py` receives the console's video, following the protocol
in the open-source Snickerstream viewer. The `test_*.py` files are the tests.

To rebuild the dictionary, download a `jmdict-eng` zip from the jmdict-simplified project and run
`build_dictionary.py <zip>`, then `build_frequency.py`, which needs the `wordfreq` package.

JMdict is by the Electronic Dictionary Research and Development Group, used under its CC BY-SA licence.
Word frequencies come from wordfreq.
