# Flight Concierge V2 — deployment and limitations

## Before merging
- Revoke previously exposed SerpAPI key, both Discord webhooks, Gmail app password. Replace GitHub Secrets. Do not test old keys. Removing a file from HEAD does not erase Git history; coordinate any history rewrite separately.
- Keep only blank secrets in `.env.example`. Review all public database/HTML columns.
- Enable GitHub Pages workflow source and GitHub Actions permissions for the built-in token. No PAT needed in V2.
- Keep the SerpAPI account on a zero-price plan, disable any automatic paid billing, and verify actual renewal/limits. The account endpoint is consulted before every chargeable query, and searches fail closed if its plan price, limit or remaining quota cannot be validated.
- Start with a manual **skip_serpapi=true** run after merge, review Source Health JSON in logs, then enable the daily scan. No live calls are required for unit tests.

## Scheduling
- Radar every 5 minutes, minutes 03,08,...58 (zero SerpAPI calls), conditional dashboard publishing.
- Free airline scan hourly at :37 UTC, no API use and no repeated daily digest; new internal alerts will be picked up by the Radar's pending notification queue.
- Daily scan at 09:07 Taiwan time. Six rotating discovery slots plus up to two follow-up requests, subject to the global daily cap and monthly reserve. On errors, the quota guard stops the search.
- Schedule is best-effort, not a 5-minute SLA. A single shared state concurrency group protects SQLite from concurrent writes; a push conflict is rejected rather than rebasing generated binary state. Pending alerts retry for 48 hours; Discord delivery is at-least-once, not exactly-once.
- Public standard runner compute is free subject to GitHub terms; no new paid service or API is introduced.

## Quality
- Source status: ok / empty / failed, returned in CLI JSON. FAILED exits nonzero after the state persistence step; DEGRADED allows partial data.
- Historical anomaly comparisons use same source, strategy, route, cabin and trip type and one minimum per observation day, within 90 days. Route-specific economy round-trip thresholds are configurable in `config.py`.
- Candidate verification is best-effort for low-price round trips with departure/booking tokens. Follow-up evidence is recorded as warnings; prices remain candidates, and no result is labeled confirmed bookable. Full price/fees/availability and multi-city verification still require additional implementation.
- Additional authorized public RSS feeds can be configured via `RADAR_SOURCES_FILE` (JSON list with name, kind=rss, https url, optional default_cabin). Do not add blocked sources or bypass access restrictions. Existing feed/airline parsers are not live-tested by CI.
- Remaining tasks: full provider health history, per-source caching/rate controls, dynamic FX, exact feeder itinerary pricing, public/private data separation, full transitive dependency lock, source expansion after permission and live parser validation.

## Local testing
`python -m pytest -q` (all tests use mocks or local data; no live fare API calls).
