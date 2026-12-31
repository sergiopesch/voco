"""security_browser.py trigger SECONDS | fuzz: speaks to VOCO as the Chromium extension's native host does, through
/usr/libexec/voco-browser-host. trigger asks for a dictation into a browser field, answers VOCO's requests as a field
that takes every word, and prints what it was given; fuzz sends what no extension would and prints what came back."""
import json, secrets, struct, subprocess, sys, threading, time

HOST, ORIGIN = "/usr/libexec/voco-browser-host", "chrome-extension://dohnphckdenppjhdafmhefhomomodgcc/"
HELLO = {"protocol": 1, "type": "hello", "client": "chromium", "capabilities": ["plain-text-atomic-v1"]}


def frame(message):
    body = message if isinstance(message, bytes) else json.dumps(message).encode()
    return struct.pack("=I", len(body)) + body


class Host:
    def __init__(self, arguments=(ORIGIN,)):
        self.p = subprocess.Popen([HOST, *arguments], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.frames = []; threading.Thread(target=self.reader, daemon=True).start()
    def reader(self):
        while True:
            head = self.p.stdout.read(4)
            if len(head) < 4: break
            body = self.p.stdout.read(struct.unpack("=I", head)[0])
            try: self.frames.append(json.loads(body))
            except ValueError: self.frames.append({"type": "unreadable", "raw": body[:60].decode("latin1")})
    def send(self, message, raw=False):
        try:
            self.p.stdin.write(message if raw else frame(message)); self.p.stdin.flush(); return True
        except (BrokenPipeError, OSError, ValueError): return False
    def wait_for(self, kind, seconds=3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if any(m.get("type") == kind for m in self.frames): return True
            time.sleep(0.02)
        return False
    def ended(self, seconds=4):
        try: return self.p.wait(seconds)
        except subprocess.TimeoutExpired: return None
    def close(self):
        try: self.p.stdin.close()
        except OSError: pass
        rc = self.ended(3)
        if rc is None: self.p.kill(); rc = "had to be killed"
        return rc, self.p.stderr.read().decode(errors="replace").strip()[:160]


def answer(h, state):
    """Answers each request of VOCO's as a text field that takes every word."""
    while state["seen"] < len(h.frames):
        m = h.frames[state["seen"]]; state["seen"] += 1
        if m.get("type") in ("claim", "append"):
            add = m.get("text", "") if m["type"] == "append" else ""
            state["text"] += add; state["requests"] += 1
            h.send({"protocol": 1, "type": "receipt", "requestId": m["requestId"], "token": m["token"], "documentId": m["documentId"], "sequence": m["sequence"],
                    "expectedCommittedCharacters": m["expectedCommittedCharacters"], "outcome": "applied", "committedCharacters": m["expectedCommittedCharacters"] + len(add)})


def trigger(seconds):
    h = Host(); h.send(HELLO); ready = h.wait_for("ready")
    token, document = secrets.token_hex(24), secrets.token_hex(24); state = {"seen": 0, "text": "", "requests": 0}
    sent = ready and h.send({"protocol": 1, "type": "trigger", "token": token, "documentId": document, "mode": "dictation"})
    end = time.monotonic() + seconds
    while time.monotonic() < end: answer(h, state); time.sleep(0.02)
    h.send({"protocol": 1, "type": "stop", "token": token, "documentId": document})
    end = time.monotonic() + 3
    while time.monotonic() < end: answer(h, state); time.sleep(0.02)
    kinds = [m.get("type") for m in h.frames]
    print(json.dumps({"ready": ready, "trigger_sent": bool(sent), "claimed": "claim" in kinds, "requests": state["requests"], "text": state["text"],
                      "frames": kinds[:40], "host": h.close()}))


def fuzz():
    results = []
    def case(name, arguments=(ORIGIN,), hello=True, then=(), raw=None, linger=1.5):
        began = time.monotonic(); h = Host(arguments); ready = None
        if raw is not None: h.send(raw, raw=True)
        elif hello:
            h.send(HELLO); ready = h.wait_for("ready", 3)
        for message in then: h.send(message, raw=isinstance(message, bytes))
        rc = h.ended(linger); alive = rc is None
        results.append({"case": name, "ready": ready, "host_still_connected": alive, "exit": h.close(), "back": [m.get("type") for m in h.frames][:6], "seconds": round(time.monotonic() - began, 1)})
    good, upper = secrets.token_hex(24), secrets.token_hex(24).upper()
    case("no origin", arguments=(), hello=False)
    case("another extension's origin", arguments=("chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/",), hello=False)
    case("a web page's origin", arguments=("https://dohnphckdenppjhdafmhefhomomodgcc/",), hello=False)
    case("the origin with more after it", arguments=(ORIGIN + "x",), hello=False)
    case("a frame of length zero", raw=struct.pack("=I", 0))
    case("a frame that claims 4 GiB", raw=struct.pack("=I", 0xFFFFFFFF) + b"x" * 64)
    case("a frame of 2 MiB", raw=struct.pack("=I", 2 << 20) + b" " * (2 << 20))
    case("a frame that isn't JSON", raw=frame(b"\xff\xfe not json"))
    case("hello with a field too many", raw=frame({**HELLO, "extra": True}))
    case("hello from another client", raw=frame({**HELLO, "client": "firefox"}))
    case("hello for another protocol", raw=frame({**HELLO, "protocol": 2}))
    case("a trigger before hello", raw=frame({"protocol": 1, "type": "trigger", "token": good, "documentId": good, "mode": "dictation"}))
    case("an unknown message", then=[{"protocol": 1, "type": "paste", "text": "x"}])
    case("a trigger with capitals in its token", then=[{"protocol": 1, "type": "trigger", "token": upper, "documentId": good, "mode": "dictation"}])
    case("a trigger with a short token", then=[{"protocol": 1, "type": "trigger", "token": good[:47], "documentId": good, "mode": "dictation"}])
    case("a trigger for another mode", then=[{"protocol": 1, "type": "trigger", "token": good, "documentId": good, "mode": "command"}])
    case("a receipt nobody asked for", then=[{"protocol": 1, "type": "receipt", "requestId": "1:1", "token": good, "documentId": good, "sequence": 0,
          "expectedCommittedCharacters": 0, "outcome": "applied", "committedCharacters": 0}])
    case("a megabyte of spaces before a message", then=[b"".join([struct.pack("=I", 1000002), b" " * 1000000, b"{}"])])
    case("an invalidate with a long reason", then=[{"protocol": 1, "type": "invalidate", "token": good, "documentId": good, "reason": "r" * 65}])
    case("a stop for a token it never gave", then=[{"protocol": 1, "type": "stop", "token": good, "documentId": good}])
    # One connection at a time: a second one is turned away while the first stays.
    first = Host(); first.send(HELLO); first_ready = first.wait_for("ready"); second = Host(); second.send(HELLO)
    second_ready = second.wait_for("ready", 2); second_rc = second.ended(1.5)
    results.append({"case": "a second extension while one is connected", "first_ready": first_ready, "second_ready": second_ready, "second_exit": second_rc, "first_still_connected": first.ended(0.1) is None})
    second.close(); first.close()
    # Many connections that say nothing: each is dropped after two seconds.
    began = time.monotonic(); silent = [Host() for _ in range(120)]; time.sleep(4)
    gone = sum(h.ended(0.01) is not None for h in silent)
    for h in silent: h.close()
    results.append({"case": "120 connections that say nothing", "dropped_after_4s": gone, "seconds": round(time.monotonic() - began, 1)})
    print(json.dumps(results))


if sys.argv[1] == "trigger": trigger(float(sys.argv[2]))
else: fuzz()
