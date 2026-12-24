"""Runs the real alert feed (alerts.py from the main branch) on this computer. New lines in /tmp/feed.txt become alerts."""
import os, sys, threading, time
sys.path.insert(0, "/tmp/server"); import alerts, uvicorn
from starlette.applications import Starlette
from starlette.routing import Route
class App:
    routes = []
    def custom_route(self, path, methods, include_in_schema=True):
        def add(f): self.routes.append(Route(path, f, methods=methods)); return f
        return add
app, feed = App(), alerts.Feed(); alerts.add_route(app, feed, alerts.Guard(os.environ["ALERT_KEY"]))
def watch():
    old = ""
    while True:
        feed.alive(48650.0)
        try: t = open("/tmp/feed.txt").read()
        except OSError: t = ""
        if t and t != old: old = t; feed.add(*t.split("\t"))
        time.sleep(0.5)
threading.Thread(target=watch, daemon=True).start(); uvicorn.run(Starlette(routes=app.routes), host="127.0.0.1", port=8131, log_level="info")
