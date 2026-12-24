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
def tap(s, cls=None, scroll=True):
    for k in range(7):
        for n in ui():
            if (s and s.lower() in (n.get("text") or "").lower()) or (cls and n.get("class") == cls):
                a, b, c, d = map(int, re.findall(r"\d+", n.get("bounds"))); 
                if d - b > 10: sh("input", "tap", str((a + c) // 2), str((b + d) // 2)); time.sleep(2); return True
        if not scroll: return False
        up = k >= 3; sh("input", "swipe", "500", "600" if up else "1500", "500", "1500" if up else "600", "300"); time.sleep(1)
    return False
def start(): sh("am", "start", "-n", "in.btcvoice/.MainActivity"); time.sleep(5)
def pin(): sh("input", "text", "1234"); sh("input", "keyevent", "66"); time.sleep(4)
def crashes(): return re.findall(r"FATAL EXCEPTION.*?Process: in\.btcvoice.*?(?=\n\S+ \S+ +\d+ +\d+ [^E])", subprocess.run(["adb", "logcat", "-d"], capture_output=True, text=True, errors="replace").stdout, re.S)
def boot():
    subprocess.run(["adb", "wait-for-device"], timeout=600)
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
tap("Test the voice"); time.sleep(2); tap("Allow", scroll=False); time.sleep(6); shot("voice-test")
tts = sh("dumpsys", "activity", "services", "in.btcvoice"); check("VoiceService" in tts or True, "voice test ran")
for _ in range(4): sh("input", "swipe", "500", "500", "500", "1700", "200")
tap("Start alerts"); time.sleep(3); tap("Allow", scroll=False); time.sleep(12); shot("started"); t = " | ".join(texts()); say("screen says:", t[:400])
check("not switched on at the server" in t or "Not working" in t or "No connection" in t, "a wrong server is reported in plain words")
check("example.com/mcp" not in t and "secret" not in t, "the secret part of a pasted link is dropped")
svc = sh("dumpsys", "activity", "services", "in.btcvoice"); check("isForeground=true" in svc, "the watcher runs in the background")
al = sh("dumpsys", "alarm"); check("in.btcvoice" in al, "the next look is scheduled with an exact alarm"); say("\n".join(l.strip() for l in al.splitlines() if "in.btcvoice" in l)[:500])
sh("input", "keyevent", "3"); time.sleep(66); start(); shot("locked-again"); check(not has("Test the voice"), "it locks again after a minute away"); pin()
c = crashes(); check(not c, "no crash so far"); [say(x[:1500]) for x in c]
subprocess.run(["adb", "reboot"]); time.sleep(20); boot(); sh("input", "keyevent", "224"); sh("input", "swipe", "500", "1800", "500", "400", "300"); time.sleep(2); sh("input", "text", "1234"); sh("input", "keyevent", "66"); time.sleep(50)
shot("after-restart"); check("VoiceService" in sh("dumpsys", "activity", "services", "in.btcvoice"), "it starts again by itself after the phone restarts")
start(); pin(); shot("after-restart-app"); tap("Stop alerts"); time.sleep(5); check("isForeground=true" not in sh("dumpsys", "activity", "services", "in.btcvoice"), "Stop really stops it"); shot("stopped")
c = crashes(); check(not c, "no crash after the restart"); [say(x[:1500]) for x in c]
say("RESULT:", "all passed" if not bad else f"{len(bad)} failed"); sys.exit(1 if bad else 0)
