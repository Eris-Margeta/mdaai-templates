#!/usr/bin/env python3
# pxe_http.py: serves preseed files and handles the disk choice question over HTTP during PXE install.
# Started by add-machine for the duration of one install.
# Without it, the controller cannot guide an unattended install or guard non-empty disks.
import json
import os
import re
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RUN, ADDR, PORT = sys.argv[1], sys.argv[2], int(sys.argv[3])
STATE = os.path.join(RUN, "state.json")
ANSWER = os.path.join(RUN, "answer")
LOCK = threading.Lock()
OWN_DISK = b"#!ipxe\necho add-machine: this machine starts from its own disk\nexit 1\n"
ASKED = ("/boot.ipxe", "/disk", "/disks-done", "/answer", "/note", "/installed")


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"mac": "", "disks": [], "notes": []}


def save(s):
    with open(STATE + ".new", "w") as f:
        json.dump(s, f, indent=1)
    os.replace(STATE + ".new", STATE)


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=os.path.join(RUN, "www"), **k)

    def say(self, body):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path not in ASKED:
            return super().do_GET()
        q = {
            k: re.sub(r"[^A-Za-z0-9_.:=,() -]", "", v[0])[:300]
            for k, v in parse_qs(u.query).items()
        }
        with LOCK:
            self.say(self.answer(u.path, q))

    def answer(self, path, q):
        s = load()
        if path == "/answer":
            try:
                with open(ANSWER, "rb") as f:
                    return f.read()
            except FileNotFoundError:
                return b"wait\n"
        if path == "/boot.ipxe":
            if s.get("installed") or (s["mac"] and s["mac"] != q.get("mac")):
                return OWN_DISK
            s.update(mac=q.get("mac", "?"), product=q.get("product", "?"), disks=[], done=False)
            try:
                os.unlink(ANSWER)
            except FileNotFoundError:
                pass
            save(s)
            with open(os.path.join(RUN, "boot.ipxe"), "rb") as f:
                return f.read()
        if path == "/disk":
            s["disks"] = [d for d in s["disks"] if d["name"] != q.get("name")] + [q]
        elif path == "/disks-done":
            s["done"] = True
        elif path == "/installed":
            s["installed"] = q.get("ip", "?")
        s["notes"].append("%s %s %s" % (time.strftime("%H:%M:%S"), path, " ".join(q.values())))
        save(s)
        return b"ok\n"


ThreadingHTTPServer((ADDR, PORT), H).serve_forever()
