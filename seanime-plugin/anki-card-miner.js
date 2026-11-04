/// Anki Card Miner bridge for Seanime.
/// Tells the Anki Card Miner app what's playing in Seanime's built-in player and where it's up to,
/// and adds a button to Seanime's top bar that saves the line being spoken.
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
                if (path === "/save") ctx.toast.error("Anki Card Miner isn't open.")
            })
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
