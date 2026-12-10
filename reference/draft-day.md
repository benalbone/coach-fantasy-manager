# Draft day: board, live flow and mock rehearsal

## Before the draft (one to two weeks out)

1. Confirm the draft details: platform, date and time in the user's zone, type (snake / auction / 3rd-round reversal), number of teams, rounds, our draft slot (often revealed an hour before), roster slots and scoring. Keepers already set? (see keeper-dynasty.md)
2. Agree the **mode**:
   - **advise**: the user picks and Coach suggests.
   - **pick for me**: Coach picks in the browser. Only allowed in Silent autopilot, or with an explicit yes for the draft.
   - **autodraft fallback**: set the platform's pre-rank list so a dropped connection isn't a disaster.
3. Build the board: `python3 draft_board.py --teams 12 --slot 5 --rounds 15 --scoring ppr --slots "QB:1,RB:2,WR:2,TE:1,FLEX:1,K:1,DST:1" --out board.json`
   - **Sources**: FantasyPros draft ECR (rank, tier, expert spread) and Sleeper season projections and ADP. VORP is computed for the league's slots, with flex demand allocated to the best remaining players.
   - **Columns**:
     - `adp_vs_ecr`: positive means the market lets the player fall, so he's a value.
     - `p_at_next`: the chance he lasts to our next pick.
     - `tier_cliff`: the last one or two of a tier at the position.
   - **Recommendations**: VORP, plus urgency (he won't last), roster need and tier cliffs. K and D/ST wait until the last two rounds.
4. **Rehearse with mock drafts** (Sleeper, free):
   1. Ask the user to start a mock draft on sleeper.com (Mock Drafts). Use the same team count, scoring and slot, and let CPU teams fill the other seats. The user shares the draft URL, which contains the draft id.
   2. Each turn: `python3 draft_board.py --sleeper-draft <draft_id> --sleeper-user <username>` (or `--slot N`). Picks, runs and the slot are read from Sleeper's public draft API (`/draft/<id>`, `/draft/<id>/picks`) with no login.
   3. Make the pick (the user, or Coach through the browser if allowed). Afterwards, review the roster with `fantasy_value.py tradevalue --mine "..."` for starter strength, and note the lessons ("WRs went early from round 3, so take the WR earlier"). Do two or three mocks from different slots if the slot isn't known yet.
5. Make a one-page plan for the user: target players by round range, the positions to hit before runs, players to avoid (injury, crowded backfields), and bye-week spread.

## Rendering the board as a Page (at draft time only)

At draft time, write `board.json` to a Page so the user can follow along. Load the host's canvas/Page skill first and follow it. Don't create the Page before the draft.
- **Header**: our next pick, picks until our turn, pick after that, run alerts, needs.
- **Top 5 recommendations** with the one-line `why`.
- **Best available**, grouped by position, coloured by tier, with ECR, ADP, ADP vs ECR, VORP and the P(lasts) bar.
- **Our roster so far** by slot, plus bye-week clashes.
- Refresh the data after every pick: re-run `draft_board.py` and update the Page data in place rather than writing a new Page. Keep it fast; the pick clock matters more than polish.

## Live draft flow

- **Sleeper**: `--sleeper-draft` reads picks automatically. Poll after each pick (every 5 to 10 seconds is plenty).
- **ESPN / Yahoo**: read the draft room in the browser and pass the taken players with `--taken "A|B|..."` and ours with `--mine "..."` (or update the list incrementally). ESPN's ADP is only meaningful preseason; outside it, rely on Sleeper ADP.
- **On the clock**: take the top recommendation unless the user said otherwise. If two are close, prefer the one with the lower `p_at_next` (he won't come back), then the scarcer position.
- **Positional run alert** (3 or more of the last 8 picks at one position): if we're light there and a tier cliff is close, move up; otherwise let the run pass and take the value it leaves.
- **Auction**: use VORP to set price ceilings (share of budget ≈ share of the league's total positive VORP, then adjust to market). Nominate players we don't want early to drain budgets. Keep $1 per remaining roster spot. Never exceed the ceiling by more than 10% except for a tier-1 target.
- **Afterwards**: save the roster and draft grade to memory, set the lineup and the first waiver claims, and create the season routines.
