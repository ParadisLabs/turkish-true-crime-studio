# Türkçe Gerçek Suç Stüdyosu

The Turkish studio is **TURKISH TRUE CRIME**. It produces evidence-led Turkish
investigative episodes from a checked case dossier: research, chronology,
source-linked script, editorial and legal gates, Turkish narration, subtitles,
FFmpeg render and production QA. See `docs/true-crime-series-proposal.md`.

> All code comments, log lines and this README are in English. Every line a
> viewer reads or hears is Turkish.

## Which path produces an episode

| Path | What it does now |
|---|---|
| `phase3_produce.py` + `phase3-production.yml` | **The studio.** True-crime dossier → script → visuals → Turkish narration → subtitles → MP4 → QA. OpsHub dispatches here. |
| `case_research.py` | Free first research pass. Writes a **draft** dossier from Turkish Wikipedia; a draft is refused by the gate. |
| `pipeline.py`, `brainrot/`, `produce.yml` | Legacy parody engine. Kept for its artifacts and history; the generator refuses to run unless `LEGACY_PARODY_ENGINE_ENABLED=true`. |

Live production needs `PHASE3_LIVE_PRODUCTION_ENABLED=true`, a checked dossier
under `research/dossiers/` and the existing `GROQ_API_KEY` / `GEMINI_API_KEY` /
`CLOUDFLARE_*` secrets. Nothing publishes.

## Series memory

* `memory/true_crime_series.json` — produced cases, each with its legal status.
* `memory/series/legacy/` — the archived "Kereste Kıyısı" arc, kept as history.
* `memory/identity.json` — records the identity change and the archive path.

## Reference: the legacy v8 engine

Automated vertical (9:16) parody story builder. Its output is not the identity of
this studio and it no longer runs by default.

## What changed vs. v7

| | trendscope-studio v7 | turkish-true-crime-studio v8 |
|---|---|---|
| Language | English | **Turkish** (script, narration, title, description, hashtags) |
| Voice | `en-US-ChristopherNeural` | **`tr-TR-AhmetNeural`** (override with the `VOICE` env var) |
| Images | 14 | **21** (7 levels × 3 shots) |
| On-screen text | Captions + "Part N" burned in | **None** — the platform generates subtitles |
| Camera | One zoom-in for everything | Per shot: arrival = push in, **POV = slow drift in**, outcome = pull back |
| Narration | 17–22 words/shot | 15–21 words/shot |
| Story | Same tone every episode | Each episode gets its own **flavor**, flavors rotate in order |
| Time jumps | None | Required at every level transition ("Üç yıl sonra…") |

Runtime is roughly 2.5–3 minutes per episode (21 shots × 15–21 words).

## How it runs

OpsHub owns the inbound Telegram webhook and sends repository dispatches to the
studio. The legacy hourly `listen.yml` poller is held behind
`LEGACY_TELEGRAM_POLLING_ENABLED=true`; keep it disabled while OpsHub owns the
bot, so the two workflows never compete for Telegram updates.

- `opshub.produce` dispatches the legacy `produce.yml` pipeline, but its
  production job remains gated by `PRODUCTION_ENABLED=true`.
- `phase3-production.yml` runs deterministic synthetic QA on pushes and
  `opshub.synthetic_test` dispatches. Synthetic output is not publishable.
- A live Phase 3 run is manual-only and requires `synthetic=false` plus
  `PHASE3_LIVE_PRODUCTION_ENABLED=true`. Keep this gate off until API quotas,
  provider terms and editorial approval are explicitly reviewed.

A green validation or synthetic-smoke run does not mean a live episode was
generated. Check the job-level result and uploaded artifacts.

## Setup

1. Create/import the repo and enable GitHub Actions.
2. **Do not copy** `memory/series_state.json` or `memory/tg_offset.txt` — the
   Turkish channel must start fresh at episode 1.
3. OpsHub owns inbound Telegram updates. Reuse the existing
   `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` secrets only for outbound
   notifications; do not create a second bot or enable the legacy poller.
4. For an explicitly approved live production setup, configure the existing
   `GROQ_API_KEY`, `GEMINI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`,
   `CLOUDFLARE_API_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`,
   `HUB_URL` and `HUB_WEBHOOK_SECRET` Actions secrets.
5. Keep `PRODUCTION_ENABLED` and `PHASE3_LIVE_PRODUCTION_ENABLED` unset until
   live generation, provider quotas and editorial review are explicitly
   authorized. Synthetic QA does not require live-generation authorization.

Series memory lives in `memory/series_state.json`. If that file is absent the
pipeline starts a brand-new series at episode 1. After 8 episodes the series
closes and the next `/start` begins a new one.

## Knobs (top of `pipeline.py`)

`VOICE` (env-overridable), `MAX_EPISODES` (8), `LEVEL_COUNT` (7),
`SHOTS_PER_LEVEL` (3), `FLAVORS` (episode flavors), `DEFAULT_BIBLE`
(character + style). `MAX_EPISODES` format is read by a regex in
`sync-state.yml` — keep the line shape.

## Output per episode (`episodes/EP-…/`)

`script.json` · `images/L1..L21.png` · `audio/L1..L21.mp3` · `segs/` ·
`video.mp4` · `metadata.json` (includes `captions_burned_in: false` and the
`ai_disclosure` note).

## OpsHub

`opshub.produce` dispatches now run `phase3-production.yml` (true crime).
`produce.yml` no longer listens for dispatches.

One shared module, `hub.py`, feeds and is triggered by OpsHub in every studio.

**Feed.** `content.episode_ready`, `content.series_state` and
`content.series_finished` are POSTed to `$HUB_URL/ingest` (`schema_version: 1`),
signed with `x-hub-signature-256` using `HUB_WEBHOOK_SECRET`. If the hub only
exposes the older unsigned route, the same event is retried against
`$OPSHUB_URL/emit`, so both hub generations keep working. Emitting is never
fatal: a broken hub cannot kill a render.

**Trigger.** `repository_dispatch` with type `opshub.produce` (or `opshub.run`).
OpsHub sends it with any token that has `contents: write` here. The
`client_payload` supports:

| key | meaning |
|---|---|
| `topic` | free-text brief for the next episode (`new_series` ignores it for a fresh arc) |
| `new_series` | `true` starts a brand-new arc instead of continuing the current one |
| `max_episodes` | override how long the arc runs |
| `reason` | free text, echoed into the run log |

OpsHub owns the inbound webhook. Studios use the existing `TELEGRAM_BOT_TOKEN` only for outbound notifications; no per-studio Telegram polling bot is required.

```bash
curl -X POST https://api.github.com/repos/<owner>/<repo>/dispatches \
  -H "Authorization: Bearer $OPSHUB_GITHUB_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  -d '{"event_type":"opshub.produce","client_payload":{"topic":"","new_series":false,"reason":"opshub nightly"}}'
```

## Shared image quota

Cloudflare image calls are admitted through OpsHub's signed `/ai-usage/reserve` endpoint. The shared UTC-day limits are 24 calls total and 10 per studio. This counts requests, not neurons, and cannot account for other Cloudflare workloads. If the ledger is missing, unavailable, or at its cap, the studio skips Cloudflare and uses its keyless Pollinations fallback. Existing `HUB_URL` and `HUB_WEBHOOK_SECRET` Actions secrets are required; no new secret is introduced. Deploy the OpsHub upgrade before merging/enabling this studio change.
