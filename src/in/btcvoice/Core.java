package in.btcvoice;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** Everything that does not need Android: signing, asking the server, and deciding when to look and what to say. */
final class Core {
    static final long QUARTER = 900_000L, BEFORE = 260_000L, AFTER = 105_000L;
    private static final long IST = 19_800_000L, DAY = 86_400_000L, MORNING = 8 * 3_600_000L, MIDNIGHT_GRACE = 120_000L;

    static final class Msg { long id, at; String kind = "", side = "", text = ""; }
    static final class Reply { long serverTime, okAt; double price; final List<Msg> items = new ArrayList<>(); }
    static final class Refused extends IOException { Refused(String m) { super(m); } }

    static boolean quietNow(long now) { long d = (now + IST) % DAY; return d >= MIDNIGHT_GRACE && d < MORNING; }

    /** 0 = look now. Otherwise how long the phone may rest before the next look. */
    static long rest(long now, boolean quietHours) {
        if (quietHours && quietNow(now)) return MORNING - (now + IST) % DAY;
        long p = now % QUARTER;
        return p <= AFTER || p >= QUARTER - BEFORE ? 0 : QUARTER - BEFORE - p;
    }

    /** The one message worth saying: the newest, if it is still fresh. Older ones are out of date by then. */
    static Msg toSay(Reply r, long lastId) {
        if (r.items.isEmpty()) return null;
        Msg m = r.items.get(r.items.size() - 1);
        long age = r.serverTime - m.at;
        return m.id > lastId && age <= (m.kind.equals("READY") ? 180 : 240) ? m : null;
    }

    static String newKey() { byte[] b = new byte[32]; new SecureRandom().nextBytes(b); return hex(b); }

    static boolean goodKey(String k) { return k != null && k.length() >= 32 && k.length() <= 200 && !k.matches(".*\\s.*"); }

    /** Keeps only https://host, so a pasted link with extra parts still works and nothing secret in it is kept. */
    static String cleanAddress(String a) {
        String s = a == null ? "" : a.trim();
        if (s.isEmpty()) return "";
        if (s.startsWith("http://127.0.0.1:")) return s;            // only used by the automatic test
        s = s.replaceFirst("(?i)^https?://", "").replaceFirst("[/?#].*$", "").toLowerCase(java.util.Locale.ROOT);
        return s.matches("[a-z0-9-]+(\\.[a-z0-9-]+)+") ? "https://" + s : "";
    }

    static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte x : b) s.append(String.format("%02x", x)); return s.toString(); }

    static String sign(String key, String... parts) {
        try {
            Mac m = Mac.getInstance("HmacSHA256"); m.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            return hex(m.doFinal(String.join("\n", parts).getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) { throw new IllegalStateException(e); }
    }

    /** One signed question. With hold, the server answers as soon as there is news, or after about 40 seconds. */
    static Reply ask(String address, String key, long after, boolean hold) throws IOException {
        byte[] n = new byte[16]; new SecureRandom().nextBytes(n);
        String nonce = hex(n), when = Long.toString(System.currentTimeMillis() / 1000), a = Long.toString(after);
        HttpURLConnection c = (HttpURLConnection) new URL(address + "/voice").openConnection();
        try {
            c.setConnectTimeout(15_000); c.setReadTimeout(hold ? 60_000 : 20_000);
            c.setInstanceFollowRedirects(false); c.setUseCaches(false);
            c.setRequestProperty("X-Time", when); c.setRequestProperty("X-Nonce", nonce); c.setRequestProperty("X-After", a);
            c.setRequestProperty("X-Sign", sign(key, "ask", when, nonce, a));
            if (hold) c.setRequestProperty("X-Hold", "1");
            int code = c.getResponseCode();
            if (code == 401) throw new Refused("The server refused the key. Check that ALERT_KEY in Railway is the same, and that the phone's date and time are automatic.");
            if (code == 404) throw new Refused("Alerts are not switched on at the server yet. Add ALERT_KEY in Railway.");
            if (code != 200) throw new IOException("Server answered " + code);
            String body = read(c.getInputStream()), sig = c.getHeaderField("X-Sign");
            if (sig == null || !MessageDigest.isEqual(sign(key, "say", nonce, body).getBytes(StandardCharsets.UTF_8), sig.getBytes(StandardCharsets.UTF_8)))
                throw new Refused("The answer was not signed with your key, so it was ignored.");
            return parse(body);
        } finally { c.disconnect(); }
    }

    private static String read(InputStream in) throws IOException {
        ByteArrayOutputStream o = new ByteArrayOutputStream(); byte[] b = new byte[4096]; int k;
        while ((k = in.read(b)) > 0) { o.write(b, 0, k); if (o.size() > 65_536) throw new IOException("Answer too long"); }
        return new String(o.toByteArray(), StandardCharsets.UTF_8);
    }

    static Reply parse(String body) throws IOException {
        try {
            Reply r = new Reply();
            for (String line : body.split("\n")) {
                String[] f = line.split("\t", -1);
                if (f[0].equals("S")) { r.serverTime = Long.parseLong(f[1]); r.okAt = Long.parseLong(f[2]); r.price = Double.parseDouble(f[3]); continue; }
                Msg m = new Msg(); m.id = Long.parseLong(f[0]); m.at = Long.parseLong(f[1]); m.kind = f[2]; m.side = f[3]; m.text = f[4]; r.items.add(m);
            }
            return r;
        } catch (RuntimeException e) { throw new IOException("Could not read the answer"); }
    }
    private Core() { }
}
