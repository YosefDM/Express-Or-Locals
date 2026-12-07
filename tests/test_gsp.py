import threading
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import create_app
from gsp import days, speech
from gsp.config import Config
from gsp.decide import compute_threshold, decide
from gsp.routes_api import RouteResult, build_body, decode_polyline
from gsp.service import Service
from gsp.store import Store

NY = ZoneInfo("America/New_York")
CFG = Config(owner_suffix="1234")
ROUTE = {"origin": {"lat": 40.0, "lng": -74.0, "heading": 20}, "destination": {"lat": 40.5, "lng": -74.3},
         "via": [{"lat": 40.2, "lng": -74.1, "heading": 20}]}
ROUTES = {d: {r: ROUTE for r in ("locals", "express")} for d in ("lakewood", "monsey")}


def sample(locals_min, locals_free, express_min, express_free):
    return {"locals_s": locals_min * 60, "locals_static_s": locals_free * 60,
            "express_s": express_min * 60, "express_static_s": express_free * 60}


# Decision table
def test_both_clear_small_saving_goes_locals():
    d = decide(sample(25, 24, 23, 23), 4, CFG)        # express saves 2 < threshold 4
    assert (d.choice, d.reason) == ("locals", "clear")


def test_locals_problem_express_clear_goes_express():
    d = decide(sample(30, 24, 23, 23), 4, CFG)        # locals delay 6 >= 3, express saves 7
    assert (d.choice, d.reason) == ("express", "locals_delay")


def test_locals_clear_but_express_much_faster():
    d = decide(sample(27, 25, 21, 21), 4, CFG)       # locals delay 2 (<3), express saves 6
    assert (d.choice, d.reason) == ("express", "express_faster")


def test_locals_problem_but_express_barely_faster_stays_locals():
    d = decide(sample(28, 24, 26, 26), 4, CFG)       # locals delay 4, express saves only 2 (< 3)
    assert (d.choice, d.reason) == ("locals", "no_gain")
    assert speech.direction_text("lakewood", d) == "To Lakewood: take the locals."


def test_express_problem_locals_clear_goes_locals():
    assert decide(sample(25, 24, 30, 22), 4, CFG).choice == "locals"


def test_both_problem_faster_wins_ties_locals():
    assert decide(sample(40, 24, 30, 22), 4, CFG).choice == "express"
    assert decide(sample(35, 24, 34.5, 22), 4, CFG).choice == "locals"
    d = decide(sample(36, 24, 34, 22), 4, CFG)                      # express saves 2 (< 3): stay, "about the same"
    assert (d.choice, d.minutes) == ("locals", 0) and speech.reason_text(d) == "Both have delays, about the same."
    assert decide(sample(30, 24, 34, 22), 4, CFG).minutes == 4      # locals 4 faster


def test_threshold_needs_30_clear_samples():
    few = [sample(25, 25, 24, 24)] * 29
    assert compute_threshold(few, CFG)[0] is None
    enough = few + [sample(25, 25, 24, 24)]
    assert compute_threshold(enough, CFG)[0] == pytest.approx(3.0)   # median saving 1 + margin 2


# Shabbos and budget
def test_shabbos_window():
    fri = date(2026, 12, 11)
    sunset = days.local_sunset(fri, CFG)
    assert not days.is_shabbos(sunset - timedelta(minutes=1), CFG)
    assert days.is_shabbos(sunset + timedelta(minutes=1), CFG)
    sat_sunset = days.local_sunset(fri + timedelta(days=1), CFG)
    assert days.is_shabbos(sat_sunset - timedelta(minutes=1), CFG)
    assert not days.is_shabbos(sat_sunset + timedelta(minutes=1), CFG)


def test_daily_limit_spreads_month_and_skips_most_of_saturday():
    dec1 = date(2026, 12, 1)    # Tuesday; December 2026 has 4 Saturdays
    weights = 27 + 4 * 0.25
    assert days.daily_limit(dec1, 0, CFG) == int(4900 / weights)
    sat = date(2026, 12, 5)
    assert days.daily_limit(sat, 0, CFG) < days.daily_limit(dec1, 0, CFG) / 3


# Speech
def test_message_text():
    d = decide(sample(30, 24, 23, 23), 4, CFG)
    msg = speech.full_message([("lakewood", d), ("monsey", None)], 3, False)
    assert msg.startswith("Updated 3 minutes ago.")
    assert "To Lakewood: take the express. The locals are about 6 minutes slower than normal." in msg
    assert "To Monsey: no current information." in msg


def test_routes_body_and_polyline():
    body = build_body(ROUTE)
    assert body["routingPreference"] == "TRAFFIC_AWARE"
    assert body["intermediates"][0]["via"] is True
    assert body["origin"]["location"]["heading"] == 20
    assert decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]


# Service + app
class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make_service(tmp_path, clock, fetch=None):
    calls = []

    def default_fetch(route):
        calls.append(route)
        return RouteResult(duration_s=1500, static_s=1440, distance_m=30000, polyline="")
    svc = Service(CFG, Store(str(tmp_path / "t.db")), ROUTES, fetch=fetch or default_fetch, now=clock)
    return svc, calls


TUESDAY_NOON = datetime(2026, 12, 8, 12, 0, tzinfo=NY)


def test_refresh_then_cache(tmp_path):
    clock = Clock(TUESDAY_NOON)
    svc, calls = make_service(tmp_path, clock)
    assert svc.start_refresh_if_needed()
    svc.wait_for_refresh(5)
    assert len(calls) == 4
    clock.t += timedelta(minutes=12)
    assert not svc.start_refresh_if_needed()               # normal caller: 15 min cache
    assert svc.start_refresh_if_needed(owner=True)          # owner: 10 min
    svc.wait_for_refresh(5)
    assert len(calls) == 8
    assert "To Lakewood: take the locals." in svc.message()
    assert svc.message().startswith("Updated just now.")
    assert svc.message(after_greeting=True).startswith("To Lakewood")
    clock.t += timedelta(minutes=3)
    assert svc.message(after_greeting=True).startswith("Updated 3 minutes ago.")  # refresh failed: say how old


def test_owner_suffix():
    svc = Service(CFG, None, ROUTES, fetch=lambda r: None)
    assert svc.is_owner("+1 (845) 555-1234")
    assert not svc.is_owner("+18455551235")


def test_budget_stops_refresh(tmp_path):
    clock = Clock(TUESDAY_NOON)
    svc, calls = make_service(tmp_path, clock)
    left = svc.budget_left_today()
    svc.store.record_calls(clock(), clock().date(), left - 3)
    assert not svc.start_refresh_if_needed()
    assert calls == []


def test_one_refresh_for_simultaneous_calls(tmp_path):
    gate = threading.Event()
    calls = []

    def slow_fetch(route):
        calls.append(route)
        gate.wait(5)
        return RouteResult(1500, 1440, 30000, "")
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON), fetch=slow_fetch)
    assert svc.start_refresh_if_needed()
    assert svc.start_refresh_if_needed()                    # joins the same refresh
    gate.set()
    svc.wait_for_refresh(5)
    assert len(calls) == 4


def test_failed_route_keeps_old_answer(tmp_path):
    clock = Clock(TUESDAY_NOON)
    svc, _ = make_service(tmp_path, clock)
    svc.start_refresh_if_needed()
    svc.wait_for_refresh(5)
    clock.t += timedelta(minutes=40)
    svc.fetch = lambda r: (_ for _ in ()).throw(RuntimeError("down"))
    svc.start_refresh_if_needed()
    svc.wait_for_refresh(5)
    msg = svc.message()
    assert msg.startswith("Updated 40 minutes ago. This information is outdated.")


def test_voice_flow(tmp_path):
    clock = Clock(TUESDAY_NOON)
    svc, _ = make_service(tmp_path, clock)
    client = create_app(CFG, svc).test_client()
    r = client.post("/voice", data={"From": "+18455550000"})
    assert speech.GREETING in r.text and "<Redirect" in r.text
    r = client.post("/voice/answer")
    assert "To Lakewood: take the</Say>" in r.text and ">locals.</Say>" in r.text and "To Monsey" in r.text
    r = client.post("/voice", data={"From": "+18455550000"})   # cached: answer right away
    assert "Updated</Say>" in r.text and ">just now.</Say>" in r.text and "<Redirect" not in r.text


def test_voice_closed_on_shabbos(tmp_path):
    svc, calls = make_service(tmp_path, Clock(datetime(2026, 12, 12, 12, 0, tzinfo=NY)))
    r = create_app(CFG, svc).test_client().post("/voice", data={"From": "+18455551234"})
    assert speech.CLOSED in r.text and calls == []


def test_signature_required_when_token_set(tmp_path):
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON))
    cfg = Config(twilio_auth_token="secret")
    assert create_app(cfg, svc).test_client().post("/voice", data={}).status_code == 403


def test_textgrid_signature_accepted(tmp_path):
    from twilio.request_validator import RequestValidator
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON))
    cfg = Config(textgrid_auth_token="tg", public_base_url="https://gsp.example.com")
    client = create_app(cfg, svc).test_client()
    data = {"From": "+18455550000"}
    sig = RequestValidator("tg").compute_signature("https://gsp.example.com/voice", data)
    assert client.post("/voice", data=data, headers={"X-TextGrid-Signature": sig}).status_code == 200
    assert client.post("/voice", data=data, headers={"X-Twilio-Signature": sig}).status_code == 200
    assert client.post("/voice", data=data, headers={"X-TextGrid-Signature": "bad"}).status_code == 403


def test_default_voice_when_empty(tmp_path):
    svc, _ = make_service(tmp_path, Clock(datetime(2026, 12, 12, 12, 0, tzinfo=NY)))
    r = create_app(Config(voice=""), svc).test_client().post("/voice", data={})
    assert "<Say>" in r.text and "voice=" not in r.text


def test_deploy_endpoint(tmp_path):
    from dataclasses import replace
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON))
    cfg = replace(CFG, deploy_token="s3cret", deploy_dir=str(tmp_path / "in"))
    client = create_app(cfg, svc).test_client()
    assert client.post("/deploy", data=b"x").status_code == 404
    assert client.post("/deploy", data=b"x", headers={"Authorization": "Bearer nope"}).status_code == 404
    r = client.post("/deploy", data=b"bundle", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 202 and (tmp_path / "in" / "bundle.tgz").read_bytes() == b"bundle"
    assert create_app(CFG, svc).test_client().post("/deploy", data=b"x", headers={"Authorization": "Bearer "}).status_code == 404


def test_textgrid_signature_vectors():
    from app import textgrid_signature
    sec = "example-webhook-secret"
    assert textgrid_signature(sec, "https://example.com/webhook?tenant=demo&MessageSid=EXAMPLE_MESSAGE_SID&Digits=001%23") == "LFs56mFCQ6fptbOuh9gycsbDD1E="
    assert textgrid_signature(sec, "https://example.com/webhook?tenant=demo", '{"description":"Café 😀"}'.encode()) == "NPtCw8JeuWuvFKLIxwoxHQmAkV0="


def test_textgrid_webhook_secret_accepted(tmp_path):
    from dataclasses import replace
    from app import textgrid_signature
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON))
    cfg = replace(CFG, textgrid_webhook_secret="whsec", public_base_url="https://gsp.example")
    client = create_app(cfg, svc).test_client()
    body = "CallSid=CA1&From=%2B18455551234&To=%2B17325550000"
    good = textgrid_signature("whsec", "https://gsp.example/voice", body.encode())
    hdr = {"Content-Type": "application/x-www-form-urlencoded"}
    r = client.post("/voice", data=body, headers={**hdr, "X-TextGrid-Signature": good})
    assert r.status_code == 200 and b"https://gsp.example/voice/answer" in r.data
    assert client.post("/voice", data=body, headers={**hdr, "X-TextGrid-Signature": "bad"}).status_code == 403


def test_deploy_env_sets_overrides(tmp_path, monkeypatch):
    from dataclasses import replace
    monkeypatch.setenv("GSP_OVERRIDES_FILE", str(tmp_path / "o.env"))
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON))
    client = create_app(replace(CFG, deploy_token="t"), svc).test_client()
    auth = {"Authorization": "Bearer t"}
    assert client.post("/deploy/env", data="TEXTGRID_WEBHOOK_SECRET=abc", headers=auth).status_code == 200
    assert client.post("/deploy/env", data="PATH=/evil", headers=auth).status_code == 400
    assert (tmp_path / "o.env").read_text() == "TEXTGRID_WEBHOOK_SECRET=abc\n"
    from gsp.config import Config
    monkeypatch.delenv("TEXTGRID_WEBHOOK_SECRET", raising=False)
    assert Config.from_env().textgrid_webhook_secret == "abc"


def test_speech_rate_uses_prosody(tmp_path):
    from dataclasses import replace
    svc, _ = make_service(tmp_path, Clock(datetime(2026, 12, 12, 12, 0, tzinfo=NY)))  # Shabbos noon
    r = create_app(replace(CFG, speech_rate="115%"), svc).test_client().post("/voice", data={})
    assert b'<prosody rate="115%">The Parkway line is closed' in r.data


def test_recordings_play_for_changing_facts(tmp_path):
    from dataclasses import replace
    (tmp_path / "audio").mkdir()
    for t in ("locals.", "No delays on the locals."):
        (tmp_path / "audio" / speech.clip_name(t)).write_bytes(b"mp3")
    svc, _ = make_service(tmp_path, Clock(TUESDAY_NOON))
    cfg = replace(CFG, public_base_url="https://gsp.example", audio_dir=str(tmp_path / "audio"))
    client = create_app(cfg, svc).test_client()
    client.post("/voice", data={})
    r = client.post("/voice/answer")
    assert "<Play>https://gsp.example/audio/locals.mp3</Play>" in r.text
    assert "<Play>https://gsp.example/audio/no-delays-on-the-locals.mp3</Play>" in r.text
    assert client.get("/audio/locals.mp3").data == b"mp3"
    assert client.get("/audio/../app.py").status_code == 404


def test_every_phrase_has_a_recording():
    import os
    names = {speech.clip_name(t) for t in speech.data_phrases()}
    assert names <= set(os.listdir(os.path.join(os.path.dirname(__file__), "..", "audio")))


def test_call_limits(tmp_path):
    from dataclasses import replace
    clock = Clock(TUESDAY_NOON)
    svc, _ = make_service(tmp_path, clock)
    svc.cfg = replace(CFG, monthly_call_limit=5, caller_hourly_limit=2)
    assert svc.admit_call("+17325550001") and svc.admit_call("+17325550001")
    assert not svc.admit_call("+17325550001")              # 3rd call this hour from one number
    clock.t += timedelta(hours=1, minutes=1)
    assert svc.admit_call("+17325550001")                   # next hour is fine
    assert svc.admit_call("+17325550002") and svc.admit_call("+17325550003")
    assert svc.calls_this_month() == 5
    assert not svc.admit_call("+17325550004")               # monthly limit reached
    assert svc.admit_call("+18455551234")                   # owner is exempt
    r = create_app(svc.cfg, svc).test_client().post("/voice", data={"From": "+17325550005"})
    assert "<Hangup />" in r.text and "<Say" not in r.text and "<Play" not in r.text
