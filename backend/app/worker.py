"""Background worker: one fetch queue shared by all participants.

* A creator is queued as soon as someone subscribes to it (if its cache is stale).
* Instaloader: profiles are fetched one at a time with a random delay between them.
  Apify: up to APIFY_BATCH profiles per run and APIFY_PARALLEL runs at once, within the monthly
  limit (APIFY_MONTHLY_POST_LIMIT; results of runs still going are reserved against it).
* New posts are labelled by the AI on a thread of their own, so the next fetch doesn't wait for it.
* After a rate-limit answer the whole queue pauses; when the paid credit is used up, collection
  pauses and issues are printed from the posts already loaded.
* Every minute: re-queue stale creators, generate issues that are due.
* Once a day: back up the database and delete old posts no issue needs any more.
"""
import logging
import random
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from . import chat, config, issues, llm, scraper
from .db import backup, ex, jload, parse_dt, q, q1, tx

log = logging.getLogger("worker")
PAUSED_MSG = "Collection is paused because this month's limit is reached. Already loaded posts are still printed."


class Worker:
    def __init__(self):
        self.queue: deque[str] = deque()
        self.cv = threading.Condition()
        self.paused_until: datetime | None = None
        self.current: set[str] = set()  # being fetched right now, by any fetcher thread
        self.reserved = 0  # billed results the Apify runs still going may use
        self.label_queue: deque[str] = deque()
        self.label_cv = threading.Condition()
        self.labelling: dict[str, int] = {}  # creator -> new posts waiting for the AI
        self.last_fetch_at = 0.0
        self._stop = False
        self.avatar_tried: set[str] = set()
        self.failed_at: dict[str, float] = {}  # private/missing/failed profiles are retried hourly, not every minute
        self.issue_failed_at: dict[int, float] = {}  # magazines whose automatic issue failed: retried hourly
        self.maintained_on = ""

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
            if row is None or row["status"] not in ("ready", "paused"):
                scraper.mark(username, "queued")
            self.cv.notify()
        return True

    def status(self) -> dict:
        with self.cv:
            out = {"queued": len(self.queue), "fetching": len(self.current), "labelling": sum(self.labelling.values()),
                   "paused_until": self.paused_until.isoformat() if self.paused_until else None}
        if config.SCRAPER_MODE == "apify":
            out["apify"] = {"results_this_month": scraper.usage_this_month(),
                            "following_results_this_month": scraper.usage_this_month("following"),
                            "monthly_limit": config.APIFY_MONTHLY_POST_LIMIT or None,
                            "results_type": config.APIFY_RESULTS_TYPE}
        return out

    def _pause(self, minutes: float):
        with self.cv:
            self.paused_until = datetime.now(timezone.utc) + timedelta(minutes=minutes)

    def _requeue(self, usernames: list[str], status: str, msg: str):
        with self.cv:
            for u in reversed(usernames):
                if u not in self.queue:
                    self.queue.appendleft(u)
        for u in usernames:
            scraper.mark(u, status, msg)

    # ---- loops -----------------------------------------------------------
    def start(self):
        # anything left half-done from a previous run
        for r in q("SELECT username FROM creators WHERE status IN ('queued','fetching','paused')"):
            self.enqueue(r["username"], force=True)
        for i in range(config.APIFY_PARALLEL if config.SCRAPER_MODE == "apify" else 1):
            threading.Thread(target=self._fetch_loop, name=f"fetcher-{i + 1}", daemon=True).start()
        threading.Thread(target=self._label_loop, name="labeller", daemon=True).start()
        threading.Thread(target=self._tick_loop, name="scheduler", daemon=True).start()

    def stop(self):
        self._stop = True
        with self.cv:
            self.cv.notify_all()
        with self.label_cv:
            self.label_cv.notify_all()

    def labels_pending(self, usernames) -> int:
        """New posts of these creators the AI still has to label."""
        with self.label_cv:
            return sum(self.labelling.get(u, 0) for u in usernames)

    def _batch_size(self) -> int:
        """Called with self.cv held."""
        if config.SCRAPER_MODE != "apify":
            return 1
        left = scraper.apify_budget_left()
        if left is None:
            return config.APIFY_BATCH
        return min(config.APIFY_BATCH, max(0, left - self.reserved) // scraper.results_per_profile())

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
                self.paused_until = None
                n = self._batch_size()
                cost = 0
                if n == 0 and self.reserved:  # other runs may still come in under the limit: wait for them
                    self.cv.wait(timeout=30)
                    continue
                if n == 0:  # our own monthly limit: try again in an hour (the month may have changed)
                    waiting = list(self.queue)
                else:
                    batch = [self.queue.popleft() for _ in range(min(n, len(self.queue)))]
                    self.current.update(batch)
                    if config.SCRAPER_MODE == "apify":
                        cost = len(batch) * scraper.results_per_profile()
                        self.reserved += cost
            if n == 0:
                log.warning("monthly scraping limit (%s results) reached; collection paused", config.APIFY_MONTHLY_POST_LIMIT)
                for u in waiting:
                    scraper.mark(u, "paused", PAUSED_MSG)
                self._pause(60)
                continue
            try:
                if config.SCRAPER_MODE == "apify":
                    self._fetch_apify(batch)
                else:
                    self._polite_wait()
                    self._fetch_one(batch[0])
            except Exception:
                log.exception("fetch failed for %s", ", ".join(batch))
                for u in batch:
                    self.failed_at[u] = time.time()
                    scraper.mark(u, "error", "Unexpected error while fetching. Will retry later.")
            finally:
                with self.cv:
                    self.current.difference_update(batch)
                    self.reserved -= cost
                    self.cv.notify_all()

    def _polite_wait(self):
        if config.SCRAPER_MODE != "instaloader":
            return
        wait = random.uniform(config.FETCH_DELAY_MIN, config.FETCH_DELAY_MAX)
        remaining = self.last_fetch_at + wait - time.time()
        if remaining > 0:
            time.sleep(remaining)

    def _label_new(self, username: str, n_posts: int, new: list[str]):
        """Hand the creator to the labelling thread; fetching goes on meanwhile."""
        with self.label_cv:
            if username not in self.labelling:
                self.label_queue.append(username)
            self.labelling[username] = max(self.labelling.get(username, 0), len(new), 1)
            self.label_cv.notify()
        log.info("@%s: %d posts (%d new)", username, n_posts, len(new))

    def _label_loop(self):
        while not self._stop:
            with self.label_cv:
                while not self.label_queue and not self._stop:
                    self.label_cv.wait(timeout=30)
                if self._stop:
                    return
                username = self.label_queue.popleft()
            try:
                self._label_creator(username)
            except Exception:
                log.exception("labelling failed for @%s; keywords are used until the next try", username)
            finally:
                with self.label_cv:
                    self.labelling.pop(username, None)

    def _label_creator(self, username: str):
        unlabelled = [r["shortcode"] for r in q(
            "SELECT p.shortcode FROM posts p LEFT JOIN post_labels l USING(shortcode)"
            " WHERE p.username=? AND (l.shortcode IS NULL OR ((l.source='heuristic' OR l.topics IS NULL) AND ?))",
            (username, int(config.LLM_ENABLED)))]
        llm.label_posts(unlabelled)
        log.info("@%s: %d posts labelled", username, len(unlabelled))

    def _fetch_one(self, username: str):
        scraper.mark(username, "fetching")
        log.info("fetching @%s (%s)", username, config.SCRAPER_MODE)
        try:
            full_name, posts, source = scraper.fetch(username)
        except scraper.ProfileUnavailable as e:
            scraper.mark(username, e.status, str(e))
            self.failed_at[username] = time.time()
            return
        except scraper.RateLimited as e:
            self._pause(config.RATE_LIMIT_PAUSE_MIN)
            log.warning("Instagram rate limit (%s). Pausing queue until %s", e, self.paused_until)
            self._requeue([username], "queued", "Instagram asked us to slow down. Retrying automatically.")
            return
        finally:
            self.last_fetch_at = time.time()
        new = scraper.store(username, full_name, posts, source)
        self._label_new(username, len(posts), new)

    def _fetch_apify(self, batch: list[str]):
        """One Apify run for creators loaded before (only newer posts) and one for new creators."""
        rows = {r["username"]: r for r in q(
            f"SELECT * FROM creators WHERE username IN ({','.join('?' * len(batch))})", batch)}
        fresh = [u for u in batch if not (rows.get(u) or {}).get("last_fetched_at") or rows[u]["source"] != "instagram"]
        known = [u for u in batch if u not in fresh]
        for u in batch:
            scraper.mark(u, "fetching")
        groups = [(fresh, None)]
        if known:
            groups.append((known, min(parse_dt(rows[u]["last_fetched_at"]) for u in known) - timedelta(days=1)))
        for users, since in groups:
            if not users:
                continue
            log.info("fetching %d profiles from Apify%s", len(users), f" (posts since {since.date()})" if since else "")
            try:
                results = scraper.apify_fetch_many(users, since)
            except scraper.RateLimited as e:
                log.warning("Apify rate limit (%s); pausing %s min", e, config.RATE_LIMIT_PAUSE_MIN)
                self._pause(config.RATE_LIMIT_PAUSE_MIN)
                self._requeue([u for u in batch if u in users or u in known], "queued", "Retrying automatically.")
                return
            except scraper.CollectionPaused as e:
                log.warning("%s Collection paused for 6 hours.", e)
                self._pause(360)
                self._requeue([u for u in batch if u in users or u in known], "paused", PAUSED_MSG)
                return
            for u in users:
                res = results[u]
                if isinstance(res, scraper.ProfileUnavailable):
                    scraper.mark(u, res.status, str(res))
                    self.failed_at[u] = time.time()
                    continue
                full_name, posts = res
                new = scraper.store(u, full_name, posts, "instagram")
                self._label_new(u, len(posts), new)

    def _backfill_avatar(self):
        """At most one profile picture per minute, and only while nothing else is being fetched."""
        if config.SCRAPER_MODE != "instaloader" or self.queue or self.current or self.paused_until:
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

    def _auto_issues(self):
        for mag_id in issues.due_magazines():
            if time.time() - self.issue_failed_at.get(mag_id, 0) < 3600:
                continue
            log.info("auto-generating issue for magazine %s", mag_id)
            try:
                issues.generate_issue(mag_id, trigger="scheduled")
                self.issue_failed_at.pop(mag_id, None)
            except Exception:
                log.exception("automatic issue failed for magazine %s; retrying in an hour", mag_id)
                self.issue_failed_at[mag_id] = time.time()

    def _tick_loop(self):
        while not self._stop:
            time.sleep(60)
            try:
                for r in q("SELECT DISTINCT username FROM subscriptions"):
                    self.enqueue(r["username"])
                self._backfill_avatar()
                if config.USE_CHAT_API and chat.available() and not self.queue and not self.current and not self.labelling:
                    llm.label_posts([r["shortcode"] for r in q(
                        "SELECT p.shortcode FROM posts p JOIN post_labels l USING(shortcode) JOIN subscriptions s USING(username)"
                        " WHERE (l.source='heuristic' OR l.topics IS NULL) AND p.shortcode NOT LIKE 'demo\\_%' ESCAPE '\\'"
                        " GROUP BY p.shortcode ORDER BY l.labelled_at LIMIT 12")])
                if config.AUTO_ISSUE:
                    self._auto_issues()
            except Exception:
                log.exception("scheduler tick failed")
            today = datetime.now(timezone.utc).date().isoformat()
            if self.maintained_on != today:
                self.maintained_on = today
                for job in (make_backup, cleanup_old_posts):
                    try:
                        job()
                    except Exception:
                        log.exception("nightly %s failed", job.__name__)


# ---- maintenance -------------------------------------------------------------
BACKUP_DIR = config.DATA_DIR / "backups"


def make_backup():
    """Today's copy of the database in DATA_DIR/backups; only the newest BACKUP_KEEP are kept."""
    BACKUP_DIR.mkdir(exist_ok=True)
    dest = BACKUP_DIR / f"social_times-{datetime.now(timezone.utc):%Y%m%d}.db"
    tmp = dest.with_suffix(".tmp")
    backup(tmp)
    tmp.replace(dest)
    for old in sorted(BACKUP_DIR.glob("social_times-*.db"))[:-max(config.BACKUP_KEEP, 1)]:
        old.unlink()
    log.info("database backed up to %s", dest.name)
    return dest


def cleanup_old_posts():
    """Posts (and their pictures) older than 3x MAX_POST_AGE_DAYS that no printed issue shows."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=3 * config.MAX_POST_AGE_DAYS)).isoformat(timespec="seconds")
    keep = set()
    for i in q("SELECT details FROM issues"):
        keep |= {p.get("shortcode") for p in jload(i["details"], {}).get("posts", [])}
    old = [p for p in q("SELECT shortcode, image_file FROM posts WHERE taken_at < ?", (cutoff,)) if p["shortcode"] not in keep]
    for p in old:
        if p["image_file"]:
            (config.MEDIA_DIR / p["image_file"]).unlink(missing_ok=True)
    with tx() as c:
        for p in old:
            for table in ("posts", "post_labels", "relevance"):
                c.execute(f"DELETE FROM {table} WHERE shortcode=?", (p["shortcode"],))
    if old:
        log.info("deleted %d old posts", len(old))


worker = Worker()
