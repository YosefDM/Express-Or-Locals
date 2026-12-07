"""Locals or express, and the threshold baseline."""
import statistics
from dataclasses import dataclass
from datetime import timedelta


@dataclass
class Decision:
    choice: str              # locals | express
    reason: str              # clear | express_faster | locals_delay | no_gain | both_delay
    minutes: float = 0       # saving or delay, depending on reason


def delays(sample):
    """Minutes of traffic delay (live minus no-traffic) on each side."""
    return ((sample["locals_s"] - sample["locals_static_s"]) / 60,
            (sample["express_s"] - sample["express_static_s"]) / 60)


def express_saving(sample):
    """Minutes express is faster than locals (negative = locals faster)."""
    return (sample["locals_s"] - sample["express_s"]) / 60


def decide(sample, threshold_min, cfg):
    locals_delay, express_delay = delays(sample)
    locals_problem = locals_delay >= cfg.problem_delay_min
    express_problem = express_delay >= cfg.problem_delay_min
    saving = express_saving(sample)

    if not locals_problem:
        if saving > threshold_min:
            return Decision("express", "express_faster", saving)
        return Decision("locals", "clear")
    # Locals have a problem: switch only if the express really saves time.
    if saving >= cfg.switch_saving_min:
        if not express_problem:
            return Decision("express", "locals_delay", locals_delay)
        return Decision("express", "both_delay", saving)
    if not express_problem:
        return Decision("locals", "no_gain", locals_delay)
    if -saving > cfg.tie_min:
        return Decision("locals", "both_delay", -saving)
    return Decision("locals", "both_delay", 0)


def is_clear(sample, cfg):
    locals_delay, express_delay = delays(sample)
    return locals_delay < cfg.clear_delay_min and express_delay < cfg.clear_delay_min


def compute_threshold(samples, cfg):
    """Median express saving on clear-road samples plus a margin; None until there are enough."""
    clear = [express_saving(s) for s in samples if is_clear(s, cfg)]
    if len(clear) < cfg.baseline_min_samples:
        return None, len(clear)
    return max(1.0, statistics.median(clear) + cfg.baseline_margin_min), len(clear)


def threshold_for(direction, store, cfg, now):
    """Stored baseline (recalculated weekly), or the default until enough clear samples exist."""
    stored = store.get_baseline(direction)
    if stored and now - stored["computed_at"] < timedelta(days=cfg.baseline_max_age_days):
        return stored["threshold_min"]
    samples = store.samples_since(direction, now - timedelta(days=cfg.baseline_window_days))
    threshold, count = compute_threshold(samples, cfg)
    if threshold is None:
        return cfg.default_threshold_min
    store.set_baseline(direction, threshold, count, now)
    return threshold
