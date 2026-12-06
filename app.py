"""Twilio voice webhook. Point the Twilio number's "A call comes in" webhook (POST) at /voice.

Run:  gunicorn -w 1 --threads 8 -b 0.0.0.0:8000 app:app
(one worker only: the refresh lock lives in memory)
"""
import base64
import hashlib
import hmac
import signal
import sys
from collections import deque
import logging
import os
from functools import wraps

from flask import Flask, abort, request, send_from_directory, url_for
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import VoiceResponse

from gsp import speech
from gsp.config import Config
from gsp.routes_api import load_routes
from gsp.service import Service
from gsp.store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class RecentLog(logging.Handler):
    """Keeps the last 300 log lines in memory for GET /debug/log."""
    def __init__(self):
        super().__init__()
        self.lines = deque(maxlen=300)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

    def emit(self, record):
        self.lines.append(self.format(record))


RECENT = RecentLog()
logging.getLogger().addHandler(RECENT)


def textgrid_signature(secret, url, body=b""):
    """X-TextGrid-Signature: base64 HMAC-SHA1 (key = Webhook Secret) of URL + raw body, non-ASCII as \\uXXXX."""
    text = url + body.decode("utf-8", "replace")
    out = []
    for ch in text:
        if ord(ch) < 128:
            out.append(ch)
        else:
            b = ch.encode("utf-16-be")
            out.extend("\\u%02x%02x" % (b[i], b[i + 1]) for i in range(0, len(b), 2))
    mac = hmac.new(secret.encode("utf-8"), "".join(out).encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(mac).decode()


SETTABLE = ("GSP_", "TEXTGRID_", "TWILIO_", "GOOGLE_MAPS_API_KEY", "PUBLIC_BASE_URL")


def create_app(cfg=None, service=None):
    cfg = cfg or Config.from_env()
    if service is None:
        service = Service(cfg, Store(cfg.db_path), load_routes(cfg.routes_file))
    app = Flask(__name__)
    tokens = [t for t in (cfg.textgrid_auth_token, cfg.twilio_auth_token) if t]
    validators = [RequestValidator(t) for t in tokens]
    log = logging.getLogger("gsp")

    def signed(url):
        """True if a TextGrid (Webhook Secret) or Twilio-style (auth token) signature matches."""
        tg = request.headers.get("X-TextGrid-Signature", "")
        if tg and cfg.textgrid_webhook_secret:
            if request.method == "GET":
                expected = textgrid_signature(cfg.textgrid_webhook_secret, url)
            else:
                expected = textgrid_signature(cfg.textgrid_webhook_secret, url, request.get_data(cache=True))
            if hmac.compare_digest(expected, tg):
                return True
        sigs = [v for k, v in request.headers.items() if k.lower().endswith("-signature")]
        return any(val.validate(url, request.form, sig) for val in validators for sig in sigs)

    def twilio_only(view):
        """Only accept webhooks signed by Twilio or TextGrid (same signing method)."""
        @wraps(view)
        def wrapped(*args, **kwargs):
            if validators or cfg.textgrid_webhook_secret:
                url = request.url
                if cfg.public_base_url:
                    url = cfg.public_base_url + request.full_path.rstrip("?")
                if not signed(url):
                    names = [k for k in request.headers.keys() if "signature" in k.lower()]
                    log.warning("rejected unsigned webhook %s (signature headers: %s)", request.path, names or "none")
                    abort(403)
            return view(*args, **kwargs)
        return wrapped

    @app.before_request
    def log_webhook():
        if request.path.startswith("/voice"):
            request.get_data(cache=True)  # keep the raw body for the TextGrid signature
            log.info("webhook %s from %s, headers: %s, form keys: %s", request.path, request.remote_addr,
                     sorted(request.headers.keys()), sorted(request.form.keys()))

    def say_segments(resp, segments):
        """Fixed wording via <Say>; the changing facts play as recordings (audio/), else <Say> in GSP_DATA_VOICE."""
        fixed = []
        for text, is_data in segments + [("", True)]:
            if not is_data:
                fixed.append(text)
                continue
            if fixed:
                say(resp, " ".join(fixed))
                fixed = []
            if not text:
                continue
            name = speech.clip_name(text)
            if cfg.public_base_url and os.path.isfile(os.path.join(cfg.audio_dir, name)):
                resp.play(f"{cfg.public_base_url}/audio/{name}")
            else:
                say(resp, text, cfg.data_voice or None)

    @app.get("/audio/<name>")
    def audio(name):
        return send_from_directory(os.path.abspath(cfg.audio_dir), name, mimetype="audio/mpeg", max_age=86400)

    def say(resp, text, voice=None):
        voice = voice or cfg.voice
        kw = {"voice": voice} if voice else {}
        if cfg.speech_rate:  # SSML <prosody rate="115%">, e.g. faster speech
            resp.say(**kw).prosody(text, rate=cfg.speech_rate)
        else:
            resp.say(text, **kw)

    def twiml(resp):
        return str(resp), 200, {"Content-Type": "application/xml"}

    @app.post("/voice")
    @twilio_only
    def voice():
        resp = VoiceResponse()
        if not service.admit_call(request.form.get("From", "")):
            log.warning("over call limit, hanging up on %s", request.form.get("From", "")[-4:])
            resp.hangup()
            return twiml(resp)
        if service.is_shabbos():
            say(resp, speech.CLOSED)
            resp.hangup()
            return twiml(resp)
        owner = service.is_owner(request.form.get("From", ""))
        if service.start_refresh_if_needed(owner):
            say(resp, speech.GREETING)
            resp.redirect((cfg.public_base_url + "/voice/answer") if cfg.public_base_url else url_for("answer"), method="POST")
        else:
            say_segments(resp, service.message_segments())
            resp.hangup()
        return twiml(resp)

    @app.post("/voice/answer")
    @twilio_only
    def answer():
        service.wait_for_refresh(timeout=cfg.api_timeout_s + 2)
        resp = VoiceResponse()
        say_segments(resp, service.message_segments(after_greeting=True))
        resp.hangup()
        return twiml(resp)

    try:
        with open("VERSION") as f:
            version = f.read().strip()
    except OSError:
        version = "dev"

    @app.get("/health")
    def health():
        return {"ok": True, "version": version, "budget_left_today": service.budget_left_today(), "calls_this_month": service.calls_this_month(), "data_age_min": service.data_age_min()}

    def deployer_only():
        auth = request.headers.get("Authorization", "")
        if not cfg.deploy_token or not hmac.compare_digest(auth, "Bearer " + cfg.deploy_token):
            abort(404)

    @app.post("/deploy")
    def deploy():
        """Receive a code bundle (tar.gz); gsp-deploy.path installs it within seconds."""
        deployer_only()
        data = request.get_data()
        if not data or len(data) > 10_000_000:
            abort(400)
        os.makedirs(cfg.deploy_dir, exist_ok=True)
        tmp = os.path.join(cfg.deploy_dir, ".bundle.tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, os.path.join(cfg.deploy_dir, "bundle.tgz"))
        log.info("deploy bundle received (%d bytes)", len(data))
        return {"ok": True, "bytes": len(data)}, 202

    @app.post("/deploy/env")
    def deploy_env():
        """Set settings (KEY=value lines) without the console, then reload the app."""
        deployer_only()
        path = os.environ.get("GSP_OVERRIDES_FILE", "data/overrides.env")
        current = {}
        try:
            with open(path) as f:
                for line in f:
                    k, sep, v = line.strip().partition("=")
                    if sep:
                        current[k] = v
        except OSError:
            pass
        changed = []
        for line in request.get_data(as_text=True).splitlines():
            k, sep, v = line.strip().partition("=")
            if not sep or not k.startswith(SETTABLE):
                abort(400)
            current[k] = v
            changed.append(k)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.writelines(f"{k}={v}\n" for k, v in current.items())
        os.replace(path + ".tmp", path)
        log.info("settings changed: %s", changed)
        if "gunicorn" in sys.modules:  # gunicorn master reloads the worker with the new settings
            os.kill(os.getppid(), signal.SIGHUP)
        return {"ok": True, "changed": changed}

    @app.get("/debug/log")
    def debug_log():
        deployer_only()
        return "\n".join(RECENT.lines), 200, {"Content-Type": "text/plain"}

    @app.get("/deploy/log")
    def deploy_log():
        deployer_only()
        try:
            with open("/var/log/gsp-deploy.log") as f:
                return f.read()[-20000:], 200, {"Content-Type": "text/plain"}
        except OSError:
            return "no deploy log yet", 200, {"Content-Type": "text/plain"}

    # Optional private add-ons: local/__init__.py with register(app, service, cfg, helpers). local/ is not in git.
    try:
        import local
    except ImportError:
        local = None
    if local is not None and hasattr(local, "register"):
        local.register(app, service, cfg, {"provider_only": twilio_only, "admin_only": deployer_only, "log": log})

    return app


if __name__ == "__main__":
    create_app().run(port=8000)
else:
    app = None
    try:
        app = create_app()
    except (FileNotFoundError, ValueError) as e:  # missing routes.json etc.; tests build their own app
        logging.getLogger("gsp").warning("app not created: %s", e)
