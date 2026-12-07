# GSP Locals or Express

A phone line for drivers between Lakewood and Monsey. Call the number and hear whether to take the Garden State Parkway **locals** or **express**, for both directions.

Many drivers prefer the locals: more lanes, less getting stuck behind a slow driver, and fewer police. Waze almost always picks the express. This line recommends the locals unless they have a problem or the express is clearly faster.

## How it works

**The call.** There's no menu. Every caller hears both directions, each with a reason, plus how old the data is:

> Updated 3 minutes ago. To Lakewood: take the locals. No delays on the locals. To Monsey: take the express. The locals are about 8 minutes slower than normal.

If the data needs updating, a short greeting plays while it updates.

**The decision.** For each direction, the line compares live travel time on the locals and the express using Google's Routes API.

| Locals | Express | Answer |
|---|---|---|
| Clear | Either | Locals, unless express saves more than the threshold |
| Problem | Clear | Express, if it saves at least 3 minutes; otherwise locals |
| Problem | Problem | Express, if it saves at least 3 minutes; otherwise locals |

- **Problem:** the roadway's live time is at least 3 minutes over Google's no-traffic time for it.
- **Threshold:** starts at 4 minutes. Once a direction has 30 clear-road samples (both sides under 2 minutes of delay, last 60 days), it becomes the median express saving on a clear road plus 2 minutes, recalculated weekly.
- Every update is saved, and those saved updates are the clear-road samples used for the threshold.

**Updates and cache**
- The data updates only when someone calls and the saved answer is more than **15 minutes** old. There's no scheduled polling.
- Each update checks locals and express in both directions, which is **4 requests**.
- The owner's number (set by its last digits in `GSP_OWNER_SUFFIX`) gets an update if the data is more than **10 minutes** old.
- If several people call at once, they share one update.

**Staying in Google's free tier**
- Every request uses live traffic, so it bills as Compute Routes **Pro**, which has 5,000 free requests a month. The line budgets 4,900.
- **Each day's limit** = requests left this month ÷ days left in the month. A Saturday counts as a quarter day, since the line only opens after sunset. That works out to about 175–185 requests a day.
- Once the day's limit is used up, or if Google fails, callers hear the last answer, with its age and a note that it's outdated. Answers older than 6 hours aren't given.

**Shabbos.** From sunset Friday to sunset Saturday (sunset calculated for Lakewood), callers hear a closed message and no requests are made. Yom Tov isn't treated differently.

## Setup

### Requirements
- Python 3.11+
- A Google Cloud project with the **Routes API** enabled, and an API key restricted to it
- A phone number on TextGrid or Twilio (both use the same webhook format)
- A server with a public https address

```bash
pip install -r requirements.txt
```

### Configuration
Set these as environment variables. `.env.example` has a template.

| Variable | Default | What it does |
|---|---|---|
| `GOOGLE_MAPS_API_KEY` | (required) | Routes API key |
| `GSP_SPEECH_RATE` | (empty) | Speed of the main voice, e.g. `115%`. |
| `TEXTGRID_WEBHOOK_SECRET` | (empty) | TextGrid dashboard, Overview page, Webhook Secret. Checks that calls really come from TextGrid (`X-TextGrid-Signature`). |
| `TEXTGRID_AUTH_TOKEN` / `TWILIO_AUTH_TOKEN` | (empty) | Your phone provider's auth token. The line uses it to check that calls really come from that provider. If both are empty the check is skipped; leave them empty only for local testing. |
| `PUBLIC_BASE_URL` | (empty) | Public https address, e.g. `https://gsp.example.com`. Needed for the Twilio check behind a proxy. |
| `GSP_DB_PATH` | `gsp.db` | SQLite file |
| `GSP_ROUTES_FILE` | `routes.json` | Route points |
| `GSP_CACHE_MINUTES` | `15` | How old the data can get before a call triggers an update |
| `GSP_OWNER_CACHE_MINUTES` | `10` | The same, for the owner's number |
| `GSP_OWNER_SUFFIX` | (empty) | Last digits of the owner's number, e.g. `1234`; empty = no owner |
| `GSP_MONTHLY_CALL_LIMIT` | `2500` | Answered calls a month; past it the line hangs up at once, capping the phone bill (0 = no limit). The owner is exempt. |
| `GSP_CALLER_HOURLY_LIMIT` | `10` | Answered calls per caller per hour, against spam and autodialers (0 = no limit). |
| `GSP_MONTHLY_BUDGET` | `4900` | Requests per month |
| `GSP_DEFAULT_THRESHOLD_MIN` | `4` | Threshold until enough clear-road samples exist |
| `GSP_PROBLEM_DELAY_MIN` | `3` | Minutes over no-traffic time that count as a problem |
| `GSP_SWITCH_SAVING_MIN` | `3` | When the locals have a problem, minutes the express must save to switch |
| `GSP_VOICE` | `Polly.Matthew` | Voice for the fixed wording; empty = the provider's default |
| `GSP_DATA_VOICE` | (empty) | Voice for a changing phrase that has no recording; empty = same as `GSP_VOICE` |
| `DEPLOY_TOKEN` | (empty) | Enables remote updates with `tools/deploy.sh`; `install.sh` generates one |

### Run locally
Run it as **one process** (threads are fine), because the shared-update lock lives in memory:

```bash
gunicorn -w 1 --threads 8 -b 127.0.0.1:8091 app:app
```

Endpoints:
- `POST /voice`: Twilio's incoming-call webhook.
- `POST /voice/answer`: plays the answer after an update.
- `GET /health`: budget left today, calls this month and data age.

### Deploy
The line runs as the `gsp-line` systemd service on `127.0.0.1:8091` on an Ubuntu server, behind Caddy. Replace `gsp.example.com` with your own domain. The files are in `deploy/`:
- `install.sh`: installs or updates the line in `/opt/gsp-line`, keeping its `.env` and `data/`.
- `gsp-line.service`: the systemd service, limited to 200 MB.
- `Caddyfile.snippet`: the Caddy entry for your domain.
- `gsp-deploy.path`, `gsp-deploy.service`, `apply-bundle.sh`: optional remote updates. `tools/deploy.sh` uploads the code over HTTPS with the `DEPLOY_TOKEN` from `.env`, and the server installs it within seconds. `/health` shows the running `version`.

**First install**
1. Point a DNS record for your domain at the server.
2. On the server, as root:

```bash
git clone -q https://github.com/YosefDM/Express-Or-Locals ~/Express-Or-Locals && bash ~/Express-Or-Locals/deploy/install.sh
```

```bash
nano /opt/gsp-line/.env
```

```bash
systemctl restart gsp-line && cat ~/Express-Or-Locals/deploy/Caddyfile.snippet >> /etc/caddy/Caddyfile && systemctl reload caddy
```

   The `nano` step is where you fill in `GOOGLE_MAPS_API_KEY`, `PUBLIC_BASE_URL` and your phone provider's secret (`TEXTGRID_WEBHOOK_SECRET` or `TWILIO_AUTH_TOKEN`). Edit the domain in the Caddy snippet first.

**Update:** run `tools/deploy.sh` from your computer (with `GSP_URL` and `DEPLOY_TOKEN` set), or on the server:

```bash
git -C ~/Express-Or-Locals pull -q && bash ~/Express-Or-Locals/deploy/install.sh
```

Calls take under a minute, so a restart rarely interrupts anyone.

### Phone number
Point the number's incoming-call (voice) webhook to `https://gsp.example.com/voice`, using `POST`. TextGrid and Twilio both work.

If a call is ever rejected, the log names the signature headers that came in:

```bash
journalctl -u gsp-line -n 20 --no-pager
```

### Watching Google usage
In Cloud Console, go to Billing, then Reports, and filter by SKU **Compute Routes Pro**. A budget alert doesn't stop charges; the line's own daily limit is what keeps it free.

Billing tiers are set per request by the features it uses:
- **Essentials:** 10,000 free a month, but no live traffic.
- **Pro:** 5,000 free a month. Triggered by live traffic, heading, side of road, or 11+ stops.
- **Enterprise:** 1,000 free a month. Triggered by traffic along the route line, tolls, or special vehicle types.

Don't add Enterprise features to the request (see `gsp/routes_api.py`). Pricing details: [Routes SKUs](https://developers.google.com/maps/billing-and-pricing/sku-details/routes).

## Route points
`routes.json` holds the four routes (locals and express, each direction). They were checked against Google route geometry and satellite imagery on Dec 6, 2026.

| Direction | Split | Merge | Length |
|---|---|---|---|
| To Monsey (northbound) | 40.2537, -74.0806, just past the Asbury Park toll plaza | 40.4846, -74.3022, before the Driscoll Bridge | 21.6 mi |
| To Lakewood (southbound) | 40.4799, -74.3014 | 40.2504, -74.0824 | 21.6 mi |

- **Shared start and end.** Both routes in a direction start at the same point just before the split and end at the same point about 220 m past the merge. A backup going into the split or at the merge counts against the roadway it's on. The shared pieces are identical for both routes, so they don't tip the comparison.
- **Northbound toll plaza.** The start is about 100 m before the split, on the lanes coming out of the Asbury Park **E-ZPass high-speed lanes**, where drivers can still choose locals or express. The toll booths are left out: Google connects them only to the locals, and every driver goes through the plaza anyway.
- **Via points.** Each route has 4, all on its own roadway, which keeps it on locals or express.
- **Crossover.** There's one crossover between the roadways, near the PNC Arts Center. Neither route uses it.

To re-check the routes, for example after Parkway construction changes the layout, run:

```bash
python tools/check_routes.py
```

This uses 4 requests, counted in the budget. It prints each route's times and writes `routes_map.html` (blue = locals, red = express).

## Project layout
| Path | Contents |
|---|---|
| `app.py` | Flask webhook for Twilio |
| `gsp/service.py` | Cache, daily budget, shared updates, owner rule |
| `gsp/decide.py` | Decision table and clear-road threshold |
| `gsp/routes_api.py` | Routes API requests |
| `gsp/days.py` | Shabbos window and daily limit |
| `gsp/speech.py` | Everything the caller hears |
| `gsp/store.py` | SQLite: samples, request counts, thresholds |
| `gsp/config.py` | Settings |
| `routes.json` | Route points |
| `tools/check_routes.py` | Route check and map |
| `tests/` | Tests (no Google key or Twilio account needed) |

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Known limitations
- Google's travel times don't say *why* a road is slow, so the line can't say "accident". A closure that hasn't slowed traffic yet can be missed, since there's no incident feed. 511NJ is a possible source, not yet checked.
- It isn't yet confirmed that Google measures traffic separately on the locals and the express. On a clear road both show similar times; check it on a few busy days after you deploy.
- 3 minutes as the size of a "problem" is a starting guess, set just above the normal ups and downs on a clear road.
- Budget months are counted in New York time, while Google bills in Pacific time. The 100-request margin covers the difference.
- Tested live with TextGrid; Twilio uses the same webhook format but hasn't been tested live.

## Recordings
The fixed wording is read by the phone provider's voice. The changing facts ("locals.", "Express is 6 minutes faster.", "5 minutes ago.") play as recordings from `audio/`, made with the Piper voice `en_US-joe-medium` by `tools/make_clips.py`. If you change a phrase in `gsp/speech.py`, run that tool again; a phrase without a recording (e.g. more than 60 minutes) is read by the provider's voice instead.

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md), copyright YosefDM. Anyone may use, change and share this project for any noncommercial purpose; selling it or using it to make money needs permission from YosefDM. The recordings in `audio/` use the Piper voice "joe" (dataset CC0).
