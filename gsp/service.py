"""Cache, budget and refresh. One refresh updates both directions (4 requests).

Run the app as ONE process (threads are fine): the in-flight refresh lock lives in memory.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import days, speech
from .decide import decide, threshold_for
from .routes_api import DIRECTIONS, ROADWAYS, compute_route

log = logging.getLogger("gsp")


def utcnow():
    return datetime.now(timezone.utc)


class Service:
    def __init__(self, cfg, store, routes, fetch=None, now=utcnow):
        self.cfg = cfg
        self.store = store
        self.routes = routes
        self.now = now
        self.fetch = fetch or (lambda route: compute_route(route, cfg.google_api_key, cfg.api_timeout_s))
        self._lock = threading.Lock()
        self._inflight = None

    # Helpers
    def is_owner(self, from_number):
        digits = "".join(ch for ch in (from_number or "") if ch.isdigit())
        return bool(self.cfg.owner_suffix) and digits.endswith(self.cfg.owner_suffix)

    def admit_call(self, from_number):
        """Record an incoming call; False (hang up at once) if it would pass the monthly or per-caller limit."""
        caller = "".join(ch for ch in (from_number or "") if ch.isdigit())
        now = self.now()
        month = self._local_today().strftime("%Y-%m")
        ok = True
        if not self.is_owner(from_number):
            if self.cfg.monthly_call_limit and self.store.answered_calls_in_month(month) >= self.cfg.monthly_call_limit:
                ok = False
            elif (self.cfg.caller_hourly_limit and caller and self.store.answered_calls_from_since(
                    caller, now - timedelta(hours=1)) >= self.cfg.caller_hourly_limit):
                ok = False
        self.store.add_phone_call(now, month, caller, ok)
        return ok

    def calls_this_month(self):
        return self.store.answered_calls_in_month(self._local_today().strftime("%Y-%m"))

    def is_shabbos(self):
        return days.is_shabbos(self.now(), self.cfg)

    def _local_today(self):
        return self.now().astimezone(ZoneInfo(self.cfg.timezone)).date()

    def data_age_min(self):
        """Age of the oldest of the two directions' latest samples; None if a direction has none."""
        stamps = [self.store.latest_sample(d) for d in DIRECTIONS]
        if any(s is None for s in stamps):
            return None
        oldest = min(s["ts"] for s in stamps)
        return (self.now() - oldest).total_seconds() / 60

    def budget_left_today(self):
        today = self._local_today()
        used_before = self.store.calls_between(today.replace(day=1), today - timedelta(days=1)) if today.day > 1 else 0
        used_today = self.store.calls_between(today, today)
        return days.daily_limit(today, used_before, self.cfg) - used_today

    # Refresh
    def start_refresh_if_needed(self, owner=False):
        """Start a background refresh if the data is too old and budget allows. True if one is running."""
        with self._lock:
            if self._inflight and self._inflight.is_alive():
                return True
            age = self.data_age_min()
            limit = self.cfg.owner_cache_minutes if owner else self.cfg.cache_minutes
            if age is not None and age < limit:
                return False
            if self.budget_left_today() < self.cfg.requests_per_update:
                log.warning("daily budget used up; serving saved answer")
                return False
            self.store.record_calls(self.now(), self._local_today(), self.cfg.requests_per_update)
            self._inflight = threading.Thread(target=self._refresh, daemon=True)
            self._inflight.start()
            return True

    def wait_for_refresh(self, timeout):
        t = self._inflight
        if t:
            t.join(timeout)

    def _refresh(self):
        jobs = [(d, r) for d in DIRECTIONS for r in ROADWAYS]
        results = {}
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = {job: pool.submit(self.fetch, self.routes[job[0]][job[1]]) for job in jobs}
            for job, fut in futures.items():
                try:
                    results[job] = fut.result()
                except Exception as e:  # noqa: BLE001 - one bad route must not kill the call
                    log.error("route %s.%s failed: %s", job[0], job[1], e)
        ts = self.now()
        for d in DIRECTIONS:
            if (d, "locals") in results and (d, "express") in results:
                self.store.add_sample(ts, d, results[(d, "locals")], results[(d, "express")])

    # Answer
    def message(self, after_greeting=False):
        return speech.join(self.message_segments(after_greeting))

    def message_segments(self, after_greeting=False):
        """after_greeting: the caller just heard 'checking traffic now', so skip 'Updated just now'."""
        now = self.now()
        parts, ages = [], []
        for d in DIRECTIONS:
            s = self.store.latest_sample(d)
            age = None if s is None else (now - s["ts"]).total_seconds() / 60
            if age is None or age > self.cfg.max_answer_age_hours * 60:
                parts.append((d, None))
                continue
            ages.append(age)
            parts.append((d, decide(s, threshold_for(d, self.store, self.cfg, now), self.cfg)))
        if not ages:
            return speech.message_segments(parts, None, False)
        age = max(ages)
        return speech.message_segments(parts, age, outdated=age > self.cfg.cache_minutes + 5,
                                   show_age=not (after_greeting and age < 1))
