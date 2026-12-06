"""Shabbos (sunset Friday to sunset Saturday) and the monthly budget split."""
import calendar as _cal
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from astral import Observer
from astral.sun import sunset


def local_sunset(day, cfg):
    return sunset(Observer(cfg.shabbos_lat, cfg.shabbos_lon), date=day, tzinfo=ZoneInfo(cfg.timezone))


def is_shabbos(now, cfg):
    local = now.astimezone(ZoneInfo(cfg.timezone))
    weekday = local.weekday()            # Monday=0 ... Friday=4, Saturday=5
    if weekday == 4:
        return local >= local_sunset(local.date(), cfg)
    if weekday == 5:
        return local < local_sunset(local.date(), cfg)
    return False


def day_weight(day, cfg):
    return cfg.saturday_weight if day.weekday() == 5 else 1.0


def daily_limit(today, used_before_today, cfg):
    """Today's share of what is left this month. Saturdays get a small share (after sunset only)."""
    last = date(today.year, today.month, _cal.monthrange(today.year, today.month)[1])
    remaining = max(0, cfg.monthly_budget - used_before_today)
    weights, d = 0.0, today
    while d <= last:
        weights += day_weight(d, cfg)
        d += timedelta(days=1)
    return int(remaining * day_weight(today, cfg) / weights)
