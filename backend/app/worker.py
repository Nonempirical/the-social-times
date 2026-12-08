"""Background worker: one polite fetch queue shared by all participants.

* A creator is queued as soon as someone subscribes to it (if its cache is stale).
* Profiles are fetched one at a time with a random delay between them
  (with SCRAPER_MODE=apify: up to APIFY_BATCH in one run, without delay).
* After a rate-limit answer from Instagram the whole queue pauses.
* Every minute: re-queue stale creators, generate issues that are due.
"""
import logging
import random
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from . import chat, config, issues, llm, scraper
from .db import ex, parse_dt, q, q1

log = logging.getLogger("worker")


class Worker:
    def __init__(self):
        self.queue: deque[str] = deque()
        self.cv = threading.Condition()
        self.paused_until: datetime | None = None
        self.current: list[str] = []  # being fetched right now
        self.last_fetch_at = 0.0
        self._stop = False
        self.avatar_tried: set[str] = set()
        self.failed_at: dict[str, float] = {}  # private/missing/failed profiles are retried hourly, not every minute

    # ---- queue -----------------------------------------------------------
    def enqueue(self, username: str, force: bool = False, front: bool = False):
        row = q1("SELECT * FROM creators WHERE username=?", (username,))
        if not force and time.time() - self.failed_at.get(username, 0) < 3600:
            return False
        if row is None:
            ex("INSERT INTO creators(username, status) VALUES (?, 'queued')", (username,))
        elif (not force and row["last_fetched_at"] and row["status"] == "ready"
              and (row["source"] == "demo") == (config.SCRAPER_MODE == "demo")):  # refetch after a mode switch
            age = datetime.now(timezone.utc) - parse_dt(row["last_fetched_at"])
            if age < timedelta(hours=config.REFRESH_HOURS):
                return False
        with self.cv:
            if username in self.queue or username in self.current:
                return False
            (self.queue.appendleft if front else self.queue.append)(username)
            if row is None or row["status"] != "ready":
                scraper.mark(username, "queued")
            self.cv.notify()
        return True

    def status(self) -> dict:
        with self.cv:
            return {"queue": list(self.queue), "current": list(self.current),
                    "paused_until": self.paused_until.isoformat() if self.paused_until else None}

    # ---- loops -----------------------------------------------------------
    def start(self):
        # anything left half-done from a previous run
        for r in q("SELECT username FROM creators WHERE status IN ('queued','fetching')"):
            self.enqueue(r["username"], force=True)
        threading.Thread(target=self._fetch_loop, name="fetcher", daemon=True).start()
        threading.Thread(target=self._tick_loop, name="scheduler", daemon=True).start()

    def stop(self):
        self._stop = True
        with self.cv:
            self.cv.notify_all()

    def _fetch_loop(self):
        while not self._stop:
            with self.cv:
                while not self.queue and not self._stop:
                    self.cv.wait(timeout=30)
                if self._stop:
                    return
                if self.paused_until and datetime.now(timezone.utc) < self.paused_until:
                    self.cv.wait(timeout=30)
                    continue
                n = config.APIFY_BATCH if config.SCRAPER_MODE == "apify" else 1
                batch = [self.queue.popleft() for _ in range(min(n, len(self.queue)))]
                self.current = batch
            try:
                self._polite_wait()
                self._fetch_batch(batch)
            except Exception:
                log.exception("fetch failed for %s", ", ".join(batch))
                for username in batch:
                    self.failed_at[username] = time.time()
                    scraper.mark(username, "error", "Unexpected error while fetching. Will retry later.")
            finally:
                with self.cv:
                    self.current = []

    def _polite_wait(self):
        if config.SCRAPER_MODE in ("demo", "apify"):  # Apify spreads the requests itself
            return
        wait = random.uniform(config.FETCH_DELAY_MIN, config.FETCH_DELAY_MAX)
        remaining = self.last_fetch_at + wait - time.time()
        if remaining > 0:
            time.sleep(remaining)

    def _fetch_batch(self, usernames: list[str]):
        for u in usernames:
            scraper.mark(u, "fetching")
        log.info("fetching %s (%s)", ", ".join("@" + u for u in usernames), config.SCRAPER_MODE)
        try:
            results = scraper.fetch_many(usernames)
        except scraper.RateLimited as e:
            self.paused_until = datetime.now(timezone.utc) + timedelta(minutes=config.RATE_LIMIT_PAUSE_MIN)
            log.warning("Rate limit (%s). Pausing queue until %s", e, self.paused_until)
            for u in usernames:
                scraper.mark(u, "queued", "Instagram asked us to slow down. Retrying automatically.")
            with self.cv:
                self.queue.extendleft(reversed(usernames))
            return
        finally:
            self.last_fetch_at = time.time()
        for username in usernames:
            got = results.get(username)
            if isinstance(got, scraper.ProfileUnavailable):
                scraper.mark(username, got.status, str(got))
                self.failed_at[username] = time.time()
                continue
            if got is None:
                raise RuntimeError(f"no result for @{username}")
            full_name, posts, source = got
            new = scraper.store(username, full_name, posts, source)
            unlabelled = [r["shortcode"] for r in q(
                "SELECT p.shortcode FROM posts p LEFT JOIN post_labels l USING(shortcode)"
                " WHERE p.username=? AND (l.shortcode IS NULL OR ((l.source='heuristic' OR l.topics IS NULL) AND ?))",
                (username, int(config.LLM_ENABLED)))]
            llm.label_posts(unlabelled)
            log.info("@%s: %d posts (%d new, %d labelled)", username, len(posts), len(new), len(unlabelled))

    def _backfill_avatar(self):
        """At most one profile picture per minute, and only while nothing else is being fetched."""
        if config.SCRAPER_MODE == "demo" or self.queue or self.current or self.paused_until:
            return
        for r in q("SELECT DISTINCT s.username FROM subscriptions s JOIN creators c USING(username) WHERE c.source='instagram'"):
            u = r["username"]
            if u not in self.avatar_tried and not scraper.has_avatar(u):
                self.avatar_tried.add(u)
                try:
                    scraper.fetch_avatar(u)
                except Exception as e:
                    log.warning("profile picture failed for %s: %s", u, e)
                return

    def _tick_loop(self):
        while not self._stop:
            time.sleep(60)
            try:
                for r in q("SELECT DISTINCT username FROM subscriptions"):
                    self.enqueue(r["username"])
                self._backfill_avatar()
                if config.USE_CHAT_API and chat.available() and not self.queue and not self.current:
                    llm.label_posts([r["shortcode"] for r in q(
                        "SELECT p.shortcode FROM posts p JOIN post_labels l USING(shortcode) JOIN subscriptions s USING(username)"
                        " WHERE (l.source='heuristic' OR l.topics IS NULL) AND p.shortcode NOT LIKE 'demo\\_%' ESCAPE '\\'"
                        " GROUP BY p.shortcode ORDER BY l.labelled_at LIMIT 12")])
                if config.AUTO_ISSUE:
                    for mag_id in issues.due_magazines():
                        log.info("auto-generating issue for magazine %s", mag_id)
                        issues.generate_issue(mag_id, trigger="scheduled")
            except Exception:
                log.exception("scheduler tick failed")


worker = Worker()
