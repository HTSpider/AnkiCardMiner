# Thor volume

One volume slider in Cocoon's look, instead of Android's panel. The home page and games each keep their own volume.

Put it on the Thor over adb (`ThorVolume.apk`, built by `build.cmd`):

    adb install -r ThorVolume.apk
    adb shell appops set app.ankicardminer.thor.volume GET_USAGE_STATS allow
    adb shell pm clear-permission-flags app.ankicardminer.thor.volume android.permission.POST_NOTIFICATIONS review-required

Then add `app.ankicardminer.thor.volume/.VolumeService` to the list in `settings get secure enabled_accessibility_services`
(separated by `:`, keeping what is already there) with `settings put secure enabled_accessibility_services <list>`.

Undo: `adb uninstall app.ankicardminer.thor.volume`. Android's own panel is back at once. The bottom screen's own volume stays where the slider left it: `adb shell settings put system
secondary_screen_volume_level 13` puts it back as it was.

AYN gives apps on the bottom screen a volume of their own (`secondary_screen_volume_level`, 0 to 15), and Android's volume
then does nothing to them. Cocoon is one of them (its number is in `getprop sys.audio.uids`), so the slider keeps both the same.

The font is Nunito (SIL Open Font License), the one Cocoon uses. The colours are from the Iisu interpreted theme.

Each time the Thor starts, it also runs `/data/local/tmp/thorhub/start.sh` once as root, through AYN's own service (the one behind
"Run script as Root"). That is a copy of `1_quicker.sh`, which still works by hand. It opens port 5555 for computers the Thor has
already approved, and swaps in the quicker sound. To stop it: `adb shell rm /data/local/tmp/thorhub/start.sh`. If a run never
finishes, the next start is left alone.
