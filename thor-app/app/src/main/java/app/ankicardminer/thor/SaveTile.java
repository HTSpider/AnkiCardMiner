package app.ankicardminer.thor;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/** The "Save line" button in Quick Settings: keeps the line on the top screen without showing the app over the game. */
public final class SaveTile extends TileService {
    static volatile String said;  // what the last save did, shown under the button for a few seconds

    @Override
    public void onStartListening() {
        show();
    }

    @Override
    public void onClick() {
        if (CaptureService.instance == null) {
            // Not reading yet: open the app so reading can start (it asks for screen recording the first time).
            startActivityAndCollapse(new Intent(this, LaunchActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return;
        }
        said = "Saving…";
        show();
        startService(new Intent(this, CaptureService.class).setAction(CaptureService.ACTION_SAVE));
    }

    private void show() {
        Tile tile = getQsTile();
        if (tile == null) return;
        tile.setState(CaptureService.instance != null ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        tile.setSubtitle(said);
        tile.updateTile();
    }

    static void refresh(Context context) {
        try {
            requestListeningState(context, new ComponentName(context, SaveTile.class));
        } catch (RuntimeException ignored) {
        }
    }
}
