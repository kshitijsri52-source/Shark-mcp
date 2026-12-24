package in.btcvoice;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.os.Build;
import android.os.Bundle;
import android.os.IBinder;
import android.os.PowerManager;
import android.speech.tts.TextToSpeech;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** Looks at the server around every 15-minute candle close and speaks what it says. The phone rests in between. */
public final class VoiceService extends Service {
    static final String STOP = "stop", OK = "ok", TEST = "test", START = "start", WAKE = "wake";
    static volatile String status = "Stopped", last = "";

    private final Object bell = new Object();
    private volatile boolean stop, lookNow, greet, running;
    private Vault vault; private NotificationManager notes; private AlarmManager alarms;
    private PowerManager.WakeLock awake, talking;
    private TextToSpeech tts; private boolean ttsReady; private String waitingText; private int waitingTimes;
    private long badSince; private boolean toldBad; private String shown = "";

    @Override public IBinder onBind(Intent i) { return null; }

    @Override public void onCreate() {
        super.onCreate();
        vault = new Vault(this); notes = getSystemService(NotificationManager.class); alarms = getSystemService(AlarmManager.class);
        PowerManager pm = getSystemService(PowerManager.class);
        awake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "btcvoice:look"); awake.setReferenceCounted(false);
        talking = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "btcvoice:talk"); talking.setReferenceCounted(false);
        notes.createNotificationChannel(new NotificationChannel("run", "Running in the background", NotificationManager.IMPORTANCE_LOW));
        NotificationChannel a = new NotificationChannel("alerts", "BTC alerts", NotificationManager.IMPORTANCE_HIGH);
        a.setSound(null, null); a.enableVibration(true); a.setVibrationPattern(new long[]{0, 400, 200, 400}); a.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        notes.createNotificationChannel(a);
        openVoice();
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        String a = i == null || i.getAction() == null ? WAKE : i.getAction();
        front();
        if (a.equals(STOP)) { shut(); return START_NOT_STICKY; }
        if (a.equals(OK)) { hush(); notes.cancel(2); }
        if (a.equals(TEST)) { say("This is BTC Voice. Get ready, long. BTC price 48650. This is only a test.", 1); if (!vault.on()) { stopLater(); return START_NOT_STICKY; } }
        if (!vault.on() || !vault.ready()) { if (!a.equals(TEST)) shut(); return START_NOT_STICKY; }
        if (a.equals(START)) { lookNow = true; greet = true; badSince = 0; toldBad = false; }
        if (!running) { running = true; stop = false; new Thread(this::loop, "btc-voice").start(); }
        synchronized (bell) { bell.notifyAll(); }
        return START_STICKY;
    }

    private void loop() {
        while (!stop) {
            long now = System.currentTimeMillis(), rest = lookNow ? 0 : Core.rest(now, vault.quiet());
            if (rest > 0) {
                wakeAt(now + rest);
                if (badSince == 0) tellStatus("Watching. Next look at " + clock(now + rest));
                if (awake.isHeld()) awake.release();
                nap(rest + 500); continue;
            }
            awake.acquire(600_000);
            boolean hold = !lookNow; lookNow = false;
            try {
                Core.Reply r = Core.ask(vault.address(), vault.key(), vault.p.getLong("last", 0), hold);
                if (stop) break;                       // stopped while waiting: leave the message for the next start
                boolean blind = r.okAt > 0 && r.serverTime - r.okAt > 1500;
                if (blind) trouble("The server cannot read Shark right now."); else good(r);
                handle(r);
                if (hold && r.items.isEmpty() && System.currentTimeMillis() - now < 5_000) nap(5_000);   // server busy: do not hurry it
            } catch (Core.Refused e) { if (stop) break; trouble(e.getMessage()); nap(30_000);
            } catch (IOException | RuntimeException e) { if (stop) break; trouble("No connection to the server (" + e.getClass().getSimpleName() + ")."); nap(8_000); }
        }
        if (awake.isHeld()) awake.release();
        running = false;
    }

    private void handle(Core.Reply r) {
        if (r.items.isEmpty()) return;
        Core.Msg m = Core.toSay(r, vault.p.getLong("last", 0));
        vault.p.edit().putLong("last", r.items.get(r.items.size() - 1).id).apply();
        if (m == null || (vault.quiet() && Core.quietNow(System.currentTimeMillis()))) return;
        last = clock(m.at * 1000) + "  " + m.text;
        String title = m.kind.equals("ENTER") ? "ENTER " + m.side.toUpperCase(Locale.ROOT) : m.kind.equals("READY") ? "Get ready: " + m.side : "Cancelled";
        Notification.Builder b = new Notification.Builder(this, "alerts").setGroup("alert").setSmallIcon(R.drawable.note).setContentTitle("BTC " + title).setContentText(m.text)
                .setStyle(new Notification.BigTextStyle().bigText(m.text)).setContentIntent(open()).setVisibility(Notification.VISIBILITY_PUBLIC)
                .setColor(m.side.equals("short") ? 0xFFDC2626 : m.side.equals("long") ? 0xFF16A34A : 0xFF64748B).setTimeoutAfter(900_000)
                .addAction(new Notification.Action.Builder(null, "OK, stop the voice", tap(OK, 3)).build());
        try { notes.notify(2, b.build()); } catch (RuntimeException ignored) { }
        say(m.text, m.kind.equals("ENTER") ? 3 : m.kind.equals("READY") ? 2 : 1);
    }

    private void good(Core.Reply r) {
        boolean back = toldBad; badSince = 0; toldBad = false;
        tellStatus("Connected. Last look " + clock(System.currentTimeMillis()) + (r.price > 0 ? ", BTC " + Math.round(r.price) : "") + (r.okAt == 0 ? ". The server is starting" : ""));
        if (greet) { greet = false; say("BTC Voice is connected." + (r.price > 0 ? " BTC price " + Math.round(r.price) + "." : "") + " I will speak before every funnel entry.", 1); }
        else if (back && !hushed()) say("BTC Voice is connected again.", 1);
    }

    private void trouble(String why) {
        long now = System.currentTimeMillis(); if (badSince == 0) badSince = now;
        tellStatus("Not working since " + clock(badSince) + ". " + why);
        if (greet) { greet = false; say("BTC Voice could not connect. Please open the app and read the message.", 1); toldBad = true; }
        else if (!toldBad && now - badSince > 25 * 60_000L && !hushed()) { toldBad = true; say("BTC Voice lost the connection. Do not rely on alerts until it is back.", 2); }
    }

    private boolean hushed() { return vault.quiet() && Core.quietNow(System.currentTimeMillis()); }

    private void nap(long ms) { synchronized (bell) { if (stop || lookNow) return; try { bell.wait(ms); } catch (InterruptedException ignored) { } } }

    private void wakeAt(long t) {
        PendingIntent p = tap(WAKE, 1);
        try { alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, t, p); }
        catch (SecurityException e) { alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, t, p); }
    }

    // ---- voice: the phone's own text-to-speech, on the alarm volume, so it is heard in silent mode too
    private synchronized void openVoice() {
        ttsReady = false;
        tts = new TextToSpeech(this, st -> voiceOpened(st == TextToSpeech.SUCCESS));
    }

    private synchronized void voiceOpened(boolean ok) {
        if (!ok || tts == null) { status = "This phone has no voice. Install or update “Speech Services by Google”."; return; }
        tts.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
        if (tts.setLanguage(new Locale("en", "IN")) < TextToSpeech.LANG_AVAILABLE) tts.setLanguage(Locale.US);
        tts.setSpeechRate(0.95f); ttsReady = true;
        if (waitingText != null) { String t = waitingText; waitingText = null; say(t, waitingTimes); }
    }

    private synchronized void say(String text, int times) {
        talking.acquire(120_000);
        if (!ttsReady) { waitingText = text; waitingTimes = times; return; }
        Bundle b = new Bundle(); b.putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, 1f);
        if (tts.speak(text, TextToSpeech.QUEUE_FLUSH, b, "a0") != TextToSpeech.SUCCESS) {   // the voice engine was closed by the phone: open it again
            waitingText = text; waitingTimes = times; try { tts.shutdown(); } catch (RuntimeException ignored) { } openVoice(); return;
        }
        for (int k = 1; k < times; k++) { tts.playSilentUtterance(times > 2 ? 12_000 : 3_000, TextToSpeech.QUEUE_ADD, "p" + k); tts.speak(text, TextToSpeech.QUEUE_ADD, b, "a" + k); }
    }

    private synchronized void hush() { waitingText = null; if (tts != null) tts.stop(); }

    // ---- small helpers
    static String clock(long t) { SimpleDateFormat f = new SimpleDateFormat("HH:mm", Locale.UK); f.setTimeZone(TimeZone.getTimeZone("Asia/Kolkata")); return f.format(new Date(t)); }

    private PendingIntent tap(String action, int code) {
        return PendingIntent.getForegroundService(this, code, new Intent(this, VoiceService.class).setAction(action), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private PendingIntent open() { return PendingIntent.getActivity(this, 9, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT); }

    private Notification runNote() {
        return new Notification.Builder(this, "run").setGroup("run").setSmallIcon(R.drawable.note).setContentTitle("BTC Voice").setContentText(status).setContentIntent(open()).setOngoing(true).setShowWhen(false).build();
    }

    private void tellStatus(String s) { status = s; if (!s.equals(shown) && !stop) { shown = s; try { notes.notify(1, runNote()); } catch (RuntimeException ignored) { } } }

    private void front() {
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, runNote(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE); else startForeground(1, runNote());
    }

    private void stopLater() { new android.os.Handler(getMainLooper()).postDelayed(() -> { if (!vault.on()) shut(); }, 15_000); }

    private void shut() {
        stop = true; hush(); alarms.cancel(tap(WAKE, 1)); status = "Stopped"; synchronized (bell) { bell.notifyAll(); }
        stopForeground(STOP_FOREGROUND_REMOVE); stopSelf();
    }

    @Override public void onDestroy() {
        stop = true; synchronized (bell) { bell.notifyAll(); }
        synchronized (this) { if (tts != null) { tts.stop(); tts.shutdown(); tts = null; } ttsReady = false; }
        if (awake.isHeld()) awake.release(); if (talking.isHeld()) talking.release();
        super.onDestroy();
    }
}
