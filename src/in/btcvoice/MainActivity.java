package in.btcvoice;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

/** One screen, behind the phone's own fingerprint, face or PIN. */
public final class MainActivity extends Activity {
    private static final int UNLOCK = 7;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private Vault vault; private boolean open, asking; private long left;
    private TextView state, lastAlert, keyState; private Button power, battery; private EditText address;

    @Override protected void onCreate(Bundle b) { super.onCreate(b); vault = new Vault(this); setVolumeControlStream(AudioManager.STREAM_ALARM); lockedView(); }

    @Override protected void onStart() {
        super.onStart();
        if (open && SystemClock.elapsedRealtime() - left > 60_000) { open = false; lockedView(); }
        if (!open && !asking) unlock();
        ui.post(tick);
    }

    @Override protected void onStop() { super.onStop(); left = SystemClock.elapsedRealtime(); ui.removeCallbacks(tick); }

    // ---- the lock
    @SuppressWarnings("deprecation") private void unlock() {
        KeyguardManager k = getSystemService(KeyguardManager.class);
        if (!k.isDeviceSecure()) return;                              // the locked screen explains what to do
        Intent i = k.createConfirmDeviceCredentialIntent("BTC Voice", "Unlock to see or change your alerts");
        if (i != null) { asking = true; startActivityForResult(i, UNLOCK); }
    }

    @Override protected void onActivityResult(int code, int result, Intent d) {
        if (code != UNLOCK) return;
        asking = false; left = SystemClock.elapsedRealtime();
        if (result == RESULT_OK) { open = true; mainView(); }
    }

    private void lockedView() {
        LinearLayout v = page(); v.setGravity(Gravity.CENTER);
        boolean secure = getSystemService(KeyguardManager.class).isDeviceSecure();
        text(v, "BTC Voice is locked", 22);
        text(v, secure ? "Voice alerts keep working while it is locked." : "Set a PIN, pattern or fingerprint on this phone first. The app uses it as its lock.", 15);
        button(v, secure ? "Unlock" : "Open phone security settings", x -> { if (getSystemService(KeyguardManager.class).isDeviceSecure()) unlock(); else startActivity(new Intent(Settings.ACTION_SECURITY_SETTINGS)); });
    }

    // ---- the screen
    private void mainView() {
        LinearLayout v = page();
        text(v, "BTC Voice", 24);
        state = text(v, "", 16); lastAlert = text(v, "", 15);
        power = button(v, "", x -> power());
        button(v, "Test the voice", x -> { askNotes(); send(VoiceService.TEST); });
        text(v, "It speaks on the alarm volume. Use the volume keys here to set how loud.", 13);
        Switch q = new Switch(this); q.setText("Silent from 00:00 to 08:00 IST"); q.setTextSize(16); q.setChecked(vault.quiet()); q.setPadding(0, dp(14), 0, dp(14));
        q.setOnCheckedChangeListener((c, on) -> { vault.p.edit().putBoolean("quiet", on).apply(); if (vault.on()) send(VoiceService.WAKE); });
        v.addView(q);
        text(v, "Set up once", 19);
        text(v, "1. Server address (from Railway)", 15);
        address = new EditText(this); address.setSingleLine(); address.setHint("your-server.up.railway.app"); address.setText(vault.address().replace("https://", ""));
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI); v.addView(address);
        text(v, "2. Alert key. Make it here, copy it, and paste it in Railway → Variables as ALERT_KEY.", 15);
        keyState = text(v, "", 14);
        button(v, "Make a new key", x -> { if (vault.key().isEmpty()) makeKey(); else new AlertDialog.Builder(this).setMessage("Replace your key? You must then change ALERT_KEY in Railway too.")
                .setPositiveButton("Replace", (d, w) -> makeKey()).setNegativeButton("Keep it", null).show(); });
        button(v, "Copy the key", x -> copyKey());
        button(v, "Paste a key I already have", x -> pasteKey());
        text(v, "3. Let it run while the phone sleeps", 15);
        battery = button(v, "", x -> battery());
        text(v, "This app only listens to your own alerts. It cannot see your Shark account or place orders. The rule is on trial and can lose money: you decide every trade.", 13);
        ui.post(tick);
    }

    private final Runnable tick = new Runnable() { @Override public void run() {
        ui.removeCallbacks(this);
        if (open && state != null) {
            state.setText(vault.on() ? VoiceService.status : "Stopped"); lastAlert.setText(VoiceService.last.isEmpty() ? "No alert yet" : "Last alert: " + VoiceService.last);
            power.setText(vault.on() ? "Stop alerts" : "Start alerts"); keyState.setText(vault.p.contains("key") ? "Key saved on this phone ✔" : "No key yet");
            battery.setText(getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName()) ? "Allowed to run in the background ✔" : "Allow running in the background");
        }
        ui.postDelayed(this, 2000);
    } };

    private void power() {
        if (vault.on()) { vault.p.edit().putBoolean("on", false).apply(); send(VoiceService.STOP); return; }
        String a = Core.cleanAddress(address.getText().toString());
        if (a.isEmpty()) { say("Enter the server address first."); return; }
        if (!Core.goodKey(vault.key())) { say("Make or paste a key first."); return; }
        vault.p.edit().putString("address", a).putBoolean("on", true).apply(); address.setText(a.replace("https://", ""));
        askNotes(); send(VoiceService.START);
    }

    private void makeKey() { if (vault.setKey(Core.newKey())) { copyKey(); restart(); } else say("The key could not be saved. Try again."); }

    private void copyKey() {
        String k = vault.key(); if (k.isEmpty()) { say("Make a key first."); return; }
        ClipData c = ClipData.newPlainText("", k); PersistableBundle x = new PersistableBundle(); x.putBoolean("android.content.extra.IS_SENSITIVE", true); c.getDescription().setExtras(x);
        ClipboardManager m = getSystemService(ClipboardManager.class); m.setPrimaryClip(c);
        ui.postDelayed(() -> { try { m.clearPrimaryClip(); } catch (RuntimeException ignored) { } }, 300_000);
        say("Copied for 5 minutes. Paste it only in Railway as ALERT_KEY. Never send it to anyone.");
    }

    private void pasteKey() {
        ClipboardManager m = getSystemService(ClipboardManager.class); ClipData c = m.hasPrimaryClip() ? m.getPrimaryClip() : null;
        String k = c == null || c.getItemCount() == 0 || c.getItemAt(0).getText() == null ? "" : c.getItemAt(0).getText().toString().trim();
        if (!Core.goodKey(k)) { say("Copy your key first. It has at least 32 characters and no spaces."); return; }
        if (vault.setKey(k)) { try { m.clearPrimaryClip(); } catch (RuntimeException ignored) { } say("Key saved."); restart(); }
    }

    private void restart() { if (vault.on()) send(VoiceService.START); }

    private void battery() {
        try {
            if (getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())) startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            else startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
        } catch (RuntimeException e) { say("Open Settings → Apps → BTC Voice → Battery → Unrestricted."); }
    }

    private void askNotes() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
    }

    private void send(String action) { try { startForegroundService(new Intent(this, VoiceService.class).setAction(action)); } catch (RuntimeException e) { say("The phone did not let it start. Try again."); } }

    // ---- small builders
    private int dp(int x) { return Math.round(x * getResources().getDisplayMetrics().density); }
    private void say(String s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }

    private LinearLayout page() {
        LinearLayout v = new LinearLayout(this); v.setOrientation(LinearLayout.VERTICAL); v.setPadding(dp(20), dp(28), dp(20), dp(28)); v.setFilterTouchesWhenObscured(true);
        ScrollView s = new ScrollView(this); s.setFillViewport(true); s.setFilterTouchesWhenObscured(true); s.addView(v); s.setFitsSystemWindows(true); setContentView(s); state = null; return v;
    }

    private TextView text(LinearLayout v, String s, int size) { TextView t = new TextView(this); t.setText(s); t.setTextSize(size); t.setPadding(0, dp(size > 18 ? 16 : 6), 0, dp(6)); v.addView(t); return t; }

    private Button button(LinearLayout v, String s, View.OnClickListener c) {
        Button b = new Button(this); b.setText(s); b.setAllCaps(false); b.setTextSize(16); b.setMinHeight(dp(52)); b.setFilterTouchesWhenObscured(true); b.setOnClickListener(c);
        v.addView(b, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)); return b;
    }
}
