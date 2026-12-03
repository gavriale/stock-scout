---
name: "stock-valuation-report"
description: "Use when the user gives a stock ticker and asks for a valuation report or analysis: a step-by-step worked solution (history, DCF, reverse DCF, Munger inversion, moat, Graham) that teaches as it computes, in Hebrew."
---

# Stock valuation report: a worked solution

## The mental model
The user is learning value investing (Graham, Buffett, Munger) and wants to build intuition through repetition. Write the report like a fully worked solution to a hard math problem. Every number is derived on the page, and every step says what it does, why it is done, and what its result means. A reader should be able to follow the chain from raw data to conclusion and re-derive any number by hand.

The report gives numbers, but its real product is understanding. Never present the output as "the fair value". Present it as "the value under these assumptions".

Language: Hebrew. Keep tickers, formulas, symbols and standard terms (FCF, ROIC, CAGR, DCF) in English. Not investment advice: say so once, briefly. If the company is Anthropic, or a major partner or competitor of Anthropic, disclose that Claude is made by Anthropic.

## The format of every step
Each numbered step uses this block, in this order:

1. **מה עושים** (the operation): one sentence.
2. **למה** (why): the investing idea behind the step, and where it comes from (Graham chapter, Buffett letter year, Munger). 2–3 sentences.
3. **הנוסחה** (the formula): with every symbol defined.
4. **הצבה** (substitution): the formula with the company's actual numbers plugged in, written out like a worked derivation. For multi-year calculations, show one year in full, then a table.
5. **תוצאה** (result): the number, in bold.
6. **מה זה אומר** (interpretation): what this value tells us about this company, and what a good, average or bad range looks like.
7. **מלכודת** (pitfall), when relevant: how this step can mislead.
8. **מעבר** (transition): one line on how this result feeds the next step.

Keep each block tight: the explanation is there to teach, not to pad. The whole report should read like two or three pages of a worked solution, plus tables.

If the user asks for a short version (for example "מקוצר"), drop the למה and מלכודת parts and keep the derivations.

## Ground rules
- Run all calculations in Python in the workspace. Never estimate a figure in prose. The numbers in the substitution lines must match the code output exactly.
- **Assumption ledger:** every assumption gets an ID (A1, A2, ...), a value, a reason, and a source. Later steps refer to assumptions by ID, so the user can see which conclusions rest on which assumptions.
- Flag data anomalies, such as one-off gains, accounting charges or capex surges, and explain how you handled each one.
- Record the source and the as-of date for the price and for every dataset.

## Report structure

### Opening: the map
A short flow line showing the chain and what each step hands to the next:
data → history → assumptions → DCF → margin of safety → reverse DCF → inversion → moat → management → Graham → summary.
Then one paragraph: what the company does and how it makes money.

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
- **ההנחות שמזיזות את התוצאה:** the 3 assumptions with the largest effect on value, with the size of each effect.
- **שאלות לתרגול:** 2–3 short questions that build intuition about this company. For example: "if gross margin dropped 5 points, which assumption changes, and by roughly how much?" Offer to check the user's answers.
- Ask what the user believes about the key assumptions, and offer to rerun with their numbers.

### Appendix: glossary
Short definitions of every term used, so each report stands on its own.

## Output
Create the report as a doc (the Docs artifact type when available, otherwise a Markdown file). Use headings per step, tables for the numbers, and formulas in code formatting. If a claude.ai Project is attached, also save a copy there as claude/reports/<TICKER>-<YYYY-MM-DD>.md. In chat, reply with a 3–4 line summary and the link.