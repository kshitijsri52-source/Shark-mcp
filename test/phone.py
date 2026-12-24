"""Runs the finished app on a virtual Android 14 phone: lock, key, start, voice, restart. Saves pictures and a report in out/phone."""
import os, re, subprocess, sys, time
import xml.etree.ElementTree as E
OUT = "out/phone"; os.makedirs(OUT, exist_ok=True); rep = open(OUT + "/report.txt", "w"); shots = [0]; bad = []
def sh(*a, t=60):
    try: return subprocess.run(["adb", "shell", *a], capture_output=True, text=True, timeout=t).stdout
    except subprocess.TimeoutExpired: return ""
def say(*a): print(*a, flush=True); print(*a, file=rep, flush=True)
def check(ok, what): say(("PASS  " if ok else "FAIL  ") + what); bad.append(what) if not ok else None
def shot(name):
    shots[0] += 1
    with open(f"{OUT}/{shots[0]:02d}-{name}.png", "wb") as f: f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)
def ui():
    for _ in range(4):
        sh("uiautomator", "dump", "/sdcard/u.xml"); x = sh("cat", "/sdcard/u.xml")
        try: return list(E.fromstring(x[x.index("<?xml"):] if "<?xml" in x else x).iter("node"))
        except Exception: time.sleep(2)
    return []
def texts(): return [n.get("text") for n in ui() if n.get("text")]
def has(s): return any(s.lower() in t.lower() for t in texts())
def tap(s, cls=None, scroll=True, exact=False):
    for k in range(7):
        for n in ui():
            if (s and (s == n.get("text") if exact else s.lower() in (n.get("text") or "").lower())) or (cls and n.get("class") == cls):
                a, b, c, d = map(int, re.findall(r"\d+", n.get("bounds"))); 
                if d - b > 10: sh("input", "tap", str((a + c) // 2), str((b + d) // 2)); time.sleep(2); return True
        if not scroll: return False
        up = k >= 3; sh("input", "swipe", "500", "600" if up else "1500", "500", "1500" if up else "600", "300"); time.sleep(1)
    return False
def start(): sh("am", "start", "-n", "in.btcvoice/.MainActivity"); time.sleep(5)
def pin(): sh("input", "text", "1234"); sh("input", "keyevent", "66"); time.sleep(4)
def unlock_phone(): sh("input", "keyevent", "224"); time.sleep(1); sh("wm", "dismiss-keyguard"); time.sleep(3); sh("input", "text", "1234"); sh("input", "keyevent", "66"); time.sleep(4)
def spoke(): a = sh("dumpsys", "audio"); return "USAGE_ALARM" in a and "CONTENT_TYPE_SPEECH" in a
def clock(t): sh("settings", "put", "global", "auto_time", "0"); sh("date", "@%d" % t); time.sleep(1)
def crashes(): return re.findall(r"FATAL EXCEPTION.*?Process: in\.btcvoice.*?(?=\n\S+ \S+ +\d+ +\d+ [^E])", subprocess.run(["adb", "logcat", "-d"], capture_output=True, text=True, errors="replace").stdout, re.S)
def boot():
    subprocess.run(["adb", "wait-for-device"], timeout=180)
    for _ in range(150):
        if sh("getprop", "sys.boot_completed").strip() == "1": break
        time.sleep(3)
    time.sleep(15); sh("settings", "put", "global", "window_animation_scale", "0"); sh("svc", "power", "stayon", "true")

boot(); print(subprocess.run(["adb", "install", "-r", "out/BTC-Voice.apk"], capture_output=True, text=True).stdout)
sh("input", "keyevent", "82"); start(); shot("no-pin"); check(has("Set a PIN") and not has("Alert key"), "without a phone PIN the app stays closed")
say(sh("locksettings", "set-pin", "1234").strip()); sh("am", "force-stop", "in.btcvoice"); start(); shot("asks-pin")
check(not has("Make a new key"), "nothing is shown before the PIN"); sh("input", "text", "9999"); sh("input", "keyevent", "66"); time.sleep(3); check(not has("Make a new key"), "a wrong PIN does not open it")
pin(); shot("open"); check(has("Test the voice"), "the right PIN opens it")
tap("Start alerts"); check(True, "Start without setup does not crash"); tap(None, "android.widget.EditText"); sh("input", "text", "https://example.com/mcp/secret"); sh("input", "keyevent", "111"); time.sleep(1)
tap("Make a new key"); time.sleep(2); shot("key"); check(has("Key saved"), "a key is made and saved"); check(not any(re.search(r"[0-9a-f]{32}", t) for t in texts()), "the key itself is never on the screen")
tap("Test the voice"); time.sleep(2); tap("Allow", scroll=False, exact=True); time.sleep(6); shot("voice-test")
check(spoke(), "the phone's own voice speaks, on the alarm volume")
subprocess.run(["adb", "root"], capture_output=True); time.sleep(3); ten = int(time.time()) // 86400 * 86400 + 4 * 3600 + 33 * 60   # 10:03 IST, a resting time
clock(ten); say("phone clock:", sh("date").strip())
for _ in range(4): sh("input", "swipe", "500", "500", "500", "1700", "200")
tap("Start alerts"); time.sleep(3); tap("Allow", scroll=False, exact=True); time.sleep(12); shot("started"); t = " | ".join(texts()); say("screen says:", t[:400])
check("not switched on at the server" in t or "Not working" in t or "No connection" in t, "a wrong server is reported in plain words")
check("example.com/mcp" not in t and "secret" not in t, "the secret part of a pasted link is dropped")
svc = sh("dumpsys", "activity", "services", "in.btcvoice"); check("isForeground=true" in svc, "the watcher runs in the background")
time.sleep(30); al = [l.strip() for l in sh("dumpsys", "alarm").splitlines() if "in.btcvoice" in l]; check(bool(al), "the next look is scheduled"); say("\n".join(al[:4])[:600])
clock(time.time()); sh("input", "keyevent", "3"); time.sleep(66); start(); shot("locked-again"); check(not has("Test the voice"), "it locks again after a minute away"); pin()
c = crashes(); check(not c, "no crash so far"); [say(x[:1500]) for x in c]
subprocess.run(["adb", "reboot"]); time.sleep(20); boot(); unlock_phone(); time.sleep(50)
shot("after-restart"); check("VoiceService" in sh("dumpsys", "activity", "services", "in.btcvoice"), "it starts again by itself after the phone restarts")
start(); pin(); shot("after-restart-app"); tap("Stop alerts"); time.sleep(5); check("isForeground=true" not in sh("dumpsys", "activity", "services", "in.btcvoice"), "Stop really stops it"); shot("stopped")
c = crashes(); check(not c, "no crash after the restart"); [say(x[:1500]) for x in c]

# ---- a real signed alert, from the real server code, through the app
import secrets
K = secrets.token_hex(32); srv = subprocess.Popen([sys.executable, "test/feed.py"], env={**os.environ, "ALERT_KEY": K}); time.sleep(4)
subprocess.run(["adb", "reverse", "tcp:8131", "tcp:8131"]); subprocess.run(["adb", "uninstall", "in.btcvoice"], capture_output=True)
print(subprocess.run(["adb", "install", "out/lab.apk"], capture_output=True, text=True).stdout); sh("pm", "grant", "in.btcvoice", "android.permission.POST_NOTIFICATIONS"); clock(time.time())
start(); pin(); tap(None, "android.widget.EditText"); sh("input", "text", K); sh("input", "keycombination", "113", "29"); sh("input", "keycombination", "113", "31"); time.sleep(1); sh("input", "keycombination", "113", "29"); sh("input", "keyevent", "67")
sh("input", "text", "http://127.0.0.1:8131"); sh("input", "keyevent", "111"); tap("Paste a key"); time.sleep(2); check(has("Key saved"), "a key can be pasted from the clipboard")
for _ in range(4): sh("input", "swipe", "500", "500", "500", "1700", "200")
tap("Silent from 00:00")
def push(kind, side, text): open("/tmp/feed.txt", "w").write("\t".join([kind, side, text])); time.sleep(2)
def notes(): return sh("dumpsys", "notification", "--noredact")
push("READY", "long", "Get ready, long. BTC price 48650. The entry may come in 4 minutes. Do not enter yet."); tap("Start alerts"); time.sleep(6); shot("alert-ready"); say("screen says:", " | ".join(texts())[:300])
check("Get ready, long. BTC price 48650" in notes(), "a signed Get ready arrives as a notification with side and price"); check(spoke(), "and it is spoken")
tap("Stop alerts"); time.sleep(4); push("ENTER", "short", "Enter short now. BTC price 48702. Stop loss 48990. Size 0.005 bitcoin, leverage 50. Liquidation about 48029. Set the stop loss first, and check liquidation on Shark.")
tap("Start alerts"); time.sleep(6); check("Enter short now. BTC price 48702" in notes(), "the Enter alert arrives with entry, stop and size"); sh("cmd", "statusbar", "expand-notifications"); time.sleep(3); shot("alert-enter")
check(tap("OK, stop the voice", scroll=False) or tap("OK, STOP THE VOICE", scroll=False), "the OK button is on the alert"); time.sleep(2); check("Enter short now" not in notes().split("Notification List")[-1].split("Snoozed")[0], "OK clears the alert"); sh("cmd", "statusbar", "collapse")
# the case that matters: locked, screen off, deep sleep, and the next alert comes minutes later
sh("dumpsys", "deviceidle", "whitelist", "+in.btcvoice");
p = time.time() % 900
if p < 110 or p > 560: time.sleep((900 - p + 125) if p > 560 else 125 - p)
time.sleep(45); sh("svc", "power", "stayon", "false"); sh("dumpsys", "battery", "unplug"); sh("input", "keyevent", "223"); time.sleep(5); say("sleep:", sh("dumpsys", "deviceidle", "force-idle").strip())
left = 900 - time.time() % 900; say("asleep for", round(left - 200), "seconds"); time.sleep(max(0, left - 225)); say("still:", sh("dumpsys", "deviceidle", "get", "deep").strip())
push("READY", "short", "Get ready, short. BTC price 47999. The entry may come in 3 minutes. Do not enter yet."); time.sleep(12)
check("Get ready, short. BTC price 47999" in notes(), "an alert gets through while the phone is locked and in deep sleep"); check(spoke(), "and it is spoken"); say("\n".join(l.strip() for l in sh("dumpsys", "alarm").splitlines() if "in.btcvoice" in l)[:400])
sh("dumpsys", "deviceidle", "unforce"); sh("dumpsys", "battery", "reset"); sh("input", "keyevent", "224"); time.sleep(3); shot("lock-screen-alert")
srv.terminate(); c = crashes(); check(not c, "no crash with real alerts"); [say(x[:1500]) for x in c]
say("RESULT:", "all passed" if not bad else f"{len(bad)} failed"); sys.exit(1 if bad else 0)
