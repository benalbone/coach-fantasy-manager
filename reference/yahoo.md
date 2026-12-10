# Yahoo Fantasy: reads through the API, writes through the browser

Yahoo has no keyless API. Reads use OAuth2 with **the user's own Yahoo developer app**; writes (lineups, adds, drops, claims, trades) are done in the signed-in Yahoo web UI with the usual browser rules (one action at a time, reload and verify, screenshot proof).

## One-time API setup (onboarding)

1. Ask the user to create an app at <https://developer.yahoo.com/apps/create/>:
   - Application type: **Installed Application** (or Web Application if their account only offers that).
   - Redirect URI: `oob` if accepted; otherwise `https://localhost:8080` (the code is then read from the address bar after approval, even though the page itself fails to load).
   - API permissions: **Fantasy Sports → Read**. Read is enough; the skill never writes through the API.
2. The user stores the **Client ID** and **Client Secret** as host secrets / environment variables `YAHOO_CLIENT_ID` and `YAHOO_CLIENT_SECRET` (and `YAHOO_REDIRECT_URI` if not `oob`). Never ask them to paste the secret into chat, and never echo it.
3. Run `python3 yahoo_data.py auth-url` and send the user the URL. They sign in, approve, and get a short one-time code. That code is single-use and expires within minutes, so it's fine for them to send it in chat. Run `echo <code> | python3 yahoo_data.py auth-code -`.
4. The access and refresh tokens are saved to `$FANTASY_CACHE_DIR/yahoo_token.json` (mode 600). They're never printed. Access tokens last an hour and refresh automatically. If the host loses the file, the user can store the refresh token as the secret `YAHOO_REFRESH_TOKEN` instead.
5. Check: `yahoo_data.py token-status`, then `yahoo_data.py leagues` → save the `league_key` (e.g. `461.l.12345`; the game prefix changes every season) and run `settings <league_key>` to fill the config.

If the token is revoked (HTTP 401 after a refresh), repeat steps 3 to 4. HTTP 999 means rate limited: back off for a few minutes.

## Read commands (`yahoo_data.py`, all accept `--json`)

| Need | Command | Resource under `fantasy/v2` |
|---|---|---|
| The user's leagues | `leagues [--season 2026]` | `users;use_login=1/games;game_keys=nfl/leagues` |
| Scoring, slots, FAAB, waivers, trade deadline and review, playoffs, keepers | `settings LEAGUE` | `league/<key>/settings` |
| Standings, FAAB left, waiver priority | `standings LEAGUE` | `league/<key>/standings` |
| Every roster with lineup slot and injury status | `rosters LEAGUE [--week N]` | `league/<key>/teams/roster;week=N` |
| Matchups, points, projections | `matchups LEAGUE [--week N]` | `league/<key>/scoreboard;week=N` |
| Available players | `freeagents LEAGUE [--pos WR] [--status A\|FA\|W] [--count 25]` | `league/<key>/players;status=A;position=WR;sort=AR;count=25/percent_owned` |
| Adds, drops, trades, FAAB bids | `transactions LEAGUE [--types add,drop,trade]` | `league/<key>/transactions;types=...` |
| Anything else (debugging) | `raw <resource>` | prints XML |

`LEAGUE` can be the key, the bare league id (current season) or the league URL. Status `A` = all available, `FA` = free agents only, `W` = on waivers.

Map Yahoo settings into the config: `W/R/T` = FLEX, `Q/W/R/T` = SUPERFLEX, `DEF` = D/ST, `BN` = bench, `IR` = IR slots. Reception points come from stat modifier 11 (`rec`). Pass `--slots` and `--scoring` to `fantasy_value.py` and `draft_board.py` from these.

## Browser write flows (signed-in Yahoo web UI)

Follow "Browser rules" in SKILL.md: autonomy mode first, then one action at a time, reload and verify, screenshot proof, never "Reject All" on cookie banners in a way that signs the user out.

**Lineup** (`football.fantasysports.yahoo.com/f1/<league_id>/<team_id>`):
1. Make sure the page shows the right **week** (the date or week selector at the top).
2. Click the slot button beside the player to move. Eligible targets light up. Click the target slot or player to swap. Yahoo locks each player at his own kickoff.
3. If a **Save / Submit Changes** button is shown, click it (some layouts save on each swap).
4. Reload and check every slot. "Start Active Players" is a quick fix but can start a Questionable or bye-week player, so check the result.

**Add / drop / waiver claim**:
1. **Players** tab → search or filter by position → **+** (Add) next to the player.
2. If the roster is full, Yahoo asks for the player to drop. Check protected players before choosing.
3. Free agent: confirm **Add Player** (immediate). On waivers: Yahoo shows **Submit Claim**, with a **FAAB bid** field in FAAB leagues. Enter the bid, then submit.
4. Verify on **My Team → Pending Transactions / Waiver Claims**: the claim, the drop, and the priority order. Reorder or cancel claims there. Screenshot it.
5. After the waiver run, `yahoo_data.py transactions LEAGUE` confirms what processed (with the winning bid).

**Trade**:
1. Open the other team's page → **Propose Trade** → tick the players on both sides (and drops if a roster would overflow).
2. Add a short note, then **Send/Propose Trade**. Yahoo leagues often have a review period (`trade_ratify_type` = commish or vote, `trade_reject_time` days). Count it against the trade deadline.
3. Verify the offer under **My Team → Pending Trades**. Record it in memory (to whom, players, sent date, expiry).
4. **Incoming offers** appear in the same Pending Trades list (and in Yahoo email or app notifications). Evaluate with `fantasy_value.py tradevalue` and act per the autonomy mode: **Accept**, **Reject** (with a note), or **Counter** (Yahoo opens a new proposal).
5. To withdraw: Pending Trades → **Cancel Trade**.

**IR**: the IR slot only takes players Yahoo marks as IR-eligible. The slot button shows IR only when the move is allowed. Move the player in first, then add the replacement.

**Keepers** (keeper leagues): before the keeper deadline the league shows a **Keepers** page. Tick the keepers chosen with `fantasy_value.py keeper`, save, reload and verify.
