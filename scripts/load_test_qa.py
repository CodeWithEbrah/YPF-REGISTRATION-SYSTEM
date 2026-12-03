"""Load test for the live Q&A pad: many phones reading the questions at once, some of them typing.

    python scripts/load_test_qa.py https://your-site/qa/<code> --guests 60 --typers 15 --seconds 120

Each simulated phone polls the feed every second the way qa.js does; typers save a draft every 0.3 s and then send it.
Run it against a test pad (it really posts questions), then delete that pad. Standard library only.
"""
import argparse
import json
import secrets
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

stats = {"feed": [], "type": []}
errors = {}
sent_at, seen_at = {}, {}  # question id -> when it was sent / when each phone first saw it
lock = threading.Lock()
stop = time.time()


def call(kind, url, data=None):
    started = time.time()
    try:
        body = urllib.parse.urlencode(data).encode() if data else None
        with urllib.request.urlopen(urllib.request.Request(url, body), timeout=20) as r:
            result = json.loads(r.read())
        with lock:
            stats[kind].append(time.time() - started)
        return result
    except urllib.error.HTTPError as e:
        key = f"{kind} HTTP {e.code}"
    except Exception as e:  # timeouts, dropped connections
        key = f"{kind} {type(e).__name__}"
    with lock:
        errors[key] = errors.get(key, 0) + 1


def reader(feed):
    version = 0
    while time.time() < stop:
        data = call("feed", f"{feed}?since={version}")
        if data:
            version = data["version"]
            now = time.time()
            with lock:
                for e in data["entries"]:
                    if e["status"] == "sent":
                        seen_at.setdefault(e["id"], []).append(now)
        time.sleep(1)


def typer(pad, n):
    token = secrets.token_hex(24)
    time.sleep(n * 0.7)  # don't all start on the same instant
    while time.time() < stop - 15:
        text, draft = f"Load test question {n}: how do young people get involved in policy work?", None
        for i in range(10, len(text) + 1, 6):  # a save about every 0.3 s while typing
            r = call("type", pad + "/type", {"token": token, "id": draft or "", "text": text[:i], "send": "0"})
            draft = r and r.get("id")
            time.sleep(0.3)
        r = call("type", pad + "/type", {"token": token, "id": draft or "", "text": text, "send": "1"})
        if r:
            with lock:
                sent_at[len(sent_at)] = time.time()
        time.sleep(8)


def summary(name, xs):
    if not xs:
        return f"{name}: no successful requests"
    xs = sorted(xs)
    p = lambda q: xs[min(len(xs) - 1, int(q * len(xs)))] * 1000
    return (f"{name}: {len(xs)} ok, median {statistics.median(xs) * 1000:.0f} ms, "
            f"95% under {p(0.95):.0f} ms, slowest {xs[-1] * 1000:.0f} ms")


def main():
    global stop
    ap = argparse.ArgumentParser()
    ap.add_argument("pad_url")
    ap.add_argument("--guests", type=int, default=60)
    ap.add_argument("--typers", type=int, default=15)
    ap.add_argument("--seconds", type=int, default=120)
    a = ap.parse_args()
    pad = a.pad_url.rstrip("/")
    stop = time.time() + a.seconds
    threads = [threading.Thread(target=reader, args=(pad + "/feed",)) for _ in range(a.guests)]
    threads += [threading.Thread(target=typer, args=(pad, n)) for n in range(a.typers)]
    print(f"{a.guests} phones reading, {a.typers} of them also typing, for {a.seconds} s ...")
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(summary("Reading the questions (feed)", stats["feed"]))
    print(summary("Typing / sending (type)", stats["type"]))
    print("Errors:", errors or "none")
    # How long after the first phone saw a question did the last phone see it?
    spreads = [max(v) - min(v) for v in seen_at.values() if len(v) >= a.guests * 0.9]
    if spreads:
        print(f"Questions sent: {len(sent_at)}; every phone had each one within {max(spreads):.1f} s of the first "
              f"(median {statistics.median(spreads):.1f} s)")
    complete = sum(len(v) >= a.guests for v in seen_at.values())
    print(f"Questions seen by all {a.guests} phones: {complete} of {len(seen_at)}")


if __name__ == "__main__":
    main()
