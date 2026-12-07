"""Settings, read from environment variables with sensible defaults."""
import os
from dataclasses import dataclass, field


def load_overrides(path):
    """Settings sent through POST /deploy/env (KEY=value lines) win over .env."""
    try:
        with open(path) as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and key and not key.startswith("#"):
                    os.environ[key] = value
    except OSError:
        pass


def _env(name, default, cast=str):
    value = os.environ.get(name)
    return default if value in (None, "") else cast(value)


@dataclass(frozen=True)
class Config:
    google_api_key: str = ""
    twilio_auth_token: str = ""          # Twilio auth token (signature check)
    deploy_token: str = ""               # secret for POST /deploy; empty = deploys off
    deploy_dir: str = "data/incoming"    # where /deploy drops the bundle for gsp-deploy.path
    textgrid_webhook_secret: str = ""    # TextGrid dashboard Overview > Webhook Secret (signs X-TextGrid-Signature)
    textgrid_auth_token: str = ""        # TextGrid auth token (signature check); empty both = no check, local testing only
    public_base_url: str = ""            # e.g. https://gsp.example.com, used for signature checks behind a proxy
    db_path: str = "gsp.db"
    routes_file: str = "routes.json"
    timezone: str = "America/New_York"
    voice: str = "Polly.Matthew"
    data_voice: str = ""                 # <Say> voice for a changing fact with no recording; empty = main voice
    audio_dir: str = "audio"             # recordings of the changing facts (tools/make_clips.py)
    speech_rate: str = ""                # e.g. "115%" to talk faster (SSML prosody); empty = normal

    # Cache
    cache_minutes: float = 15
    owner_cache_minutes: float = 10
    owner_suffix: str = ""
    max_answer_age_hours: float = 6      # older than this: "no current information"

    # Budget (Compute Routes Pro: 5,000 free per month; small margin kept)
    monthly_budget: int = 4900
    monthly_call_limit: int = 2500       # answered calls per month before the line hangs up at once (0 = none)
    caller_hourly_limit: int = 10        # answered calls per caller per hour (0 = none); the owner is exempt from both
    requests_per_update: int = 4         # locals + express, both directions
    saturday_weight: float = 0.25        # Saturday only gets the hours after sunset

    # Decision rules (minutes)
    default_threshold_min: float = 4     # used until the baseline has enough samples
    problem_delay_min: float = 3         # live minus no-traffic time that counts as a problem
    switch_saving_min: float = 3         # when the locals have a problem, switch only if express saves this much
    clear_delay_min: float = 2           # both sides under this = a "clear road" baseline sample
    tie_min: float = 1
    baseline_min_samples: int = 30
    baseline_margin_min: float = 2
    baseline_max_age_days: int = 7
    baseline_window_days: int = 60

    # Shabbos (sunset Friday to sunset Saturday), Lakewood
    shabbos_lat: float = 40.0821
    shabbos_lon: float = -74.2097

    api_timeout_s: float = 8

    @classmethod
    def from_env(cls):
        load_overrides(os.environ.get("GSP_OVERRIDES_FILE", "data/overrides.env"))
        d = cls()
        return cls(
            google_api_key=_env("GOOGLE_MAPS_API_KEY", d.google_api_key),
            twilio_auth_token=_env("TWILIO_AUTH_TOKEN", d.twilio_auth_token),
            deploy_token=_env("DEPLOY_TOKEN", d.deploy_token),
            textgrid_webhook_secret=_env("TEXTGRID_WEBHOOK_SECRET", d.textgrid_webhook_secret),
            textgrid_auth_token=_env("TEXTGRID_AUTH_TOKEN", d.textgrid_auth_token),
            public_base_url=_env("PUBLIC_BASE_URL", d.public_base_url).rstrip("/"),
            db_path=_env("GSP_DB_PATH", d.db_path),
            routes_file=_env("GSP_ROUTES_FILE", d.routes_file),
            voice=os.environ.get("GSP_VOICE", d.voice),
            data_voice=os.environ.get("GSP_DATA_VOICE", d.data_voice),
            speech_rate=os.environ.get("GSP_SPEECH_RATE", d.speech_rate),
            cache_minutes=_env("GSP_CACHE_MINUTES", d.cache_minutes, float),
            owner_cache_minutes=_env("GSP_OWNER_CACHE_MINUTES", d.owner_cache_minutes, float),
            owner_suffix=_env("GSP_OWNER_SUFFIX", d.owner_suffix),
            monthly_budget=_env("GSP_MONTHLY_BUDGET", d.monthly_budget, int),
            monthly_call_limit=_env("GSP_MONTHLY_CALL_LIMIT", d.monthly_call_limit, int),
            caller_hourly_limit=_env("GSP_CALLER_HOURLY_LIMIT", d.caller_hourly_limit, int),
            default_threshold_min=_env("GSP_DEFAULT_THRESHOLD_MIN", d.default_threshold_min, float),
            problem_delay_min=_env("GSP_PROBLEM_DELAY_MIN", d.problem_delay_min, float),
            switch_saving_min=_env("GSP_SWITCH_SAVING_MIN", d.switch_saving_min, float),
        )
