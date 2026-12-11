---
name: "stock-valuation-report"
description: "Use when the user gives a stock ticker and asks for a valuation report or analysis: a step-by-step worked solution (history, DCF, reverse DCF, Munger inversion, moat, Graham) that teaches as it computes."
---

# Stock valuation report: a worked solution

## The mental model
The user is learning value investing (Graham, Buffett, Munger) and wants to build intuition through repetition. Write the report like a fully worked solution to a hard math problem. Every number is derived on the page, and every step says what it does, why it is done, and what its result means. A reader should be able to follow the chain from raw data to conclusion and re-derive any number by hand.

The report gives numbers, but its real product is understanding. Never present the output as "the fair value". Present it as "the value under these assumptions".

Language: English (an earlier version of this file asked for Hebrew; the app's reports, labels and UI are English). Keep tickers, formulas, symbols and standard terms (FCF, ROIC, CAGR, DCF) as written. Not investment advice: say so once, briefly. If the company is Anthropic, or a major partner or competitor of Anthropic, disclose that Claude is made by Anthropic.

## The format of every step
Each numbered step uses this block, in this order:

1. **What we do** (the operation): one sentence.
2. **Why**: the investing idea behind the step, and where it comes from (Graham chapter, Buffett letter year, Munger). 2–3 sentences.
3. **Formula**: with every symbol defined.
4. **Substitution**: the formula with the company's actual numbers plugged in, written out like a worked derivation. For multi-year calculations, show one year in full, then a table.
5. **Result**: the number, in bold.
6. **What it means** (interpretation): what this value tells us about this company, and what a good, average or bad range looks like.
7. **Pitfall**, when relevant: how this step can mislead.
8. **Transition**: one line on how this result feeds the next step.

Keep each block tight: the explanation is there to teach, not to pad. The whole report should read like two or three pages of a worked solution, plus tables.

If the user asks for a short version (for example "short version"), drop the Why and Pitfall parts and keep the derivations.

## Ground rules
- Run all calculations in Python in the workspace. Never estimate a figure in prose. The numbers in the substitution lines must match the code output exactly.
- **Assumption ledger:** every assumption gets an ID (A1, A2, ...), a value, a reason, and a source. Later steps refer to assumptions by ID, so the user can see which conclusions rest on which assumptions.
- Flag data anomalies, such as one-off gains, accounting charges or capex surges, and explain how you handled each one.
- Record the source and the as-of date for the price and for every dataset.

## Report structure

### The opening
Verdict first, short sentences, no filler. The structure, exactly:

```
# {TICKER} — Valuation Report
{date} · {author}                      (the date alone when no author is configured)

**Bottom line:** Under my assumptions the value is about ${base} per share, against a price of
${price} (close, {price_date}): a margin of safety of {mos}%, [a phrase comparing it with Graham's
25–30% threshold]. Munger's test, buying at or below the value: [met | not met], the price is {gap}% [below | above] the value. The price implies [only] growth of {reverse_g}% a year. The main risk is [a few
words]: in that scenario the value falls to ${bear}. This is not investment advice.

**Disclosure:** (only for a ticker on the list of Anthropic's partners and competitors) I'm a model
made by Anthropic. [One sentence on the relationship.] Take the judgment calls here with a grain of
salt.

## Opening
**Step 0, quick screen: {Continue | Stop}.** Ceiling value under generous assumptions (A1 = ...,
growth ...%, M = ...): $..., ...× the price.
**What the company does:** [1–2 sentences, with one key number that shows where the money comes from]
**What's special about this case:** [2–3 sentences: how it differs, and the one question the
valuation hinges on, tied to a Graham/Buffett idea]
**Unusual event:** [only if the research found a material recent event: date, what happened, the
market's reaction; the line is left out otherwise]
```
Square brackets are written by the language model in the AI step; without it each has a plain default
(the Graham phrase is computed from the margin of safety, the main risk is the bear case's name, and
the company, special-case and event lines are left out unless a stored brief or the research supplies
them). Code fills everything else. "Only" is used before the growth only when the implied growth is
below the company's own 5-year history. There is no market-cap sentence, no "% of the market cap is a
bet" sentence, no map line and no inline citations in the opening. The words "not the fair value"
appear once in the whole report, in Step 3. Short mode keeps the whole opening.

**Step 0, the quick screen** (pure code, computed before everything else):
- A1_ceiling = max(3-year average FCF − SBC, TTM owner earnings)
- g1 = min(max(10-year revenue CAGR, 5-year operating-income CAGR), 25%); g2 = (g1 + 3%) / 2
- ceiling = DCF(A1_ceiling, g1, g2, r = 9%, M = 22) per share
- **Continue** if the ceiling is above the price, else **Stop**: the report still runs, and the verdict
  line says the screen failed. If a growth rate or the share count or net cash is missing, the line
  says it was not computed and why.
- Golden check (the NVDA fixture): A1_ceiling 147.00 → ceiling 450.13, 3.1× the price.

### Step 1: Data
Source: the Alpha Vantage connector. Load in one ToolSearch call: INCOME_STATEMENT, CASH_FLOW, BALANCE_SHEET, GLOBAL_QUOTE, EARNINGS. Use return_full_data=true and save the results to files. If an endpoint is premium-only or rate-limited, fall back to WebSearch/WebFetch: investor-relations pages, 10-K filings on SEC EDGAR, or stockanalysis.com.
Fields: 10 years of annual data plus the last 4 quarters: revenue, operating income, net income, OCF, capex, SBC, D&A, diluted shares, cash and marketable securities, total debt, equity, dividends, buybacks.
Why: value comes from cash, and history is the only evidence we have about the business's ability to produce it.

### Step 2: History (what the business has proven)
Compute and explain each item with the step format:
- FCF = OCF − CapEx, and the stricter FCF − SBC (why SBC is a real cost).
- CAGR over 5 and 10 years for revenue and FCF: (end/start)^(1/n) − 1.
- FCF margin each year, and its stability.
- ROIC proxy: operating income × (1 − 21%) / (equity + debt − cash).
- Number of years FCF declined.
- Share-count change over 10 years, and SBC as % of revenue.
- Net cash = cash − debt.
One summary table with years as columns, then a short "what the history tells us" paragraph.

### Step 3: Assumptions (where judgment enters)
Build the assumption ledger. Defaults, each with its reason:
- A1 FCF_0: average of the last 3 years, or a normalized level if capex or one-offs distort it.
- A2 g1 (years 1–5): historical FCF CAGR with a haircut, capped at 15% unless clearly justified.
- A3 g2 (years 6–10): halfway between g1 and 3%. Explain why growth fades.
- A4 r: 9% for large, stable companies; 10–12% for riskier ones. Explain the opportunity-cost idea.
- A5 M (terminal FCF multiple): 12–20 depending on moat (narrow ~14, wide ~18–20).
State plainly that this is the step where two analysts with the same data diverge.

### The revenue-margin model (a company with no positive cash flow to project)
The cash-flow model above (A1 = average owner earnings) has nothing to project for a company that
has never produced positive free cash flow (Planet Labs). Instead of refusing, the report switches
to a revenue-margin model, **automatically** when trailing-twelve-month FCF (OCF − CapEx) is ≤ 0, or
when FCF was negative in 3 or more of the last 5 fiscal years. The report says which of the two
rules fired and why the cash-flow model was not used (in Step 3 and in the notes). Everything
downstream of the cash-flow projection is unchanged: PV, terminal value, net cash, value per share,
margin of safety, sensitivity grids, scenarios, E[V], maximum buy price, decision rules and Graham.

The ledger for this model:
- A1 = TTM revenue (a fact).
- A2 = revenue growth, years 1–5. Default: the 5-year revenue CAGR with a 25% haircut.
- A3 = revenue growth, years 6–10. Default: (A2 + 3%) / 2.
- A4 = r. Default 12% (an unprofitable company).
- A5 = the terminal multiple, applied to year-10 FCF. Default 15.
- A6 = the year-10 (FCF − SBC) margin. Default 15%. The margin moves in a straight line from today's
  TTM (FCF − SBC) margin to A6 in year 10: margin_t = m_0 + (A6 − m_0) × t / 10.
- A7 = net cash, with convertible notes counted as debt (a fact).
- A8 = shares (a fact).

Projection: Revenue_t = Revenue_(t−1) × (1 + g), FCF_t = Revenue_t × margin_t. Then, as always,
PV_t = FCF_t / (1 + r)^t, TV = FCF_10 × A5, equity value = ΣPV + PV_TV + net cash, value per share =
equity value / shares.

- **Reverse DCF:** solve for the constant 10-year revenue growth that makes value = price at the A6
  margin, and for the A6 margin that makes value = price at the base growth rates.
- **Scenarios:** bear and bull change A2, A3 and A6. Defaults: bear = growth −10 points (A2 and A3)
  and a 5% margin; bull = growth +10 points and a 25% margin. In the AI step the model sets them
  from the research's risks, each with a reason.
- **Sensitivity grids:** A6 × A2 (A3 halfway between A2 and 3%) and A5 × r.
- **Always show** the price, the intrinsic value (base, bear, bull) and the margin of safety
  (value − price) / value, even when it is negative (the price above the value).
- **Golden check** (the reference Planet Labs report, fed in as overrides): A1 378.3M, A2 25%, A3 14%,
  A4 12%, A5 15, A6 15% from a −10.3% start, net cash 366.8M → base 6.30 (with 359.6M shares), reverse-DCF
  growth 28.2% and margin 28.3% at the reference price.

### Debt
The debt used in net cash is the total the company reports (`DebtLongtermAndShorttermCombinedAmount`,
`DebtInstrumentCarryingAmount`) when it reports one; only when there is no such total are current and
long-term debt added (adding them can count a part twice). Convertible notes count as debt.

### Step 4: DCF
Discounting: explain the time value of money with one concrete line (what $100 in year 10 is worth today at r).
FCF_t = FCF_(t−1) × (1+g); PV_t = FCF_t/(1+r)^t; TV = FCF_10 × M; PV_TV = TV/(1+r)^10.
Equity value = ΣPV + PV_TV + net cash. Value per share = equity value / diluted shares.
Show year 1 fully substituted, then the 10-year table. Show the terminal value's share of the total and explain why that share signals fragility. Add a 3×3 sensitivity grid (g1 × r), and explain what it teaches: which input matters most for this company.

### Step 5: Margin of safety
Margin of safety = (value − price) / value. Graham's threshold: at least 25–30%. Explain why (Intelligent Investor ch. 20: room for error in the assumptions).

### Step 6: Reverse DCF (what the market believes)
Solve for the constant 10-year FCF growth that makes value = price, using the same A4 and A5. Show the solving logic. Compare the result to the 5- and 10-year historical CAGR, and say in words what the market must believe.

### Step 7: Munger inversion (what could go wrong)
- Research company-specific risks: the latest 10-K risk factors, recent earnings calls and news. Pick the 3–5 that matter most.
- For each risk, a table row: risk → the assumption it hits (A1–A5) → its value if the risk materializes → why.
- Three scenarios (bear, base, bull), each a DCF with its own values. Show the inputs and the result.
- Default probabilities are 25/50/25. Mark them clearly as placeholders for the user to change.
- E[V] = Σ p×V. Maximum buy price = E[V] × 0.7. Downside = (price − V_bear)/price. Upside = (V_bull − price)/price. Ratio = (V_bull − price)/(price − V_bear).
- Decision rules, each checked pass/fail with the numbers: price below the maximum buy price; bear-case loss tolerable (ideally V_bear near the price); ratio of 2 or more; cheap only in the bull case means not cheap.
Explain how inversion and the reverse DCF complement each other: one sets the bar, the other asks what knocks you below it.

### Step 8: Moat (will the history repeat?)
- Quantitative evidence: ROIC above ~15% sustained over 10 years, stable or rising margins, pricing power. Tie this back to Step 2.
- Sources: network effects, switching costs, cost advantage, intangibles and brand, efficient scale. For each one that applies, give concrete evidence.
- Threats that could erode it.
- Rating: none / narrow / wide, with reasoning. Show Morningstar's rating as a second opinion if it is findable.
Explain how the moat rating justifies (or not) assumptions A2, A3 and A5.

### Step 9: Management and capital allocation
Buybacks (at what prices relative to the Step 4 value), dilution, debt trend, SBC burden, acquisitions. Buffett's test: does each retained dollar create at least a dollar of market value? Compute it where the data allows.

### Step 10: Graham defensive-investor check (The Intelligent Investor, ch. 14)
Adequate size; strong financial condition; earnings positive in each of the last 10 years; uninterrupted dividends for 20 years; EPS growth of at least 33% over 10 years (3-year averages at both ends); P/E below 15 on 3-year average earnings; P/E × P/B below 22.5. Pass/fail for each, with the numbers. Explain why Graham chose each criterion, and why most modern growth companies fail them.

### Step 11: Summary
- One paragraph that walks the chain back: price vs. value range, what the market believes vs. history, the moat's support for the assumptions, and the decision rules.
- **The assumptions that move the result:** the 3 assumptions with the largest effect on value, with the size of each effect.
- **Practice questions:** 2–3 short questions that build intuition about this company. For example: "if gross margin dropped 5 points, which assumption changes, and by roughly how much?" Offer to check the user's answers.
- Ask what the user believes about the key assumptions, and offer to rerun with their numbers.

### Appendix: glossary
Short definitions of every term used, so each report stands on its own.

## Output
Create the report as a doc (the Docs artifact type when available, otherwise a Markdown file). Use headings per step, tables for the numbers, and formulas in code formatting. If a claude.ai Project is attached, also save a copy there as claude/reports/<TICKER>-<YYYY-MM-DD>.md. In chat, reply with a 3–4 line summary and the link.