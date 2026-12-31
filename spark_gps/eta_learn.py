"""Learns how fast you really drive, if you switch it on, so the times fit you and not just the map.

What it keeps is one line per kind of road and time of day: how long the map said, and how long you took, added up. There are no
places, no dates and no list of trips in it, so nobody can read from the file where or when you went. It is one SQLite file on this
computer, made when you switch it on. While it is off nothing is written and the times come from the map alone."""
import math
import os
import sqlite3
import threading
import time
from pathlib import Path

HIGHWAY, MAIN, SIDE, ANY = "Highway", "Main road", "Side street", "Any road"
ROADS = (HIGHWAY, MAIN, SIDE, ANY)                           # ANY: Valhalla and OSRM don't say what kind of road each part is
SLOTS = ("Weekday morning", "Weekday midday", "Weekday evening", "Weekend day", "Night")
TRUST = 600         # seconds of driving that count as much as the guess they correct: about one trip, so one odd trip can't swing the times
FORGET = 36000      # seconds of newer driving on a line after which older driving counts half: ten hours, so a new job or a new car shows within weeks
FASTEST = 70        # meters a second, 157 mph. Faster than that is a GPS mistake, not a drive


def road(kind):
    """OpenStreetMap's kind of street, in three groups."""
    kind = kind.replace("_link", "")
    return HIGHWAY if kind in ("motorway", "trunk") else MAIN if kind in ("primary", "secondary", "tertiary") else SIDE


def slot(when=None):
    """The time of day, by this computer's clock."""
    t = time.localtime(when)
    if not 6 <= t.tm_hour < 19:
        return SLOTS[4]
    return SLOTS[3] if t.tm_wday > 4 else SLOTS[0 if t.tm_hour < 10 else 1 if t.tm_hour < 15 else 2]


class Learner:
    def __init__(self, path=None):
        """path None: only in memory, for the demo and the tests."""
        self.path, self.lock, self.db = Path(path) if path else None, threading.RLock(), None

    def open(self, make=False):
        """The database, or None when there is none yet and nobody asked for one."""
        if self.db is None:
            if self.path:
                if not self.path.exists():
                    if not make:
                        return None
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600))          # only you can read it
            elif not make:
                return None
            db = sqlite3.connect(str(self.path) if self.path else ":memory:", check_same_thread=False, isolation_level=None)
            try:
                db.execute("PRAGMA secure_delete = ON")      # what is cleared is overwritten, not just marked as free
                db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value REAL)")
                db.execute("CREATE TABLE IF NOT EXISTS pace (engine TEXT, road TEXT, slot TEXT, meters REAL, planned REAL, actual REAL, PRIMARY KEY (engine, road, slot))")
            except sqlite3.Error:
                db.close()
                raise
            self.db = db
        return self.db

    def close(self):
        with self.lock:
            if self.db:
                self.db.close()
                self.db = None

    def setting(self, name):
        got = self.db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return got[0] if got else 0

    def put(self, name, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))

    @property
    def on(self):
        with self.lock:
            return bool(self.open() and self.setting("on"))

    def switch(self, on):
        with self.lock:
            if self.open(make=on):
                self.put("on", 1 if on else 0)

    def clear(self):
        with self.lock:
            if self.open():
                self.db.execute("DELETE FROM pace")
                self.put("meters", 0)
                self.db.execute("VACUUM")

    def add(self, engine, spans, when=None):
        """spans: [[road, meters, planned seconds, seconds it took], ...] of a drive. Returns how many counted."""
        good = [(r, float(m), float(p), float(a)) for r, m, p, a in spans
                if r in ROADS and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 < x < 1e7 for x in (m, p, a)) and m / a < FASTEST]
        with self.lock:
            if not self.on:
                return 0
            at = slot(when)
            self.db.execute("BEGIN IMMEDIATE")
            try:
                for r, m, p, a in good:
                    old = self.db.execute("SELECT meters, planned, actual FROM pace WHERE engine = ? AND road = ? AND slot = ?", (engine, r, at)).fetchone() or (0, 0, 0)
                    keep = .5 ** (p / FORGET)
                    self.db.execute("INSERT OR REPLACE INTO pace VALUES (?, ?, ?, ?, ?, ?)", (engine, r, at, *(o * keep + n for o, n in zip(old, (m, p, a)))))
                self.put("meters", self.setting("meters") + sum(g[1] for g in good))
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
        return len(good)

    def rows(self, engine):
        return self.db.execute("SELECT road, slot, meters, planned, actual FROM pace WHERE engine = ?", (engine,)).fetchall()

    def pace(self, engine, when=None):
        """How many times longer than the map says you take on each kind of road at this time of day, or None when nothing is known.

        Little driving gives a careful answer: it leans on that kind of road at other times, that on the other roads, and that
        on the map. Every drive counts in one of the three, never twice."""
        with self.lock:
            rows = self.rows(engine) if self.on else []
        if not rows:
            return None
        at, out = slot(when), {}

        def lean(some, guess):
            return (sum(r[4] for r in some) + TRUST * guess) / (sum(r[3] for r in some) + TRUST)
        for r in ROADS:
            guess = lean([x for x in rows if x[0] != r], 1)
            guess = lean([x for x in rows if x[0] == r and x[1] != at], guess)
            out[r] = lean([x for x in rows if x[0] == r and x[1] == at], guess)
        return out

    def state(self, engine):
        """For the page."""
        with self.lock:
            if not self.open():
                return {"on": False, "meters": 0, "rows": []}
            rows = sorted(self.rows(engine), key=lambda r: (ROADS.index(r[0]), SLOTS.index(r[1])))
            return {"on": self.on, "meters": self.setting("meters"), "rows": [{"road": r, "when": s, "mps": m / a, "longer": a / p - 1} for r, s, m, p, a in rows]}


def demo():
    """Four weeks of made-up drives, added the same way real ones are. They stay in memory."""
    learner = Learner()
    learner.switch(True)
    monday = time.mktime((2024, 1, 1, 0, 0, 0, 0, 0, -1))    # any Monday will do: only the time of day is kept
    slow = {HIGHWAY: (1.5, 1.05, 1.65, 1.1, .97), MAIN: (1.3, 1.15, 1.4, 1.2, 1.02), SIDE: (1.1, 1.05, 1.15, 1.1, 1.0)}
    trip = {HIGHWAY: (6500, 270), MAIN: (3200, 330), SIDE: (700, 110)}          # meters, and seconds by the map
    for n in range(28):
        for i, hour in enumerate((8, 12, 17)) if n % 7 < 5 else ((3, 13),):
            learner.add("builtin", [(r, m, s, s * slow[r][i] * (1 + .12 * math.sin(n * 2.4 + i))) for r, (m, s) in trip.items()], monday + (n * 24 + hour) * 3600)
        if n % 3 == 0:
            learner.add("builtin", [(r, m, s, s * slow[r][4]) for r, (m, s) in trip.items()], monday + (n * 24 + 21) * 3600)
    return learner
