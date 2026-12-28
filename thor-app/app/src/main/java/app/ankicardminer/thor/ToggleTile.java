package app.ankicardminer.thor;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/**
 * The "Card Miner" button in Quick Settings: shows the app on the bottom screen, or hides it so a game that uses both
 * screens gets its bottom screen back. Hidden, the app keeps reading the top screen, so the line is ready when it's shown.
 */
public final class ToggleTile extends TileService {
    @Override
    public void onStartListening() {
        show();
    }

    @Override
    public void onClick() {
        MainActivity open = MainActivity.onScreen;
        if (open != null) {
            open.runOnUiThread(open::hide);
            Tile tile = getQsTile();
            if (tile != null) {
                tile.setState(Tile.STATE_INACTIVE);
                tile.updateTile();
            }
            return;
        }
        // Opening an app from Quick Settings has to go through Android's own call, which also closes the panel.
        startActivityAndCollapse(new Intent(this, LaunchActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    private void show() {
        Tile tile = getQsTile();
        if (tile == null) return;
        tile.setState(MainActivity.onScreen != null ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        tile.updateTile();
    }

    /** The tile follows the app being shown or hidden by any means (the Hide button, Back, the app icon). */
    static void refresh(Context context) {
        try {
            requestListeningState(context, new ComponentName(context, ToggleTile.class));
        } catch (RuntimeException ignored) {
        }
    }
}
