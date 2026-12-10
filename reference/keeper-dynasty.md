# Keeper and dynasty leagues

Use this with the main skill when the config says `Format: keeper` or `dynasty`. All values here are heuristics on top of public consensus. Always show the user the numbers, never just the verdict.

## Keeper leagues

**Interview additions:** how many keepers, the keeper deadline, how the **cost** is set (the round the player was drafted in, minus N rounds, an escalation per year kept, undrafted = a fixed round, auction price + $X), how many years a player can be kept, and whether keeping forfeits that round's pick.

**Value:** a keeper is worth keeping when the round you pay is later than the round he would go in a fresh draft.
- `python3 fantasy_value.py keeper "Name:cost_round|Name:cost_round[:adp]" --teams 12 --keepers 2 [--scoring half] [--adp-source sleeper|ecr|dynasty]`
- It prints ADP, ADP round, **surplus rounds** (cost round minus ADP round) and **keeper value**: the pick value at his ADP minus the pick value of the round you give up, on an exponential 0-100 pick curve. Keep the top N with positive value.
- ADP source: in summer use `sleeper` (current ADP) or `ecr` (FantasyPros draft rank). In the offseason, before next season's ADP exists, use `dynasty` (FantasyPros dynasty rank) as a stand-in, or pass a manual ADP (`Name:5:38`) from web search ("<player> 2027 ADP").
- Tie-breaks: prefer younger players and players whose role is secure. Avoid keeping a running back aged 28 or older at a big cost. A cheap late-round breakout (big surplus) usually beats a fair-price star.
- If keeping costs a pick, build the draft board with that pick removed (`draft_board.py --mine "Kept Player"` marks him as ours).
- **Auction keepers** (`$` cost) aren't computed by the helper yet. Compare the keeper price to the player's expected auction value from web search (FantasyPros auction values) and keep when the price is clearly below it.

**Routine:** a keeper-decision reminder 2 weeks and 3 days before the keeper deadline. Advisor and Co-pilot modes get a recommendation card. Silent autopilot submits the keepers and reports.

## Dynasty leagues

**Interview additions:** roster size and taxi squad, rookie draft timing and order (by standings or a lottery), whether future picks can be traded (how many years out), superflex or TE premium, and the **team window**: `win-now` (contending this year), `balanced`, or `rebuild`. Re-ask the window every offseason, and after the trade deadline if the team is clearly out.

**Age curves** (share of peak production; `fantasy_value.AGE_CURVE`):
- RB: peak 23 to 25, falling fast from 27 (28 is about 0.68, 30 about 0.42).
- WR: peak 25 to 27, a gentle decline from 29 to 30.
- TE: slow to develop (24 is about 0.87), peak 26 to 28.
- QB: long peak, 26 to 32, a gradual decline after 33.

**Values:** `python3 fantasy_value.py dynasty ["Name|Name"] [--pos RB] [--window win-now|balanced|rebuild]`
- **Value**: FantasyPros dynasty ECR on a 0-100 scale. It already includes age, so it's the market price.
- **Mult**: discounted years of production left in your window.
- **Adj**: the value tilted for your window relative to a peak-age player. Contenders pay up for productive veterans; rebuilders pay up for youth and picks. Trade toward players whose Adj is higher than their Value.
- A "past peak: sell window" note marks players whose age curve has started to fall. Sell them a season early rather than a season late, especially RBs.

**Rookie picks:** `python3 fantasy_value.py pickvalue "2027 1.03|2027 2nd|2028 1st" --teams 12` puts picks on the same 0-100 scale. A pick with a known slot uses it; a future pick without one assumes mid-round. Each extra year out is -10%. Raise a future pick's value if its owner looks likely to finish badly (the pick will be early), and lower it if they look likely to finish well.

**Rookie draft:** build the board from FantasyPros rookie or dynasty rankings (web search "dynasty rookie rankings <year>") plus landing spot and draft capital (NFL round). Prefer first and second-round NFL picks. Use `draft_board.py`'s snake helpers for picks-until-turn (`my_picks`). Run the rookie draft live like the main draft.

**Taxi squad:** stash rookies and second-year players there to free bench spots. Promote before they become ineligible.

## Long-horizon trade evaluation

Run both lenses and report both:
1. **This season**: `fantasy_value.py tradevalue --give ... --get ... --mine ... --theirs ...` (lineup strength over the rest of the season, roster fit, replacement level).
2. **Dynasty value**: sum Adj for each side (`dynasty "names" --window <ours>`), plus `pickvalue` for any picks.

Decision rule:
- **Win-now**: accept a dynasty loss of up to about 15% if this season's lineup gain is meaningful (+3 or more ROS points a week) and we're a real title contender.
- **Rebuild**: accept a this-season loss if the dynasty Adj gain is 10% or more, and favour picks and players aged 25 or under.
- **Balanced**: both lenses should be roughly neutral or better.

Never trade away a protected player. Count roster spots: a 2-for-1 forces a cut, and in dynasty that cut is permanent value lost, so include it.

**Offseason cadence (dynasty):** after the season, run the rookie draft plan, re-rank with `dynasty`, sell aging RBs before the summer, buy players whose value dipped on injury, and recreate in-season routines before Week 1.
