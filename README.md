# Coach: autonomous fantasy football manager (skill v0.3)

Coach is a general manager for your fantasy football team. It sets lineups, works the waiver wire, hunts for and answers trades, runs your draft, and keeps you posted. You choose how much it does on its own.

Platforms: **ESPN, Sleeper and Yahoo**. Formats: **redraft, keeper and dynasty**. Scoring: PPR, half-PPR, standard and custom.

## What it does

- **Onboarding interview**: learns your league, scoring, roster slots, waiver rules, deadlines, time zone, protected players and how hands-on you want to be. It saves this as a config in the bot's memory.
- **Lineups**: each week it combines ESPN and Sleeper projections, the FantasyPros expert consensus, injury designations, practice reports and Vegas implied team totals. It flags any big disagreement instead of hiding it, and swaps out inactive players before kickoff.
- **Waivers**: hunts for breakouts, handcuffs and streamers, sizes FAAB bids, and sets conditional claims. It won't churn your roster for one week.
- **Trades**: a rest-of-season trade value chart built for your league's scoring and slots. It evaluates both sides of every deal (lineup strength, roster fit, forced cuts, replacement level), proposes only deals that help you and that a reasonable manager might accept, and answers incoming offers.
- **Draft**: a live draft board with tiers, ADP vs expert value, positional runs, picks until your turn, and the chance each player lasts to your next pick. Rehearse with Sleeper mock drafts; on draft day it renders the board as a Page.
- **Keeper and dynasty**: keeper value (ADP vs keeper cost), dynasty age curves tilted for a win-now or rebuild window, rookie pick values, and long-horizon trade rules.
- **Reports**: short updates after every move (with screenshot proof), a weekly recap, and quiet hours that are always respected.

## Autonomy modes

| Mode | Lineups | Adds, drops, claims | Trades | You hear from it |
|---|---|---|---|---|
| **Advisor** | Asks first | Asks first | Asks first | A question card for every move |
| **Co-pilot** (recommended) | Decides and reports | Asks first | Asks first | Notes after lineup moves; questions for roster moves |
| **Silent autopilot** | Decides | Decides | Sends and accepts | Never prompts; a weekly digest plus big-move notes |

In every mode it never drops or trades a protected player. It never acts on a roster move without the permission your mode requires. It messages only in your waking hours. It always swaps out a player who is confirmed out or on a bye. Switch modes at any time ("switch to Advisor").

## Setup per platform

**Sleeper (easiest).** Give Coach your Sleeper username. League data is public, so Coach can read every team with no login. For lineup changes, claims and trades, sign in to sleeper.com once in the bot's browser.

**ESPN.** Sign in to ESPN once in the bot's browser. Coach uses it for your private league pages. Public ESPN data (projections, scores, odds, injuries) needs no login. (Advanced: you can supply ESPN's session cookies as host secrets instead; Coach only ever references where they live, never their values.)

**Yahoo.** Reads use Yahoo's official API with **your own** free developer app:
1. Create an app at developer.yahoo.com/apps/create. Choose Installed Application, redirect URI `oob` (or `https://localhost:8080`), and the permission Fantasy Sports: Read.
2. Store the Client ID and Client Secret as host secrets `YAHOO_CLIENT_ID` and `YAHOO_CLIENT_SECRET`. Don't paste them into chat.
3. Coach sends you a Yahoo consent link. Approve it, then send back the one-time code.
4. Sign in to Yahoo Fantasy once in the bot's browser, for lineup and roster moves.

Full details: `reference/yahoo.md`.

## Safety

- Credentials (passwords, cookies, tokens, client secrets) are never printed, logged, stored in memory or shown in screenshots. Yahoo tokens sit in a mode-600 file in the bot's cache.
- Every change is verified after a page reload, and Coach never claims a move worked until the site confirms it.
- Hard rules (protected players, "never trade with X") override every mode.
- Coach only uses the fantasy platform's own pages. It never buys anything or moves money.
- All the helper scripts are read-only: no script writes to a league. Writes happen only through the signed-in website, under the browser rules.

## Data sources (all free)

| Source | Used for | Auth |
|---|---|---|
| ESPN `site.api.espn.com` | Kickoffs, scores, inactives, **Vegas odds** (`competitions[].odds`), **injury and practice feed** | None |
| ESPN fantasy `lm-api-reads` (league defaults) | Weekly projections, season stats, byes | None |
| Sleeper `api.sleeper.app` / `api.sleeper.com` | Leagues, rosters, matchups, transactions, drafts, players, trending, weekly and season projections, ADP | None |
| FantasyPros rankings pages | Expert consensus ranks (weekly, rest of season, draft with tiers, dynasty) | None |
| Yahoo Fantasy API | Your Yahoo league data | OAuth2 (your app) |
| Web search | Breaking news, weather, beat reporters | None |

Projections are unofficial and can lag the news. Coach re-checks injuries before any lineup or trade decision.

## Files

| File | Purpose |
|---|---|
| `SKILL.md` | The playbook the bot follows |
| `fantasy_data.py` | `consensus`, `odds`, `injuries`, `kickoffs`, `byes`, `players`, `top` (ESPN, Sleeper, FantasyPros) |
| `sleeper_data.py` | Sleeper read API: `state`, `user`, `leagues`, `league`, `rosters`, `matchups`, `transactions`, `players`, `trending`, `projections` |
| `yahoo_data.py` | Yahoo read API with OAuth2 setup and refresh |
| `fantasy_value.py` | `tradevalue` (chart and trade evaluation), `keeper`, `dynasty`, `pickvalue` |
| `draft_board.py` | Draft board dataset (snake, Sleeper live and mock drafts) |
| `reference/*.md` | Yahoo, trade values, keeper and dynasty, draft day |
| `tests/` | Offline unit tests (fixtures), plus `smoke_live.py` for the public endpoints |

Requirements: Python 3.9+ and the standard library only. Run `python3 <script> -h` for usage. Set `FANTASY_CACHE_DIR` to move the cache (default `~/.cache/fantasy-skill`).

## Testing

```
python3 -m unittest discover -s tests          # offline, about 0.1 s
python3 tests/smoke_live.py [--week N] [--sleeper-league ID] [--sleeper-user NAME] [--sleeper-draft ID] [--yahoo-league KEY]
```

## Known limits

- Auction keeper costs and auction draft prices are guidance only; there's no calculator yet.
- Yahoo has been tested against fixtures and its live auth endpoints, but not yet against a real league token.
- Sleeper and ESPN write actions rely on browser automation, so site redesigns can break those flows until they're updated. Coach always verifies, so a failure is caught and reported rather than missed.
- Dynasty age curves, rookie pick values and trade-point weights are heuristics. Coach shows the numbers so you can overrule them.
