/// Anki Card Miner bridge for Seanime.
/// Tells the Anki Card Miner app what's playing in Seanime's built-in player and where it's up to,
/// adds a button to Seanime's top bar that saves the line being spoken, and switches the subtitles to Japanese
/// while the pointer is over them.
/// Run `python seanime-plugin/build.py` after changing this file to rebuild the plugin's .json.

function init() {
    $ui.register((ctx) => {
        const APP = "http://127.0.0.1:8770"
        let last = null  // the newest status from the player, with when it was seen

        function current() {
            const info = ctx.videoCore.getCurrentPlaybackInfo()
            if (!last || !info) return null
            const media = info.media || {}
            const title = media.title || {}
            return {
                currentTime: last.currentTime,
                paused: last.paused,
                seenAt: last.seenAt,
                playbackType: info.playbackType,
                path: info.localFile ? info.localFile.path : null,
                mediaId: media.id || null,
                title: title.userPreferred || title.romaji || null,
                episode: info.episode ? info.episode.episodeNumber : null,
            }
        }

        function send(path, onReply) {
            const status = current()
            if (!status) return
            // The app adds the time since this was seen, so allow for the trip.
            status.currentTime += status.paused ? 0 : (Date.now() - status.seenAt) / 1000
            ctx.fetch(APP + path, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(status),
                timeout: 5,
            }).then((response) => {
                if (onReply) onReply(response.json())
            }).catch(() => {
                if (path !== "/save") return
                if (keep(status)) ctx.toast.success("Saved · added when Anki Card Miner opens")
                else ctx.toast.error("Anki Card Miner isn't open.")
            })
        }

        // Anki Card Miner is closed: the line waits in its queue folder and is added when it opens.
        // Only episodes saved on this PC, since the app cuts the line from the file.
        function keep(status) {
            if (!status.path) return false
            try {
                const folder = $os.cacheDir() + "/AnkiCardMiner/queue"
                if (!$os.cacheDir()) return false
                $os.mkdirAll(folder, 493)  // 0755
                const line = Object.assign({}, status, { kind: "seanime", savedAt: Date.now() / 1000 })
                // If the app looks while this is half written, it tries the file again a moment later.
                $os.writeFile(folder + "/" + Date.now() + "_seanime.json", $toBytes(JSON.stringify(line)), 420)  // 0644
                return true
            } catch (problem) {
                console.log("Anki Card Miner: couldn't keep the line", problem)
                return false
            }
        }

        function remember(event) {
            last = { currentTime: event.currentTime, paused: event.paused === true, seenAt: Date.now() }
        }

        ctx.videoCore.addEventListener("video-status", remember)
        ctx.videoCore.addEventListener("video-seeked", remember)
        ctx.videoCore.addEventListener("video-paused", (event) => remember(Object.assign({}, event, { paused: true })))
        ctx.videoCore.addEventListener("video-resumed", (event) => remember(Object.assign({}, event, { paused: false })))
        ctx.videoCore.addEventListener("video-terminated", () => { last = null })

        ctx.setInterval(() => {
            // Asks the player for its exact time, rather than relying on how often it reports.
            if (ctx.videoCore.getCurrentPlaybackInfo()) {
                ctx.videoCore.pullStatus().then((status) => { if (status) remember(status) }).catch(() => {})
            }
            send("/status", (reply) => {
                for (const message of (reply && reply.messages) || []) {
                    if (message.startsWith("Saved")) ctx.toast.success(message)
                    else ctx.toast.warning(message)
                }
            })
        }, 1000)

        // ----- Hover over the subtitles to see them in Japanese -----
        // An invisible box over the subtitle area switches to the Japanese track while the pointer is on it,
        // then back to the track you were watching with. Episodes without a Japanese track inside get the
        // Japanese subtitles the app found, beside the file or on Jimaku.
        const ADDED_LABEL = "Japanese (Anki Card Miner)"
        let tracks = null  // { japanese, english } track numbers for the episode playing
        let chosen = null  // the track picked in the player, put back when the pointer leaves
        let hovering = false
        let fetching = false

        function isJapanese(track) {
            return /^(jpn|ja|jp)$/i.test(track.language || "") || /japan|日本語/i.test(track.name || track.label || "")
        }
        function plain(track) {
            return !/sdh|sign|song|forced|\bcc\b/i.test(track.name || track.label || "")
        }

        function findTracks() {
            const info = ctx.videoCore.getCurrentPlaybackInfo()
            if (!info) return null
            const list = (info.mkvMetadata && info.mkvMetadata.subtitleTracks) || []
            const japanese = list.filter(isJapanese).sort((a, b) => plain(b) - plain(a))[0]
            const english = list.filter((t) => /^(eng|en)$/i.test(t.language || "") && plain(t))[0] || list.filter((t) => !isJapanese(t))[0]
            return { japanese: japanese ? japanese.number : null, english: english ? english.number : null }
        }

        // Adds the app's Japanese subtitles to the player when the file has none, and remembers their track number.
        function addJapaneseFromApp(then) {
            const status = current()
            if (!status || !status.path || fetching) return
            fetching = true
            ctx.fetch(APP + "/japanese", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(status), timeout: 60,
            }).then((response) => {
                const reply = response.json()
                if (!reply || !reply.srt) return
                ctx.videoCore.addExternalSubtitleTrack({ content: reply.srt, label: ADDED_LABEL, language: "jpn", type: "srt" })
                return ctx.videoCore.getTextTracks().then((list) => {
                    const added = (list || []).filter((t) => t.label === ADDED_LABEL)[0]
                    if (added && tracks) tracks.japanese = added.number
                    if (added && hovering) ctx.videoCore.setSubtitleTrack(added.number)
                    if (then) then()
                })
            }).catch(() => {}).then(() => { fetching = false })
        }

        function prepare() {
            tracks = findTracks()
            if (tracks && tracks.japanese === null) addJapaneseFromApp()
            ctx.videoCore.sendGetSubtitleTrack()  // tells us which track is on, through video-subtitle-track
        }

        function showJapanese() {
            hovering = true
            console.log("Anki Card Miner: showing Japanese", tracks ? tracks.japanese : "no tracks yet")
            if (!tracks) prepare()
            if (tracks && tracks.japanese !== null) ctx.videoCore.setSubtitleTrack(tracks.japanese)
        }

        function showChosen() {
            hovering = false
            if (!tracks) return
            const back = chosen !== null && chosen !== tracks.japanese ? chosen : tracks.english
            if (back !== null) ctx.videoCore.setSubtitleTrack(back)
        }

        ctx.videoCore.addEventListener("video-subtitle-track", (event) => {
            if (!hovering) chosen = event.trackNumber
        })
        ctx.videoCore.addEventListener("video-loaded-metadata", () => { tracks = null; chosen = null; prepare() })
        ctx.videoCore.addEventListener("video-terminated", () => { tracks = null; chosen = null })

        // The zone sits in the middle of the subtitle area while an episode plays, made for watching fullscreen.
        // It's outside the player, so moving onto it doesn't bring up the control bar. A click on it still pauses and plays.
        // Seanime only handles page changes once its window is connected, so the zone is made when the player
        // appears, then placed outside it. It's made again if the page reloads.
        let zone = null
        let making = false
        function makeZone() {
            if (making) return
            making = true
            ctx.dom.queryOne('[data-acm="japanese-hover"]').then((existing) => {
                if (existing) {
                    zone = existing
                    return
                }
                return ctx.dom.queryOne("body").then((body) => {
                    if (!body) return
                    return ctx.dom.createElement("div").then((element) => {
                        element.setAttribute("data-acm", "japanese-hover")
                        element.setCssText("position:fixed;left:25%;right:25%;bottom:10%;height:18%;z-index:2147483647;background:transparent;display:block;")
                        element.addEventListener("mouseenter", showJapanese)
                        element.addEventListener("mouseleave", showChosen)
                        element.addEventListener("click", () => {
                            const status = ctx.videoCore.getPlaybackStatus()
                            if (status && status.paused) ctx.videoCore.resume()
                            else ctx.videoCore.pause()
                        })
                        body.append(element)
                        zone = element
                        console.log("Anki Card Miner: Japanese hover is ready")
                    })
                })
            }).catch((error) => console.log("Anki Card Miner: couldn't make the hover zone", error)).then(() => { making = false })
        }
        ctx.dom.observe('[data-vc-element="container"]', (elements) => { if (elements.length) makeZone() })
        ctx.dom.onMainTabReady(() => { zone = null })

        ctx.setInterval(() => {
            if (zone) zone.setStyle("display", ctx.videoCore.getCurrentPlaybackInfo() ? "block" : "none")
        }, 1000)

        // One click saves the line, the same as the app's Save line button.
        const tray = ctx.newTray({
            tooltipText: "Save this line to Anki Card Miner",
            iconUrl: "https://raw.githubusercontent.com/twitter/twemoji/master/assets/72x72/1f4be.png",
            withContent: false,
        })
        tray.onClick(() => {
            if (!current()) {
                ctx.toast.warning("Play an episode in Seanime's player first.")
                return
            }
            send("/save")
        })
    })
}
