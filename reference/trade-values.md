# Trade value chart and trade evaluation (`fantasy_value.py tradevalue`)

## How values are built
1. **Rest-of-season (ROS) points per player.** Sleeper's weekly projections are summed from this week to `--to-week` (default 17), in the league's scoring:
   - Use `--sleeper-league` to apply the league's exact scoring, or `--scoring ppr|half|std`.
   - Byes and injured weeks count as zero automatically, because the player has no projection those weeks.
   - `--playoff-start 15 --playoff-weight 1.5` makes fantasy-playoff weeks count 50% more. Use this from the trade deadline on, if we expect to make the playoffs.
   - Preseason, Sleeper's season projections are used instead.
2. **Expert blend.** For each position, the FantasyPros ROS ECR rank k is turned into points (the k-th best ROS total at that position). It's then averaged 50/50 with the Sleeper total. This damps one projection system's quirks. Both components are shown as `Sleeper` and `ECRpts`.
3. **Replacement level and scarcity.** First, count how many starters the whole league uses at each position: teams × dedicated slots, with flex and superflex slots given greedily to the best remaining eligible players. Replacement level is the average of the next 3 players at the position. **VORP** = ROS points minus replacement level. This is where positional scarcity comes from: a TE1 beats a QB1 with more raw points in 1-QB leagues, but not in superflex.
4. **Chart value** = VORP scaled to 0-100, where the best player in the pool is 100.
5. **Trade points** = 100 × (value/100)^1.25. They're used for fairness, so two half-stars are worth less than one star (consolidation premium).

## Evaluating a trade
`fantasy_value.py tradevalue --give "A|B" --get "C" --mine "<our roster>" --theirs "<their roster>" [--roster-size 16] [--slots ...] [--teams 12]`
(Sleeper: `--sleeper-league ID --my-roster N --their-roster M` pulls both rosters and the slots automatically. IR and taxi players are skipped.)

For **each team**, it computes **lineup strength** before and after the trade:
- The best legal lineup on ROS points, with flex slots filled last (most restrictive first).
- Empty starter slots are filled at replacement level (a waiver pickup).
- Plus 15% of the bench's value over replacement, as injury and bye insurance.
- If the trade overflows the roster limit, the lowest-value bench players are cut first, and the cut is listed.

The **verdict** combines our delta, their delta and the trade-point gap:

| Our delta | Their delta, or the gap if their roster is unknown | Verdict |
|---|---|---|
| > 0 | Their delta > 0, or the gap is 15% or less | **PROPOSE**: good for us, and a reasonable manager may accept. |
| > 0 | Their delta ≤ 0 | Helps us but likely rejected: sweeten it with a bench piece they need, or pick another partner. |
| ≤ 0 | (any) | **DECLINE** / don't send. |

Unknown names are listed, and players not on the stated roster produce a "CHECK ROSTERS FIRST" warning.

## How the trade engine uses it (weekly scan)
1. Run the chart once (`tradevalue --top 150 --json`) and cache it for the scan.
2. For every opponent (Sleeper: `rosters`; ESPN and Yahoo: read the rosters in the browser or with `yahoo_data.py rosters`), list their surplus and needs against our own.
3. Generate candidates: 1-for-1 swaps of similar trade points at the positions where we're deep and they're thin, plus 2-for-1 consolidations when we have depth but no star.
4. Evaluate each candidate with both rosters. Keep only PROPOSE verdicts. Rank them by our delta, then by their delta (a better chance of acceptance).
5. Check the hard rules: no protected players, nothing that helps a direct playoff rival more than us, and no conflicting pending offers.
6. Pitch or send per the autonomy mode, with the numbers: our delta, their delta, and the trade points on each side.

**Incoming offers** go through the same `--give/--get` evaluation with both rosters. Accept only if our delta is above 0 (in dynasty, also use the long-horizon rule in keeper-dynasty.md). Otherwise counter with the smallest change that makes our delta positive while theirs stays above 0, or decline.

**Limits:** the projections are blind to news from the last few hours. Re-check injuries (`fantasy_data.py injuries`) before sending. Kicker and D/ST values are noisy. Custom scoring needs `--sleeper-league` or a manual adjustment.
