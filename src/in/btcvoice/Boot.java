package in.btcvoice;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Starts the watcher again after the phone restarts, if it was on. */
public final class Boot extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) {
        String a = i == null ? null : i.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(a) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(a)) return;
        if (new Vault(c).on()) try { c.startForegroundService(new Intent(c, VoiceService.class)); } catch (RuntimeException ignored) { }
    }
}
