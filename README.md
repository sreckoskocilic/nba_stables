## nbastables.com

Live NBA and WNBA scores and stats at [nbastables.com](https://nbastables.com).

Scoreboard updates in real time with game clock and leading scorers. Box scores and daily stat leaders for today and the past week, a live player tracker (also as a standalone widget), and player profiles with last 10 games, season averages, career stats and career highs. Standings, full season schedule, playoff bracket with play-in, season leaders, season highs, double-double and triple-double leaderboards. NBA only: injury reports (CBS Sports) and a trade tracker with 6-month history.

FastAPI backend, vanilla JS frontend — no framework, just a service-worker-backed SPA you can install as a PWA. Stats from `nba_api` and the NBA live CDN, in-memory cache (30s live, 24h historical). Docker + Caddy, deployed via GitHub Actions.
