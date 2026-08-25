# The Game — 2 Player

A browser-based online version of **The Game** for two cooperating players.

## Local testing

Requires Python 3.13 (or another compatible Python 3 version).

```bash
pip install -r requirements.txt
uvicorn server:app --reload
```

Then open http://127.0.0.1:8000.

## Render deployment

This repository includes `render.yaml`, `requirements.txt`, and `.python-version`.

Render can deploy the project as a Python Web Service with:

- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn server:app --host 0.0.0.0 --port $PORT`
- Health check: `/health`

After deployment, Render provides a public HTTPS URL. The browser automatically
uses `wss://` for the WebSocket connection when the site is served over HTTPS.

## Important architecture note

Game rooms currently live in the memory of one server process. This is intentional
for the two-player prototype. Do not scale this service to multiple instances
without adding shared state (for example Redis) or otherwise ensuring both players
remain on the same process.

## Rules implemented

- Cards 2–99 (98 cards).
- Seven cards per player initially and refill to seven after each turn.
- Two ascending piles beginning at 1.
- Two descending piles beginning at 100.
- A turn requires at least two cards unless the player began the turn with one card.
- A card can normally move upward on an ascending pile or downward on a descending pile.
- The special reverse move is allowed when the card is exactly 10 away from the pile top.
- The game ends when all 98 cards have been played, or when the current player has
  no legal move.
