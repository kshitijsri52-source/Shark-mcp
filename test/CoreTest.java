package in.btcvoice;
/** Run by the build before the app is made: java in.btcvoice.CoreTest [address key] */
public final class CoreTest {
    static int n; static void ok(boolean b, String w) { if (!b) throw new AssertionError(w); n++; }
    static long ist(int h, int m, int s) { return 1798137000000L + (h * 3600L + m * 60 + s) * 1000; } // 25 Dec 2026, 00:00 IST + h:m:s
    public static void main(String[] a) throws Exception {
        long base = ist(0, 0, 0); ok((base + 19_800_000L) % 86_400_000L == 0, "midnight IST");
        ok(Core.rest(ist(10, 0, 30), true) == 0, "just after a close"); ok(Core.rest(ist(10, 11, 0), true) == 0, "4 minutes before");
        ok(Core.rest(ist(10, 5, 0), true) == 340_000, "rest until 10:10:40"); ok(Core.rest(ist(3, 0, 0), true) == 5 * 3_600_000L, "night");
        ok(Core.rest(ist(3, 0, 0), false) == 0, "night alerts on"); ok(Core.rest(ist(0, 0, 30), true) == 0, "the midnight close is still read"); ok(Core.rest(ist(8, 0, 1), true) == 0, "morning");
        for (long t = base; t < base + 86_400_000L; t += 1000) { long r = Core.rest(t, true); ok(r >= 0 && r <= 8 * 3_600_000L && (Core.rest(t + r, true) == 0 || Core.quietNow(t + r)), "every rest ends awake or in the quiet hours"); long q = t % 900_000L; if (!Core.quietNow(t) && (q >= 645_000L || q <= 100_000L)) ok(r == 0, "always awake around a close"); }
        ok(Core.cleanAddress(" https://My-App.up.railway.app/mcp/SECRET?x=1 ").equals("https://my-app.up.railway.app"), "secret part dropped");
        ok(Core.cleanAddress("http://a.b.c").equals("https://a.b.c"), "always https"); ok(Core.cleanAddress("not an address").isEmpty(), "junk"); ok(Core.cleanAddress("http://localhost").isEmpty(), "local");
        ok(Core.newKey().length() == 64 && !Core.newKey().equals(Core.newKey()), "keys"); ok(!Core.goodKey("short") && !Core.goodKey("has a space in the middle of this long key"), "bad keys");
        Core.Reply r = Core.parse("S\t1000\t990\t48650.0\n5\t900\tREADY\tlong\tGet ready\n6\t950\tENTER\tlong\tEnter"); ok(r.items.size() == 2 && r.price == 48650, "parse");
        ok(Core.toSay(r, 0).kind.equals("ENTER"), "newest only"); ok(Core.toSay(r, 6) == null, "never twice"); r.serverTime = 1300; ok(Core.toSay(r, 0) == null, "never late");
        ok(Core.sign("k".repeat(32), "say", "n", "b").length() == 64, "sign");
        System.out.println("logic checks passed: " + n);
        if (a.length < 2) return;
        String url = Core.cleanAddress(a[0]); Core.Reply x = Core.ask(url, a[1], 0, false); System.out.println("signed answer read, messages " + x.items.size() + (x.items.isEmpty() ? "" : ", newest: " + x.items.get(x.items.size() - 1).text));
        try { Core.ask(url, Core.newKey(), 0, false); throw new AssertionError("a wrong key worked"); } catch (Core.Refused e) { System.out.println("wrong key refused"); }
        if (a.length > 2) try { Core.ask(a[2], a[1], 0, false); throw new AssertionError("a fake server worked"); } catch (Core.Refused e) { System.out.println("fake server ignored: " + e.getMessage()); }
        long t0 = System.currentTimeMillis(); Core.Reply y = Core.ask(url, a[1], x.items.isEmpty() ? 0 : x.items.get(x.items.size() - 1).id, true); System.out.println("waited " + (System.currentTimeMillis() - t0) / 1000 + "s for news, got " + y.items.size());
    }
}
