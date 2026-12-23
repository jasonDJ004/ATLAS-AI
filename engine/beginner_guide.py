"""Plain-English learn-while-reading layer for ATLAS-AI.

Pure standard library (zero external packages, zero network calls, zero secrets).
Aligns with `.agents/rules/plain-language-ui.md`: optimize clarity for Indian
equity beginners without hiding risks, exact INR numbers, or data-delay warnings.
Research only — never claims guaranteed profits or issues trade orders.
"""

from __future__ import annotations

import html
import math
import re
from typing import Any

VALID_CATEGORIES: frozenset[str] = frozenset(
    {"chart", "risk", "valuation", "financials", "tax_trade", "macro"}
)

GLOSSARY: dict[str, dict[str, str]] = {
    # ---------- Chart & Price Action ----------
    "support": {
        "term": "Support (S1)",
        "plain_label": "Price Floor",
        "one_line_meaning": "A recent lower price zone where buyers have often stepped in to slow a fall.",
        "example_inr": "If a stock bounced near ₹240 over the last 20 completed trading days, ₹240 acts as a rough Price Floor — not a guarantee.",
        "why_it_matters": "Helps you measure potential downside to a recent floor, though bad news can break right through it.",
        "category": "chart",
    },
    "resistance": {
        "term": "Resistance (R1)",
        "plain_label": "Price Ceiling",
        "one_line_meaning": "A recent upper price zone where sellers have often taken profit and slowed a rally.",
        "example_inr": "If a stock stalled near ₹300 over the prior 20 completed sessions, ₹300 acts as a rough Price Ceiling.",
        "why_it_matters": "Stops beginners from chasing prices right beneath a crowded ceiling where upside may be limited.",
        "category": "chart",
    },
    "vwap": {
        "term": "VWAP",
        "plain_label": "Average Traded Price",
        "one_line_meaning": "Volume-Weighted Average Price: the day's average share price giving heavier weight to bigger trades.",
        "example_inr": "If 900 shares traded at ₹100 and 100 shares at ₹110, VWAP is ₹101 — closer to where real money changed hands.",
        "why_it_matters": "Shows whether the current price is above or below the typical price paid by today's buyers.",
        "category": "chart",
    },
    "fibonacci": {
        "term": "Fibonacci Retracement",
        "plain_label": "Pullback Checkpoint Levels",
        "one_line_meaning": "Common percentage pullback marks (38.2%, 50%, 61.8%) inside a past price swing that traders watch.",
        "example_inr": "After a rally from ₹100 to ₹200, a 50% pullback checkpoint sits at ₹150 and 61.8% sits at ₹138.20.",
        "why_it_matters": "These are crowd-watched reference zones, not magic laws — always pair them with fundamentals and volume.",
        "category": "chart",
    },
    "reward_risk": {
        "term": "Reward/Risk (R:R)",
        "plain_label": "Potential Gain vs Drop",
        "one_line_meaning": "Rupees of upside to the Price Ceiling for every ₹1 of downside risk to the Price Floor.",
        "example_inr": "At ₹260 with Floor ₹240 (₹20 risk) and Ceiling ₹300 (₹40 upside), Potential Gain vs Drop is 2.0×.",
        "why_it_matters": "Taking trades with small upside and large downside makes it hard to recover from normal losing streaks.",
        "category": "chart",
    },
    "rsi14": {
        "term": "RSI(14)",
        "plain_label": "Speed / Stretch Meter",
        "one_line_meaning": "A 0-to-100 gauge of the last 14 days of price speed: above 70 means stretched high, below 30 means stretched low.",
        "example_inr": "A stock jumping from ₹100 to ₹145 in two weeks can push RSI(14) above 75 — fast moves often pause or pull back.",
        "why_it_matters": "Warns against chasing overheating rallies, while reminding you a low reading can stay low during real trouble.",
        "category": "chart",
    },
    "macd": {
        "term": "MACD",
        "plain_label": "Trend Speed Shift",
        "one_line_meaning": "Compares a faster moving average (12-day) with a slower one (26-day) to spot momentum speeding up or fading.",
        "example_inr": "If a stock drifts from ₹500 to ₹530 while MACD turns down from +12 to +6, upward speed may be cooling.",
        "why_it_matters": "Helps confirm whether a move is gaining strength, though it always reacts after prices have already moved.",
        "category": "chart",
    },
    "bollinger_bands": {
        "term": "Bollinger Bands",
        "plain_label": "Normal Swing Channel",
        "one_line_meaning": "Upper and lower bands around the 20-day average price that widen when swings grow and narrow when calm.",
        "example_inr": "With a 20-day average of ₹200 and typical spread of ₹10, the Normal Swing Channel spans roughly ₹180 to ₹220.",
        "why_it_matters": "Highlights unusually stretched prices and quiet squeezes before bigger moves — without predicting direction.",
        "category": "chart",
    },
    "sma": {
        "term": "SMA (Simple Moving Average)",
        "plain_label": "Flat Average Price Line",
        "one_line_meaning": "Plain equal-weight average of the last N closing prices (commonly 20, 50, or 200 trading days).",
        "example_inr": "If the last 20 daily closes averaged ₹415, then SMA(20) is ₹415; price above it hints at a recent uptrend.",
        "why_it_matters": "Smooths out noisy daily jumps so you can see the broader direction instead of reacting to one bad afternoon.",
        "category": "chart",
    },
    "ema": {
        "term": "EMA (Exponential Moving Average)",
        "plain_label": "Fresh-Weighted Average Price",
        "one_line_meaning": "A moving average that reacts faster because recent closing prices carry more weight than older ones.",
        "example_inr": "After an earnings jump from ₹300 to ₹340, EMA(20) rises toward ₹340 sooner than SMA(20).",
        "why_it_matters": "Spots turning points earlier than a flat average, at the cost of more false alarms in choppy sideways markets.",
        "category": "chart",
    },
    "atr14": {
        "term": "ATR(14)",
        "plain_label": "Typical Daily Rupee Move",
        "one_line_meaning": "Average True Range over 14 sessions: how many rupees a stock typically travels from low to high in a day.",
        "example_inr": "An ATR(14) of ₹12 on a ₹240 stock means normal daily swings of about 5% — including overnight gaps.",
        "why_it_matters": "Sets realistic expectations so ordinary daily noise doesn't panic you into poor timing.",
        "category": "chart",
    },
    # ---------- Risk & Simulation ----------
    "volatility": {
        "term": "Annualized Volatility",
        "plain_label": "Yearly Price Swing",
        "one_line_meaning": "Measures how widely a stock's price typically bounces up and down over a full year.",
        "example_inr": "A ₹1,00,000 position with 40% Yearly Price Swing can easily swing ₹40,000 up or down in a normal rough year.",
        "why_it_matters": "Bigger swings demand smaller position sizes and stronger patience, even when the company story sounds exciting.",
        "category": "risk",
    },
    "max_drawdown": {
        "term": "Max Drawdown (MaxDD)",
        "plain_label": "Biggest Past Drop",
        "one_line_meaning": "The worst peak-to-bottom percentage fall recorded during the period analyzed.",
        "example_inr": "A ₹1,00,000 investment dropping −33.5% falls to ₹66,500 and needs a +50.4% climb just to get back to ₹1,00,000.",
        "why_it_matters": "Shows the real pain test you would have endured in hindsight — and future drops can always be worse.",
        "category": "risk",
    },
    "var95": {
        "term": "VaR 95%",
        "plain_label": "Bad-Year Loss (1-in-20)",
        "one_line_meaning": "The loss threshold exceeded only in the worst 5% (roughly 1-in-20) of simulated scenarios.",
        "example_inr": "A VaR 95% of ₹35,000 on ₹1,00,000 means 19 of 20 modeled years do better than −₹35,000, and 1 does worse.",
        "why_it_matters": "Marks where a bad outcome begins, though it does not tell you how deep losses go past that line.",
        "category": "risk",
    },
    "es95": {
        "term": "ES 95% (Expected Shortfall)",
        "plain_label": "Worst-Case Avg Loss (Worst 5%)",
        "one_line_meaning": "Average rupee loss inside the worst 5% of simulated outcomes — worse than VaR 95% by design.",
        "example_inr": "If the worst 5% of outcomes on ₹1,00,000 lose between ₹35,000 and ₹65,000, ES 95% might average ₹46,000.",
        "why_it_matters": "Tells you how painful a truly bad stretch feels on average, rather than stopping at the edge of the cliff.",
        "category": "risk",
    },
    "es99": {
        "term": "ES 99% (Expected Shortfall)",
        "plain_label": "Worst-Case Avg Loss (Worst 1%)",
        "one_line_meaning": "Average rupee loss inside the extreme worst 1% (1-in-100) of simulated crash outcomes.",
        "example_inr": "On a volatile ₹1,00,000 small-cap bet, ES 99% can reach ₹65,000–₹80,000 when sudden negative jumps hit.",
        "why_it_matters": "Stress-tests whether you could still pay bills and stay calm if a rare severe crash hits your holding.",
        "category": "risk",
    },
    "gaussian_gbm": {
        "term": "Gaussian GBM",
        "plain_label": "Normal-Market Model",
        "one_line_meaning": "Standard bell-curve forecast assuming smooth daily moves and ignoring sudden crashes or lower circuits.",
        "example_inr": "A Normal-Market Model may estimate a ₹1,00,000 stock rarely drops beyond ₹30,000, missing a surprise −50% gap.",
        "why_it_matters": "Useful as a gentle baseline, but trusting it alone understates real-world Indian equity crash risk.",
        "category": "risk",
    },
    "student_t_jump": {
        "term": "Student-t + Jump-Diffusion",
        "plain_label": "Crash-Aware Model",
        "one_line_meaning": "A stress simulation that allows fatter crash tails and sudden overnight bad-news gaps.",
        "example_inr": "On ₹1,00,000 with fat tails and gap jumps, Crash-Aware Worst-Case Avg Loss often runs much larger than a bell curve.",
        "why_it_matters": "Matches how real stocks actually behave around earnings shocks, regulation news, and lower-circuit panics.",
        "category": "risk",
    },
    "sharpe": {
        "term": "Sharpe Ratio",
        "plain_label": "Return per Risk",
        "one_line_meaning": "Extra return earned above a safe cash rate for every unit of total up-and-down price swing.",
        "example_inr": "Two funds both returning ₹14,000 on ₹1,00,000: the calmer one has a higher Return per Risk than the rollercoaster.",
        "why_it_matters": "Separates steady compounding from lucky wild bets, though short histories make Sharpe very noisy.",
        "category": "risk",
    },
    "sortino": {
        "term": "Sortino Ratio",
        "plain_label": "Return per Bad Swing",
        "one_line_meaning": "Like Sharpe, except it penalizes only harmful downward swings rather than happy upward spikes.",
        "example_inr": "A stock that jumps +₹15,000 quickly but rarely drops below ₹1,00,000 looks stronger on Sortino than on Sharpe.",
        "why_it_matters": "Matches how investors actually feel: upside surprises are welcome, downside crashes are what hurt.",
        "category": "risk",
    },
    "beta": {
        "term": "Beta",
        "plain_label": "Market-Move Sensitivity",
        "one_line_meaning": "How sharply a stock tends to move when Nifty 50 rises or falls 1%.",
        "example_inr": "With Beta 1.5, a ₹1,00,000 stock often moves ~₹15,000 when Nifty swings 10% (though single-stock news can break this).",
        "why_it_matters": "High-Beta stocks amplify both rallies and crashes, while low-Beta stocks can still fall steeply on company trouble.",
        "category": "risk",
    },
    "hhi": {
        "term": "HHI (Herfindahl-Hirschman Index)",
        "plain_label": "Concentration Score",
        "one_line_meaning": "Adds up squared portfolio weights to measure how heavily your money sits in just a few stocks.",
        "example_inr": "Putting ₹1,00,000 in 1 stock gives the maximum score (10,000); spreading evenly across 10 stocks lowers it to 1,000.",
        "why_it_matters": "Quantifies the 'eggs in one basket' danger so one bad surprise cannot wreck your whole portfolio.",
        "category": "risk",
    },
    "adv_exit_days": {
        "term": "ADV / Exit Days",
        "plain_label": "Days to Sell Safely",
        "one_line_meaning": "Estimated trading sessions needed to sell your stake at 10% of normal daily traded value without crushing price.",
        "example_inr": "Selling ₹50,00,000 in a small-cap trading ₹25,00,000/day at 10% participation takes roughly 20 sessions to exit calmly.",
        "why_it_matters": "In a panic, buyers vanish — illiquid small stocks can trap money or force painful discounts.",
        "category": "risk",
    },
    # ---------- Valuation ----------
    "pe_ratio": {
        "term": "P/E Multiple",
        "plain_label": "Years of Profit Paid",
        "one_line_meaning": "Share price divided by yearly profit per share (EPS) — how many years of today's profit you pay upfront.",
        "example_inr": "A ₹300 stock earning ₹15 profit per share trades at 20× Years of Profit Paid (a 5% earnings yield).",
        "why_it_matters": "Low P/E can mean cheap OR shrinking business; high P/E demands fast future growth to justify the price.",
        "category": "valuation",
    },
    "ps_ratio": {
        "term": "P/S Multiple",
        "plain_label": "Years of Sales Paid",
        "one_line_meaning": "Company market value divided by annual revenue — used when profits are thin, temporary, or still growing.",
        "example_inr": "If a company is valued at ₹1,000 crore with ₹200 crore yearly sales, investors pay 5× Years of Sales Paid.",
        "why_it_matters": "Sales do not equal cash in hand; a low-margin business deserves a much lower P/S than a high-margin one.",
        "category": "valuation",
    },
    "ev_ebitda": {
        "term": "EV / EBITDA",
        "plain_label": "Whole-Company Cash Profit Price",
        "one_line_meaning": "Total business value (shares + debt − cash) divided by core operating profit before debt, tax, and depreciation.",
        "example_inr": "A firm with ₹800 cr shares, ₹250 cr debt, ₹50 cr cash (EV ₹1,000 cr) and ₹100 cr EBITDA trades at 10× EV/EBITDA.",
        "why_it_matters": "Fairer than P/E when comparing debt-heavy firms against debt-free peers in factories, telecom, or cement.",
        "category": "valuation",
    },
    "dcf": {
        "term": "DCF (Discounted Cash Flow)",
        "plain_label": "Future Cash Value Estimate",
        "one_line_meaning": "Values a company by adding up all leftover cash it may generate in future years, adjusted back to today's rupees.",
        "example_inr": "₹100 received 5 years from now is worth only ~₹57 today if you demand a 12% yearly return for waiting and risk.",
        "why_it_matters": "Grounds price in real cash instead of hype — though tiny tweaks to growth assumptions swing the answer hugely.",
        "category": "valuation",
    },
    "reverse_dcf": {
        "term": "Reverse DCF",
        "plain_label": "Growth Priced In Today",
        "one_line_meaning": "Works backwards from today's share price to ask how fast cash flows must grow just to break even on expectations.",
        "example_inr": "If a stock's price implies 28% yearly cash growth for 5 straight years, even good 15% growth could still drop the share.",
        "why_it_matters": "Replaces guessing 'what is it worth?' with the sharper question: 'do I believe what the market already assumes?'",
        "category": "valuation",
    },
    "dividend_yield": {
        "term": "Dividend Yield",
        "plain_label": "Yearly Cash Payout %",
        "one_line_meaning": "Annual cash dividend per share divided by today's share price — the cash income you get just for holding.",
        "example_inr": "A ₹200 share paying ₹8 dividend per year yields 4% (₹4,000/year on ₹1,00,000 before income tax).",
        "why_it_matters": "Provides steady cushion in mature businesses, but an unusually high yield can warn the dividend may be cut.",
        "category": "valuation",
    },
    # ---------- Financials & Forensics ----------
    "piotroski_f": {
        "term": "Piotroski F-Score",
        "plain_label": "9-Point Business Health Check",
        "one_line_meaning": "Scores a company from 0 to 9 on improving profits, safer debt/cash, and rising efficiency year over year.",
        "example_inr": "A firm earning ₹50 cr with rising cash, falling debt, and no new share dilution typically scores 7–9 (healthy trend).",
        "why_it_matters": "Quickly spots strengthening value stocks versus weak 'cheap for a reason' traps (not built for banks/NBFCs).",
        "category": "financials",
    },
    "altman_z": {
        "term": "Altman Z-Score",
        "plain_label": "Bankruptcy Stress Gauge",
        "one_line_meaning": "Combines debt, cash cushion, profit, and size to sort non-financial companies into Safe (>2.99), Grey, or Distress (<1.81).",
        "example_inr": "If ₹400 cr of loans crush ₹50 cr of assets buffer and weak earnings, Z-Score slips below 1.81 (Distress zone).",
        "why_it_matters": "Acts as an early warning light for heavy balance-sheet trouble — always verify manually against latest filings.",
        "category": "financials",
    },
    "beneish_m": {
        "term": "Beneish M-Score",
        "plain_label": "Aggressive Accounting Alert",
        "one_line_meaning": "Statistical screen comparing sales, receivables, and accruals to flag possible earnings dressing (above −1.78).",
        "example_inr": "If reported profit jumps ₹30 cr while unpaid customer bills jump ₹60 cr, the M-Score can cross −1.78 and wave a red flag.",
        "why_it_matters": "It is a screening alert, never proof of fraud — it tells you to read footnotes and cash flows extra closely.",
        "category": "financials",
    },
    "ocf": {
        "term": "OCF (Operating Cash Flow)",
        "plain_label": "Real Cash Earned",
        "one_line_meaning": "Actual cash collected into the bank from day-to-day business after paying suppliers, staff, and taxes.",
        "example_inr": "If a firm reports ₹20 cr paper profit but Real Cash Earned is −₹10 cr, cash is stuck in unpaid bills or unsold stock.",
        "why_it_matters": "Accounting profits can be polished; real bank cash pays salaries, reduces loans, and funds growth honestly.",
        "category": "financials",
    },
    "fcf": {
        "term": "FCF (Free Cash Flow)",
        "plain_label": "Leftover Cash",
        "one_line_meaning": "Real Cash Earned (OCF) minus factory, machine, and upkeep spending (Capex) — cash truly free for owners.",
        "example_inr": "₹50 cr earned from operations minus ₹30 cr spent on new machines leaves ₹20 cr Leftover Cash for debt cuts or dividends.",
        "why_it_matters": "Businesses that generate positive Leftover Cash year after year don't have to keep begging markets for new money.",
        "category": "financials",
    },
    "ebitda_margin": {
        "term": "EBITDA Margin",
        "plain_label": "Operating Profit %",
        "one_line_meaning": "Percentage of sales kept as core operating profit before loan interest, income tax, and depreciation.",
        "example_inr": "On ₹100 of sales, a 18% Operating Profit % means ₹18 stays after raw materials, wages, and running expenses.",
        "why_it_matters": "Rising margins hint at pricing power or efficiency; shrinking margins warn of fierce competition or rising input costs.",
        "category": "financials",
    },
    "dilution": {
        "term": "Share Dilution",
        "plain_label": "Extra Shares Effect",
        "one_line_meaning": "Issuing new shares expands total share count so each existing share owns a smaller slice of company profits.",
        "example_inr": "If ₹100 cr profit is split across 11 cr shares instead of 10 cr (+10% dilution), profit per share drops from ₹10.00 to ₹9.09.",
        "why_it_matters": "Even fast-growing companies can hurt existing shareholders if they constantly print extra shares to raise cash.",
        "category": "financials",
    },
    "warrants": {
        "term": "Convertible Warrants",
        "plain_label": "Future Share Coupons",
        "one_line_meaning": "Contracts letting holders pay a set price later (often 25% upfront, 75% on conversion) to turn coupons into new shares.",
        "example_inr": "Converting warrants for ₹250 cr adds fresh cash to the firm but creates new shares that dilute current holders.",
        "why_it_matters": "Creates an overhang: holders may convert and sell after rallies, capping upside until dilution is absorbed.",
        "category": "financials",
    },
    "debt_equity": {
        "term": "Debt-to-Equity (D/E)",
        "plain_label": "Borrowed vs Own Money",
        "one_line_meaning": "Total loans divided by shareholders' own equity — shows how heavily the business leans on lenders.",
        "example_inr": "₹150 cr debt against ₹100 cr equity means D/E of 1.5× (₹1.50 borrowed for every ₹1 of owner capital).",
        "why_it_matters": "High debt turns a mild business slowdown into a cash crunch; note banks and NBFCs use different capital ratios.",
        "category": "financials",
    },
    "promoter_pledge": {
        "term": "Promoter Share Pledge",
        "plain_label": "Founders' Mortgaged Shares",
        "one_line_meaning": "Percentage of founders' own shareholding pledged as loan collateral to banks or lenders.",
        "example_inr": "If founders pledge 40% of shares for ₹50 cr loans, a sharp price fall can trigger forced lender selling on the open market.",
        "why_it_matters": "Even strong operating businesses can suffer waterfall crashes if pledged shares are dumped during market panics.",
        "category": "financials",
    },
    # ---------- Corporate Actions, Tax & Trading ----------
    "bonus_split": {
        "term": "Bonus Issue / Stock Split",
        "plain_label": "Slicing the Same Pizza",
        "one_line_meaning": "Gives you more shares at a proportionally lower price — your total rupee value does not magically increase.",
        "example_inr": "In a 1:1 bonus, 10 shares at ₹200 (₹2,000) become 20 shares at ₹100 (still ₹2,000); old charts must be adjusted!",
        "why_it_matters": "Unadjusted price cliffs trick charts into thinking a stock crashed −50% or −90% when it simply split.",
        "category": "tax_trade",
    },
    "stcg": {
        "term": "STCG (Short-Term Capital Gains)",
        "plain_label": "Short-Term Profit Tax",
        "one_line_meaning": "Post-FY24 Indian listed equity delivery tax: 20% flat tax on profits from shares sold within 365 days.",
        "example_inr": "Buying ₹1,00,000 of shares and selling after 6 months for ₹1,20,000 gives ₹20,000 gain — about ₹4,000 STCG tax before cess/fees.",
        "why_it_matters": "Frequent trading leaks returns to taxes and brokerage; always confirm final liability with a qualified CA.",
        "category": "tax_trade",
    },
    "ltcg": {
        "term": "LTCG (Long-Term Capital Gains)",
        "plain_label": "Long-Term Profit Tax",
        "one_line_meaning": "Post-FY24 Indian listed equity delivery tax: 12.5% on yearly profits above ₹1,25,000 when held 365+ days.",
        "example_inr": "A ₹1,75,000 long-term profit uses the ₹1,25,000 exemption; only the extra ₹50,000 is taxed at 12.5% (~₹6,250 before cess).",
        "why_it_matters": "Patient holding keeps significantly more rupees compounding; verify exact rules and AIS/Form 26AS with a CA.",
        "category": "tax_trade",
    },
    "sip": {
        "term": "SIP (Systematic Investment Plan)",
        "plain_label": "Fixed Monthly Investing",
        "one_line_meaning": "Investing a steady rupee amount on a regular schedule instead of putting your entire budget in on one day.",
        "example_inr": "Investing ₹10,000/month over 6 months deploys ₹60,000 gradually, buying more shares during dips and fewer at peaks.",
        "why_it_matters": "Reduces regret and drawdown pain from unlucky timing — though in straight-up bull markets lump sum can finish ahead.",
        "category": "tax_trade",
    },
    "backtest": {
        "term": "PIT Backtest",
        "plain_label": "Past Strategy Test",
        "one_line_meaning": "Tests a trading rule on past prices using only data known on each day (no peeking ahead) plus realistic fees.",
        "example_inr": "Testing a rule on ₹1,00,000 with brokerage and STT shows whether it survived past crashes — not that it must work next year.",
        "why_it_matters": "Prevents falling for pretty hindsight rules; past returns never guarantee future profits.",
        "category": "tax_trade",
    },
    # ---------- Macro ----------
    "regime": {
        "term": "Market Regime",
        "plain_label": "Overall Market Mood",
        "one_line_meaning": "Classifies the broad environment (Risk-On, Neutral, Risk-Off, or Stress) using Nifty trend, India VIX, USD/INR, and yields.",
        "example_inr": "When Nifty drops below trend and India VIX spikes, even a ₹1,00,000 stake in a good company faces stronger headwinds.",
        "why_it_matters": "Tells you whether the tide is helping or fighting you, helping keep risk sizes sensible during stormy stretches.",
        "category": "macro",
    },
}


def _norm_token(raw: Any) -> str:
    """Lowercase and strip punctuation/separators for alias matching."""
    text = str(raw or "").strip().lower()
    if not text:
        return ""
    return re.sub(r"[^a-z0-9]+", "", text)


# Maps normalized aliases -> canonical GLOSSARY key
_ALIAS_INDEX: dict[str, str] = {}


def _register_aliases() -> None:
    mapping: dict[str, tuple[str, ...]] = {
        "support": ("support", "s1", "price floor", "floor", "support (s1)", "20d support", "20-day support"),
        "resistance": ("resistance", "r1", "price ceiling", "ceiling", "resistance (r1)", "20d resistance", "20-day resistance"),
        "vwap": ("vwap", "volume weighted average price", "average traded price"),
        "fibonacci": ("fibonacci", "fib", "fibonacci retracement", "retracement", "pullback checkpoint"),
        "reward_risk": ("reward_risk", "reward/risk", "reward to risk", "r:r", "rr", "r/r", "reward risk", "potential gain vs drop"),
        "rsi14": ("rsi14", "rsi", "rsi(14)", "rsi-14", "rsi 14", "speed / stretch meter", "stretch meter"),
        "macd": ("macd", "moving average convergence divergence", "trend speed shift"),
        "bollinger_bands": ("bollinger_bands", "bollinger", "bollinger band", "bb", "normal swing channel"),
        "sma": ("sma", "sma20", "sma50", "sma200", "sma(20)", "sma(50)", "sma(200)", "simple moving average", "flat average price line"),
        "ema": ("ema", "ema12", "ema20", "ema26", "ema50", "exponential moving average", "fresh-weighted average price"),
        "atr14": ("atr14", "atr", "atr(14)", "atr-14", "average true range", "typical daily rupee move"),
        "volatility": ("volatility", "ann_vol", "ann_vol_pct", "annualized volatility", "yearly price swing", "vol"),
        "max_drawdown": ("max_drawdown", "max_drawdown_pct", "maxdd", "max dd", "max drawdown", "biggest past drop", "drawdown"),
        "var95": ("var95", "var 95", "var 95%", "var_95", "value at risk", "bad-year loss"),
        "es95": ("es95", "es 95", "es 95%", "es_95", "expected shortfall 95", "expected shortfall", "cvar 95", "cvar95", "worst-case avg loss"),
        "es99": ("es99", "es 99", "es 99%", "es_99", "expected shortfall 99", "cvar 99", "cvar99"),
        "gaussian_gbm": ("gaussian_gbm", "gaussian gbm", "gbm", "normal-market model", "normal market model", "bell curve"),
        "student_t_jump": ("student_t_jump", "student-t", "student t", "jump-diffusion", "jump diffusion", "student-t + jump-diffusion", "fat tail", "fat-tail", "crash-aware model"),
        "sharpe": ("sharpe", "sharpe ratio", "return per risk"),
        "sortino": ("sortino", "sortino ratio", "return per bad swing"),
        "beta": ("beta", "market-move sensitivity"),
        "hhi": ("hhi", "herfindahl", "herfindahl-hirschman index", "concentration score"),
        "adv_exit_days": ("adv_exit_days", "adv", "exit days", "exit_days", "exit_days_median", "trading days to exit", "days to sell safely", "average daily volume"),
        "pe_ratio": ("pe_ratio", "pe", "p/e", "p/e ratio", "p/e multiple", "pe multiple", "years of profit paid"),
        "ps_ratio": ("ps_ratio", "ps", "p/s", "p/s ratio", "p/s multiple", "ps multiple", "price to sales", "years of sales paid"),
        "ev_ebitda": ("ev_ebitda", "ev/ebitda", "ev ebitda", "enterprise value to ebitda"),
        "dcf": ("dcf", "discounted cash flow", "future cash value estimate"),
        "reverse_dcf": ("reverse_dcf", "reverse dcf", "implied growth", "growth priced in today"),
        "dividend_yield": ("dividend_yield", "div yield", "dividend yield", "yearly cash payout"),
        "piotroski_f": ("piotroski_f", "piotroski", "f-score", "f score", "piotroski f-score", "piotroski f"),
        "altman_z": ("altman_z", "altman", "z-score", "z score", "altman z-score", "altman z"),
        "beneish_m": ("beneish_m", "beneish", "m-score", "m score", "beneish m-score", "beneish m"),
        "ocf": ("ocf", "operating cash flow", "real cash earned", "cash from operations"),
        "fcf": ("fcf", "free cash flow", "leftover cash"),
        "ebitda_margin": ("ebitda_margin", "ebitda margin", "ebitda", "operating profit %", "operating profit margin"),
        "dilution": ("dilution", "dilution_pct", "share dilution", "extra shares effect"),
        "warrants": ("warrants", "convertible warrants", "future share coupons"),
        "debt_equity": ("debt_equity", "d/e", "de ratio", "debt/equity", "debt to equity", "borrowed vs own money"),
        "promoter_pledge": ("promoter_pledge", "promoter_pledge_pct", "pledge", "pledge_pct", "promoter share pledge", "pledged shares"),
        "bonus_split": ("bonus_split", "bonus", "split", "stock split", "bonus issue", "bonus/split", "bonus issue / stock split"),
        "stcg": ("stcg", "short-term capital gains", "short term capital gains", "short-term profit tax"),
        "ltcg": ("ltcg", "long-term capital gains", "long term capital gains", "long-term profit tax"),
        "sip": ("sip", "systematic investment plan", "fixed monthly investing"),
        "backtest": ("backtest", "pit backtest", "pit_backtest", "point-in-time backtest", "past strategy test"),
        "regime": ("regime", "market regime", "market mood", "overall market mood"),
    }
    for key, aliases in mapping.items():
        if key not in GLOSSARY:
            continue
        _ALIAS_INDEX[_norm_token(key)] = key
        _ALIAS_INDEX[_norm_token(GLOSSARY[key]["term"])] = key
        _ALIAS_INDEX[_norm_token(GLOSSARY[key]["plain_label"])] = key
        for alias in aliases:
            norm = _norm_token(alias)
            if norm:
                _ALIAS_INDEX[norm] = key


_register_aliases()


def translate_label(term: str) -> dict[str, str]:
    """Case-insensitive alias-aware glossary lookup with safe fallback."""
    original = str(term).strip() if term is not None else ""
    if not original:
        return {
            "term": "Unknown Term",
            "plain_label": "Unknown Term",
            "one_line_meaning": "No label was supplied to look up.",
            "example_inr": "Provide a finance term such as P/E, S1, MaxDD, or VWAP to see a rupee example.",
            "why_it_matters": "Checking clear definitions helps prevent misreading risk or valuation numbers.",
            "category": "general",
        }

    key = _ALIAS_INDEX.get(_norm_token(original))
    if key is not None and key in GLOSSARY:
        return dict(GLOSSARY[key])

    return {
        "term": original,
        "plain_label": original,
        "one_line_meaning": f"'{original}' is not yet in the beginner glossary — verify its exact definition in official filings or docs.",
        "example_inr": "No rupee example is available until this term is verified.",
        "why_it_matters": "Never act on an unfamiliar metric without checking what unit it uses and what could go wrong.",
        "category": "general",
    }


def _clean_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _fmt_inr(val: float | None, decimals: int = 2) -> str:
    if val is None or not math.isfinite(val):
        return "n/a"
    sign = "−" if val < 0 else ""
    return f"{sign}₹{abs(val):,.{decimals}f}"


def _recovery_needed_pct(drop_abs_pct: float) -> float | None:
    if not math.isfinite(drop_abs_pct) or drop_abs_pct <= 0.0 or drop_abs_pct >= 100.0:
        return None
    return ((1.0 / (1.0 - drop_abs_pct / 100.0)) - 1.0) * 100.0


_METRIC_ALIASES: dict[str, str] = {
    "rsi": "rsi14",
    "rsi14": "rsi14",
    "annvol": "ann_vol_pct",
    "annvolpct": "ann_vol_pct",
    "annualizedvolatility": "ann_vol_pct",
    "volatility": "ann_vol_pct",
    "maxdrawdown": "max_drawdown_pct",
    "maxdrawdownpct": "max_drawdown_pct",
    "maxdd": "max_drawdown_pct",
    "rewardrisk": "reward_risk",
    "rr": "reward_risk",
    "channelpct": "channel_pct",
    "pe": "pe_ratio",
    "peratio": "pe_ratio",
    "ps": "ps_ratio",
    "psratio": "ps_ratio",
    "exitdays": "exit_days",
    "exitdaysmedian": "exit_days",
    "advexitdays": "exit_days",
    "piotroskif": "piotroski_f",
    "fscore": "piotroski_f",
    "altmanz": "altman_z",
    "zscore": "altman_z",
    "beneishm": "beneish_m",
    "mscore": "beneish_m",
    "dilution": "dilution_pct",
    "dilutionpct": "dilution_pct",
    "debtequity": "debt_equity",
    "de": "debt_equity",
    "promoterpledge": "promoter_pledge_pct",
    "promoterpledgepct": "promoter_pledge_pct",
    "pledgepct": "promoter_pledge_pct",
}

_METRIC_META: dict[str, tuple[str, str]] = {
    "rsi14": ("Speed / Stretch Meter", "RSI(14)"),
    "ann_vol_pct": ("Yearly Price Swing", "Annualized Volatility (%)"),
    "max_drawdown_pct": ("Biggest Past Drop", "Max Drawdown (%)"),
    "reward_risk": ("Potential Gain vs Drop", "Reward/Risk (R:R)"),
    "channel_pct": ("Position Between Floor & Ceiling", "Channel Position (%)"),
    "pe_ratio": ("Years of Profit Paid", "P/E Multiple"),
    "ps_ratio": ("Years of Sales Paid", "P/S Multiple"),
    "exit_days": ("Days to Sell Safely", "Exit Days (10% ADV)"),
    "piotroski_f": ("9-Point Business Health Check", "Piotroski F-Score"),
    "altman_z": ("Bankruptcy Stress Gauge", "Altman Z-Score"),
    "beneish_m": ("Aggressive Accounting Alert", "Beneish M-Score"),
    "dilution_pct": ("Extra Shares Effect", "Share Dilution (%)"),
    "debt_equity": ("Borrowed vs Own Money", "Debt-to-Equity (D/E)"),
    "promoter_pledge_pct": ("Founders' Mortgaged Shares", "Promoter Pledge (%)"),
}


def explain_metric(key: str, value: float | None) -> dict[str, Any]:
    """Turn a numeric metric into a plain-English beginner interpretation."""
    raw_key = str(key or "").strip()
    canonical = _METRIC_ALIASES.get(_norm_token(raw_key), raw_key.lower())
    plain_label, tech_term = _METRIC_META.get(canonical, (raw_key or "Metric", raw_key or "Metric"))
    num = _clean_float(value)

    if num is None:
        return {
            "plain_label": plain_label,
            "tech_term": tech_term,
            "value": None,
            "status": "missing",
            "meaning": f"{plain_label} ({tech_term}) is missing or unavailable right now.",
            "action_tip": "Wait for verified data instead of guessing — missing inputs are not a green light.",
        }

    rounded = round(num, 2)

    if canonical == "rsi14":
        if num < 0.0 or num > 100.0:
            status = "caution"
            meaning = f"Reading {num:.1f} is outside the valid 0–100 RSI(14) range — check data quality."
            tip = "Verify completed daily bars before relying on this gauge."
        elif num > 70.0:
            status = "caution"
            meaning = f"At {num:.1f} (above 70), the price has jumped fast and looks stretched high."
            tip = "Avoid chasing sudden spikes blindly; check Price Ceiling and recent news first."
        elif num < 30.0:
            status = "caution"
            meaning = f"At {num:.1f} (below 30), heavy selling has pushed the price stretched low."
            tip = "Oversold stocks can keep falling on bad news — wait for fundamentals and price to stabilize."
        else:
            status = "neutral"
            meaning = f"At {num:.1f}, price speed sits in the normal 30–70 range (neither stretched high nor low)."
            tip = "Use this alongside trend, Price Floor/Ceiling, and company filings."

    elif canonical == "ann_vol_pct":
        if num < 0.0:
            status = "caution"
            meaning = f"Volatility cannot be negative ({num:.1f}%) — check input data."
            tip = "Verify price history before estimating swing risk."
        elif num < 20.0:
            status = "good"
            meaning = f"{num:.1f}% Yearly Price Swing is relatively calm for an individual Indian stock."
            tip = "Calm history still does not stop sudden company-specific shocks."
        elif num < 40.0:
            status = "neutral"
            meaning = f"{num:.1f}% Yearly Price Swing means typical equity ups and downs — stay prepared for normal dips."
            tip = "Size any position so a normal down year stays within your comfort zone."
        else:
            status = "caution"
            meaning = f"{num:.1f}% Yearly Price Swing is very high — a ₹1,00,000 stake can move wildly in months."
            tip = "Consider smaller sizing or patience; verify liquidity and filing risks first."

    elif canonical == "max_drawdown_pct":
        drop = abs(num)
        rec = _recovery_needed_pct(drop)
        if drop >= 100.0:
            status = "caution"
            meaning = f"A drop of {drop:.1f}% represents a near-total wipeout where break-even is unrealistic."
            tip = "Treat as severe distress and verify listing/solvency status immediately."
        elif drop < 15.0:
            status = "good"
            rec_txt = f" (+{rec:.1f}% needed to recover from −{drop:.1f}%)" if rec is not None else ""
            meaning = f"Biggest Past Drop of −{drop:.1f}% is relatively mild{rec_txt}."
            tip = "Remember future crashes can always exceed the mild past period shown."
        elif drop < 30.0:
            status = "neutral"
            rec_txt = f", needing +{rec:.1f}% to break even" if rec is not None else ""
            meaning = f"Biggest Past Drop was −{drop:.1f}%{rec_txt} — typical stress for an active stock."
            tip = "Ask yourself honestly if you could hold calmly through a similar drop in rupees."
        else:
            status = "caution"
            rec_txt = f", needing +{rec:.1f}% just to break even" if rec is not None else ""
            meaning = f"Biggest Past Drop was −{drop:.1f}%{rec_txt} — steep historical pain."
            tip = "Plan around big downside swings and never assume past lows are a hard floor."

    elif canonical == "reward_risk":
        if num < 1.2:
            status = "caution"
            meaning = f"Potential Gain vs Drop is only {num:.2f}× (below 1.2×) — little upside cushion for the risk to Price Floor."
            tip = "Be cautious adding near resistance; wait for better entry value or stronger evidence."
        elif num < 2.0:
            status = "neutral"
            meaning = f"Potential Gain vs Drop is {num:.2f}× — modest balance between Ceiling upside and Floor risk."
            tip = "Check filings, valuation, and market mood; levels alone never justify a trade."
        else:
            status = "good"
            meaning = f"Potential Gain vs Drop is {num:.2f}× — roughly ₹{num:.2f} toward Ceiling per ₹1 risked to Floor."
            tip = "A clean ratio helps only if the Floor holds and the business thesis checks out."

    elif canonical == "channel_pct":
        if num < 0.0 or num > 100.0:
            status = "caution"
            meaning = f"{num:.0f}% sits outside the prior 20-bar Floor-to-Ceiling band — breakout or breakdown in progress."
            tip = "Double-check whether news or a split/bonus drove the move before reacting."
        elif num >= 85.0:
            status = "caution"
            meaning = f"At {num:.0f}% of the 20-bar channel, price is crowded right near the Price Ceiling (R1)."
            tip = "Chasing near a ceiling leaves slim room before sellers often take profit."
        elif num <= 20.0:
            status = "neutral"
            meaning = f"At {num:.0f}% of the 20-bar channel, price is hovering near the Price Floor (S1)."
            tip = "Check whether buyers are actually defending the floor or bad news is breaking it."
        else:
            status = "good"
            meaning = f"At {num:.0f}% of the 20-bar channel, price sits comfortably inside the range with room both ways."
            tip = "Confirm company quality, cash flows, and valuation before drawing any conclusion."

    elif canonical == "pe_ratio":
        if num <= 0.0:
            status = "caution"
            meaning = f"P/E of {num:.1f}× is non-positive, meaning losses or zero earnings make this ratio unusable."
            tip = "Check sales, cash burn, debt, and when real profitability is realistically expected."
        elif num < 18.0:
            status = "good"
            meaning = f"{num:.1f}× Years of Profit Paid looks modest — though verify profits aren't shrinking or one-off."
            tip = "Compare against 3–5 direct Indian peers in the same business model before calling it cheap."
        elif num <= 35.0:
            status = "neutral"
            meaning = f"{num:.1f}× Years of Profit Paid prices in steady, quality earnings growth."
            tip = "Check whether earnings growth and cash conversion match this price tag."
        else:
            status = "caution"
            meaning = f"{num:.1f}× Years of Profit Paid is expensive — any growth hiccup can trigger a sharp drop."
            tip = "Use Reverse DCF thinking to ask if market growth expectations are realistic."

    elif canonical == "ps_ratio":
        if num < 0.0:
            status = "caution"
            meaning = f"Negative P/S ({num:.1f}×) indicates invalid or negative sales data."
            tip = "Verify reported revenue in official NSE/BSE filings."
        elif num <= 3.0:
            status = "good"
            meaning = f"{num:.1f}× Years of Sales Paid is modest — check operating profit % to confirm sales make money."
            tip = "Compare with direct sector peers; thin-margin firms naturally trade at low P/S."
        elif num <= 8.0:
            status = "neutral"
            meaning = f"{num:.1f}× Years of Sales Paid assumes healthy margins and continued revenue growth."
            tip = "Watch gross/operating margin trends and cash collection every quarter."
        else:
            status = "caution"
            meaning = f"{num:.1f}× Years of Sales Paid is rich — requires durable high margins and fast growth to hold up."
            tip = "Stress-test how much value is lost if sales growth slows by half."

    elif canonical == "exit_days":
        if num < 0.0:
            status = "caution"
            meaning = f"Exit days cannot be negative ({num:.2f}) — check turnover data."
            tip = "Re-check average daily traded value on NSE/BSE."
        elif num <= 2.0:
            status = "good"
            meaning = f"Estimated {num:.2f} session(s) to sell safely at 10% of normal daily volume — easy liquidity."
            tip = "Remember market panics can still shrink daily volume temporarily."
        elif num <= 10.0:
            status = "neutral"
            meaning = f"Estimated {num:.1f} sessions to sell safely — may need patient slicing to avoid pushing price down."
            tip = "Avoid placing one oversized market order in thinly traded stretches."
        else:
            status = "caution"
            meaning = f"Estimated {num:.1f} sessions to sell safely — illiquid exit risk can trap money during crashes."
            tip = "Keep position size small enough that exiting never depends on optimistic daily volume."

    elif canonical == "piotroski_f":
        if num < 0.0 or num > 9.0:
            status = "caution"
            meaning = f"Score {num:.1f} is outside the standard 0–9 Piotroski F-Score range."
            tip = "Verify annual financial statement inputs."
        elif num >= 7.0:
            status = "good"
            meaning = f"Score {num:.0f}/9 signals strengthening profitability, cash flow, and balance-sheet health."
            tip = "Still check valuation, governance, and recent filings (not designed for banks/NBFCs)."
        elif num >= 4.0:
            status = "neutral"
            meaning = f"Score {num:.0f}/9 is mixed — some business trends improved while others slipped."
            tip = "Inspect which specific checks failed (cash flow, debt, dilution, or margins)."
        else:
            status = "caution"
            meaning = f"Score {num:.0f}/9 signals weak or deteriorating fundamental trends."
            tip = "Do not rely on low P/E alone — check debt, losses, and cash burn first."

    elif canonical == "altman_z":
        if num > 2.99:
            status = "good"
            meaning = f"Z-Score {num:.2f} (> 2.99) sits in the Safe zone for balance-sheet distress."
            tip = "Safe today is not permanent; revisit after big debt raises or acquisitions (excludes banks)."
        elif num >= 1.81:
            status = "neutral"
            meaning = f"Z-Score {num:.2f} (1.81–2.99) sits in the Grey watch zone — some balance-sheet pressure."
            tip = "Monitor interest cover, debt repayments, and Real Cash Earned (OCF) closely."
        else:
            status = "caution"
            meaning = f"Z-Score {num:.2f} (< 1.81) sits in the Distress zone — elevated financial stress signal."
            tip = "Check upcoming loan maturities and cash balances in latest filings before considering exposure."

    elif canonical == "beneish_m":
        if num > -1.78:
            status = "caution"
            meaning = f"M-Score {num:.2f} (above −1.78) triggers an Aggressive Accounting Alert — possible earnings dressing."
            tip = "This is a screen, not proof of fraud: inspect receivables, accruals, auditor notes, and OCF."
        elif num > -2.22:
            status = "neutral"
            meaning = f"M-Score {num:.2f} sits near the borderline (−2.22 to −1.78) — worth monitoring closely."
            tip = "Compare reported net profit against Real Cash Earned (OCF) across the last 3 years."
        else:
            status = "good"
            meaning = f"M-Score {num:.2f} (≤ −2.22) shows lower statistical sign of earnings manipulation."
            tip = "Never skip reading auditor remarks and related-party disclosures just because a score passes."

    elif canonical == "dilution_pct":
        if num <= 0.0:
            status = "good"
            meaning = f"Share count change of {num:+.2f}% means no dilution (flat or buyback supporting existing slices)."
            tip = "Watch future board approvals for warrants, QIPs, or preferential issues."
        elif num <= 3.0:
            status = "neutral"
            meaning = f"{num:+.2f}% extra shares creates mild drag on per-share profit growth."
            tip = "Confirm new capital earns returns well above borrowing costs."
        else:
            status = "caution"
            meaning = f"{num:+.2f}% extra shares meaningfully shrinks each existing holder's profit slice."
            tip = "Check warrant conversion dates, pricing, and why debt/cash couldn't fund the plan."

    elif canonical == "debt_equity":
        if num < 0.0:
            status = "caution"
            meaning = f"Negative D/E ({num:.2f}×) signals negative shareholder equity — severe balance-sheet strain."
            tip = "Treat with extreme caution and check restructuring or insolvency disclosures."
        elif num <= 0.5:
            status = "good"
            meaning = f"D/E of {num:.2f}× means low borrowed money relative to owner equity."
            tip = "Low debt gives staying power during downturns (banks/NBFCs are judged differently)."
        elif num <= 1.5:
            status = "neutral"
            meaning = f"D/E of {num:.2f}× is moderate leverage — manageable only if cash flows stay dependable."
            tip = "Check interest coverage and whether debt is shrinking or creeping upward."
        else:
            status = "caution"
            meaning = f"D/E of {num:.2f}× shows heavy reliance on lenders — bad years hurt shareholders fast."
            tip = "Verify loan maturity schedule and Real Cash Earned (OCF) vs interest bills."

    elif canonical == "promoter_pledge_pct":
        if num < 0.0 or num > 100.0:
            status = "caution"
            meaning = f"Pledge {num:.1f}% is outside the valid 0–100% range — verify shareholding data."
            tip = "Cross-check quarterly shareholding pattern on NSE/BSE."
        elif num == 0.0:
            status = "good"
            meaning = "0.0% of founders' shares are pledged — no forced lender-selling overhang here."
            tip = "Still confirm overall promoter stake trends each quarter."
        elif num <= 10.0:
            status = "neutral"
            meaning = f"{num:.1f}% of founders' shares are pledged — modest but worth tracking for increases."
            tip = "Watch quarterly filings to ensure pledges are declining rather than climbing."
        else:
            status = "caution"
            meaning = f"{num:.1f}% of founders' shares are pledged — elevated risk of forced selling during dips."
            tip = "Check why promoters borrowed against shares and avoid ignoring pledge spikes."

    else:
        status = "neutral"
        meaning = f"{plain_label} is {num:.2f} (no custom threshold rule defined yet)."
        tip = "Verify unit and peer context before drawing any conclusion."

    return {
        "plain_label": plain_label,
        "tech_term": tech_term,
        "value": rounded,
        "status": status,
        "meaning": meaning,
        "action_tip": tip,
    }


def walkthrough_steps(report: dict[str, Any]) -> list[dict[str, str]]:
    """Build a personalized 5-step 'Read This Stock in 60 Seconds' guide from a fast_pipeline report."""
    rep = report if isinstance(report, dict) else {}
    symbol = str(rep.get("symbol") or "This stock").strip() or "This stock"
    levels = rep.get("levels") if isinstance(rep.get("levels"), dict) else {}
    regime = rep.get("regime") if isinstance(rep.get("regime"), dict) else {}
    stress = rep.get("stress") if isinstance(rep.get("stress"), dict) else {}
    mc = rep.get("mc") if isinstance(rep.get("mc"), dict) else {}
    mc_fat = mc.get("fat_tail_jump") if isinstance(mc.get("fat_tail_jump"), dict) else {}
    judge = rep.get("judge") if isinstance(rep.get("judge"), dict) else {}
    filings = rep.get("filings") if isinstance(rep.get("filings"), dict) else {}
    corp = rep.get("corporate_action_guard") if isinstance(rep.get("corporate_action_guard"), dict) else {}
    errors = rep.get("errors") if isinstance(rep.get("errors"), list) else []

    close = _clean_float(rep.get("completed_close"))
    comp_date = str(rep.get("completed_date") or "").strip() or "unknown date"
    intraday = _clean_float(rep.get("intraday_ref"))
    provider = str(rep.get("provider") or "unknown").strip() or "unknown"
    observed = str(rep.get("observed_at") or "").strip() or "unknown time"
    delayed = bool(rep.get("delayed", True))
    verified = bool(rep.get("verified", False))
    stale = bool(rep.get("stale", False))
    bars_completed = int(_clean_float(rep.get("bars_completed")) or _clean_float(levels.get("bars_used")) or 0)

    # ---------- Step 1: Current Price & Freshness ----------
    freshness_label = "broker-verified" if (verified and not delayed and not stale) else "delayed / unverified"
    if close is not None:
        s1_headline = f"{symbol} completed close is {_fmt_inr(close)} ({comp_date}) — {freshness_label}."
        extra_ref = (
            f" Separate intraday reference: {_fmt_inr(intraday)} (not mixed into completed daily bars)."
            if intraday is not None
            else ""
        )
        delay_rem = (
            " Reminder: public quotes are delayed — verify the live price in your broker app before acting."
            if (delayed or not verified)
            else " Observed timestamp verified, though prices can still change immediately."
        )
        stale_rem = " Price data is flagged STALE — wait for a fresh quote." if stale else ""
        s1_detail = (
            f"Source: {provider} · Observed: {observed} · {bars_completed} completed daily bar(s).{extra_ref}"
            f"{stale_rem}{delay_rem}"
        )
        s1_status = "caution" if (stale or delayed or not verified) else "ok"
    else:
        s1_headline = f"{symbol} has no usable completed daily close yet — wait for data."
        s1_detail = (
            f"Source: {provider} · Observed: {observed}. Delayed or missing market feed prevents verifying a real price, "
            "so no rupee level is guessed here."
        )
        s1_status = "missing"
    step1 = {
        "step": "1",
        "title": "Current Price & Freshness",
        "headline": s1_headline,
        "detail": s1_detail,
        "watch_for": "Confirm live NSE/BSE price and observation timestamp before making any plan.",
        "status": s1_status,
    }

    # ---------- Step 2: Overall Market Mood ----------
    mood_label = str(regime.get("plain_label") or "").strip()
    mood_code = str(regime.get("regime") or "").strip().lower()
    mood_score = _clean_float(regime.get("score"))
    missing_inputs = regime.get("missing_inputs") if isinstance(regime.get("missing_inputs"), list) else []
    if mood_label:
        score_txt = f" (score {mood_score:.0f})" if mood_score is not None else ""
        s2_headline = f"Overall Market Mood (Market Regime): {mood_label}{score_txt}."
        miss_txt = (
            f" Note: {len(missing_inputs)} macro input(s) missing ({', '.join(str(x) for x in missing_inputs[:3])})."
            if missing_inputs
            else ""
        )
        if mood_code in {"stress", "risk_off"}:
            s2_detail = (
                "Broad market conditions are cautious or stormy right now — even good companies face stronger selling headwinds."
                f"{miss_txt}"
            )
            s2_status = "caution"
        elif mood_code == "risk_on":
            s2_detail = (
                "Broad market tailwinds look supportive, though individual stocks can still drop sharply on company news."
                f"{miss_txt}"
            )
            s2_status = "ok"
        else:
            s2_detail = (
                "Broad market signals are mixed or neutral — company quality and price discipline matter more than market momentum."
                f"{miss_txt}"
            )
            s2_status = "ok" if not missing_inputs else "caution"
    else:
        s2_headline = "Overall Market Mood (Market Regime) is unavailable in this report."
        s2_detail = "Macro inputs like Nifty trend, India VIX, or USD/INR were missing or skipped, so tide risk cannot be scored."
        s2_status = "missing"
    step2 = {
        "step": "2",
        "title": "Overall Market Mood",
        "headline": s2_headline,
        "detail": s2_detail,
        "watch_for": "Watch India VIX spikes and Nifty trend shifts — storms pull most stocks down together.",
        "status": s2_status,
    }

    # ---------- Step 3: Price Floor & Ceiling ----------
    s1 = _clean_float(levels.get("s1"))
    r1 = _clean_float(levels.get("r1"))
    rr = _clean_float(judge.get("reward_risk"))
    ch_pct = _clean_float(judge.get("channel_pct"))
    rsi14 = _clean_float(levels.get("rsi14"))
    sufficient = bool(levels.get("sufficient_bars", bars_completed >= 21))

    if sufficient and bars_completed >= 21 and close is not None and s1 is not None and r1 is not None:
        s3_headline = f"Price Floor (S1): {_fmt_inr(s1)} · Price Ceiling (R1): {_fmt_inr(r1)} (prior 20 completed bars)."
        rr_txt = f" Potential Gain vs Drop (R:R): {rr:.2f}×." if rr is not None else " Potential Gain vs Drop (R:R) unavailable at/below floor."
        ch_txt = f" Sits at {ch_pct:.0f}% of the Floor→Ceiling band." if ch_pct is not None else ""
        rsi_txt = f" Speed Meter RSI(14): {rsi14:.1f}." if rsi14 is not None else ""
        corp_txt = (
            " Warning: possible unadjusted split/bonus cliff detected — verify chart history first."
            if corp.get("suspect_corporate_action")
            else ""
        )
        s3_detail = (
            f"Completed close {_fmt_inr(close)} compared against the prior 20 sessions (excluding today's bar)."
            f"{ch_txt}{rr_txt}{rsi_txt}{corp_txt}"
        )
        s3_status = "caution" if (corp.get("suspect_corporate_action") or (ch_pct is not None and ch_pct >= 85.0) or close < s1) else "ok"
    else:
        s3_headline = f"Only {bars_completed} completed daily bar(s) — Price Floor & Ceiling withheld."
        s3_detail = (
            "At least 21 completed trading days are required to compute a prior 20-bar Price Floor (S1) and "
            "Price Ceiling (R1). Newly listed stocks or thin feeds do not get guessed levels."
        )
        s3_status = "missing"
    step3 = {
        "step": "3",
        "title": "Price Floor & Ceiling",
        "headline": s3_headline,
        "detail": s3_detail,
        "watch_for": "Levels are reference zones, never guarantees — watch if close breaks cleanly below Floor or above Ceiling.",
        "status": s3_status,
    }

    # ---------- Step 4: Biggest Risk & Past Drop ----------
    max_dd = _clean_float(levels.get("max_drawdown_pct"))
    ann_vol = _clean_float(levels.get("ann_vol_pct"))
    worst_loss = _clean_float(stress.get("worst_case_loss_inr"))
    worst_id = str(stress.get("worst_case_id") or "worst modeled crash")
    exit_days = _clean_float(stress.get("exit_days_median"))
    es95 = _clean_float(mc_fat.get("es95_loss"))
    es99 = _clean_float(mc_fat.get("es99_loss"))
    filings_docs = int(_clean_float(filings.get("indexed_documents")) or 0)

    risk_bits: list[str] = []
    if max_dd is not None:
        drop_abs = abs(max_dd)
        rec = _recovery_needed_pct(drop_abs)
        rec_txt = f" (needs +{rec:.1f}% to break even)" if rec is not None else ""
        risk_bits.append(f"Biggest Past Drop (MaxDD): −{drop_abs:.1f}%{rec_txt}")
    if ann_vol is not None:
        risk_bits.append(f"Yearly Price Swing: {ann_vol:.1f}%")
    if worst_loss is not None:
        risk_bits.append(f"Worst modeled crash ({worst_id}): −₹{abs(worst_loss):,.0f}")
    if es99 is not None:
        risk_bits.append(f"Crash-Aware Worst-Case Avg Loss (ES 99%): ₹{abs(es99):,.0f}")
    elif es95 is not None:
        risk_bits.append(f"Crash-Aware Worst-Case Avg Loss (ES 95%): ₹{abs(es95):,.0f}")
    if exit_days is not None:
        risk_bits.append(f"Days to Sell Safely: {exit_days:.2f} session(s)")

    if risk_bits:
        s4_headline = risk_bits[0] + "."
        extra_bits = "; ".join(risk_bits[1:])
        filings_note = (
            f" {filings_docs} local filing(s) indexed."
            if filings_docs > 0
            else " No local NSE/BSE filings indexed yet — never assume zero business or debt risk."
        )
        s4_detail = (extra_bits + "." if extra_bits else "Run standard/deep mode for crash-stress and Monte Carlo rupee estimates.") + filings_note
        s4_status = "caution" if (
            (max_dd is not None and abs(max_dd) >= 30.0)
            or (ann_vol is not None and ann_vol >= 40.0)
            or filings_docs == 0
        ) else "ok"
    else:
        s4_headline = "Not enough price history to measure past drops or crash risk yet."
        s4_detail = (
            "Without sufficient completed bars (and with no local NSE/BSE filings indexed yet if docs = 0), "
            "downside losses remain unquantified."
        )
        s4_status = "missing"
    step4 = {
        "step": "4",
        "title": "Biggest Risk & Past Drop",
        "headline": s4_headline,
        "detail": s4_detail,
        "watch_for": "Check real cash earned (OCF), debt, promoter pledges, and extra-shares dilution in NSE/BSE filings.",
        "status": s4_status,
    }

    # ---------- Step 5: Safe Next Step / Judge Check ----------
    verdict = str(judge.get("verdict") or "REVISE").strip()
    j_score = _clean_float(judge.get("score"))
    final_action = str(judge.get("final_action") or "WAIT FOR DATA").strip()
    adj_conf = _clean_float(judge.get("adjusted_confidence"))
    blockers = judge.get("blockers") if isinstance(judge.get("blockers"), list) else []
    warnings = judge.get("warnings") if isinstance(judge.get("warnings"), list) else []

    if judge:
        score_txt = f"{j_score:.0f}/100" if j_score is not None else "n/a"
        conf_txt = f"{round(adj_conf * 100.0)}%" if adj_conf is not None else "n/a"
        s5_headline = f"Judge: {verdict} ({score_txt}) · Suggested stance: {final_action} · Confidence: {conf_txt}."
        note_parts: list[str] = []
        if blockers:
            note_parts.append(f"Blocker: {blockers[0]}.")
        elif warnings:
            note_parts.append(f"Main caution: {warnings[0]}.")
        if errors:
            note_parts.append(f"{len(errors)} feed/stage warning(s) reduced coverage.")
        note_parts.append(
            "Research only — profits are never guaranteed. Verify official NSE/BSE filings, tax impact, and live broker quotes before deciding."
        )
        s5_detail = " ".join(note_parts)
        s5_status = "caution" if verdict in {"BLOCK", "REVISE", "APPROVE_WITH_WARNINGS"} or final_action == "WAIT FOR DATA" else "ok"
    else:
        s5_headline = "Judge check missing — default safe stance is WAIT FOR DATA."
        s5_detail = "Do not rush into any stock decision before completeness, freshness, and risk checks finish. Research only — no guaranteed returns."
        s5_status = "missing"
    step5 = {
        "step": "5",
        "title": "Safe Next Step / Judge Check",
        "headline": s5_headline,
        "detail": s5_detail,
        "watch_for": "Decide what would prove you wrong BEFORE committing any rupees.",
        "status": s5_status,
    }

    return [step1, step2, step3, step4, step5]


# Jargon audit rules: (display_label, detection_regex, plain_companions, suggested_plain_label, hint)
_JARGON_RULES: tuple[tuple[str, re.Pattern[str], tuple[str, ...], str, str], ...] = (
    (
        "ES 95%",
        re.compile(r"\bes\s*-?\s*95\s*%?\b", re.IGNORECASE),
        ("worst-case avg loss", "worst-case average loss", "worst 5%", "bad-year avg loss", "avg loss inside the worst 5%"),
        "Worst-Case Avg Loss (Worst 5%)",
        "average rupee loss in the worst 5% of simulated outcomes",
    ),
    (
        "ES 99%",
        re.compile(r"\bes\s*-?\s*99\s*%?\b", re.IGNORECASE),
        ("worst-case avg loss", "worst-case average loss", "worst 1%", "1-in-100", "avg loss inside the worst 1%"),
        "Worst-Case Avg Loss (Worst 1%)",
        "average rupee loss in the extreme worst 1% of outcomes",
    ),
    (
        "VaR 95%",
        re.compile(r"\bvar\s*-?\s*95\s*%?\b", re.IGNORECASE),
        ("bad-year loss", "1-in-20", "worst 5%"),
        "Bad-Year Loss (1-in-20)",
        "loss crossed only in the worst 5% of modeled outcomes",
    ),
    (
        "MaxDD",
        re.compile(r"\bmax\s*dd\b|\bmax drawdown\b", re.IGNORECASE),
        ("biggest past drop", "worst peak-to-bottom", "peak-to-trough drop", "biggest drop", "worst fall"),
        "Biggest Past Drop",
        "worst peak-to-bottom fall in the period",
    ),
    (
        "Gaussian GBM",
        re.compile(r"\bgaussian\s+gbm\b|\bgbm\b", re.IGNORECASE),
        ("normal-market model", "normal market model", "bell-curve", "bell curve"),
        "Normal-Market Model",
        "bell-curve forecast that can miss sudden crashes",
    ),
    (
        "Student-t / Jump-Diffusion",
        re.compile(r"\bstudent[\s-]*t\b|\bjump[\s-]*diffusion\b", re.IGNORECASE),
        ("crash-aware model", "allows sudden gaps", "sudden gaps", "bad-news drops", "crash-aware"),
        "Crash-Aware Model",
        "simulation that allows sudden gaps and bad-news drops",
    ),
    (
        "PIT backtest",
        re.compile(r"\bpit\s+backtest\b", re.IGNORECASE),
        ("past strategy test", "historical rule test", "no peeking ahead"),
        "Past Strategy Test",
        "historical rule test with real fees and no peeking ahead",
    ),
    (
        "EBITDA",
        re.compile(r"\bebitda\b", re.IGNORECASE),
        ("operating profit", "core business before debt", "core profit"),
        "Operating Profit %",
        "profit earned from core business before debt and tax",
    ),
    (
        "OCF",
        re.compile(r"\bocf\b", re.IGNORECASE),
        ("real cash earned", "actual bank cash", "cash from day-to-day"),
        "Real Cash Earned",
        "actual bank cash collected after bills",
    ),
    (
        "FCF",
        re.compile(r"\bfcf\b", re.IGNORECASE),
        ("leftover cash", "cash left after bills", "after bills and factory"),
        "Leftover Cash",
        "cash left after bills and factory/equipment spending",
    ),
    (
        "ADV",
        re.compile(r"\badv\b", re.IGNORECASE),
        ("days to sell safely", "sessions to sell", "daily traded value"),
        "Days to Sell Safely",
        "estimated sessions to sell without pushing the price down",
    ),
    (
        "VWAP",
        re.compile(r"\bvwap\b", re.IGNORECASE),
        ("average traded price", "typical price paid", "heavier weight to bigger trades"),
        "Average Traded Price",
        "volume-weighted average price paid during the day",
    ),
    (
        "Sharpe",
        re.compile(r"\bsharpe\b", re.IGNORECASE),
        ("return per risk", "reward per risk", "return per unit of swing"),
        "Return per Risk",
        "extra return earned per unit of price swing",
    ),
    (
        "Sortino",
        re.compile(r"\bsortino\b", re.IGNORECASE),
        ("return per bad swing", "downside return per risk", "harmful downward"),
        "Return per Bad Swing",
        "return earned per unit of harmful downside swing",
    ),
    (
        "DCF",
        re.compile(r"\bdcf\b", re.IGNORECASE),
        ("future cash value", "cash-flow value", "present value of future", "growth priced in"),
        "Future Cash Value Estimate",
        "present value of expected future leftover cash",
    ),
    (
        "RSI(14)",
        re.compile(r"\brsi(?:\s*\(\s*14\s*\)|14)?\b", re.IGNORECASE),
        ("speed / stretch meter", "stretch meter", "stretched high", "stretched low"),
        "Speed / Stretch Meter",
        "above 70 = stretched high, below 30 = stretched low",
    ),
    (
        "P/E",
        re.compile(r"(?<![a-z0-9])p\s*/\s*e(?![a-z0-9])", re.IGNORECASE),
        ("years of profit paid", "years of profit", "price divided by yearly profit"),
        "Years of Profit Paid",
        "share price divided by yearly profit per share",
    ),
    (
        "HHI",
        re.compile(r"\bhhi\b", re.IGNORECASE),
        ("concentration score", "eggs in one basket"),
        "Concentration Score",
        "measures how much weight sits in a few stocks",
    ),
    (
        "Annualized Volatility",
        re.compile(r"\bannualized volatility\b", re.IGNORECASE),
        ("yearly price swing", "typical up/down range"),
        "Yearly Price Swing",
        "typical up/down range over a year",
    ),
    (
        "STCG",
        re.compile(r"\bstcg\b", re.IGNORECASE),
        ("short-term profit tax", "sold within 365 days", "within 365 days", "under 1 year"),
        "Short-Term Profit Tax",
        "20% tax on listed equity delivery profits sold under 365 days",
    ),
    (
        "LTCG",
        re.compile(r"\bltcg\b", re.IGNORECASE),
        ("long-term profit tax", "held 365+ days", "365+ days", "over 1 year"),
        "Long-Term Profit Tax",
        "12.5% tax above ₹1,25,000 yearly gain when held 365+ days",
    ),
)

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_ATTR_HINT_RE = re.compile(r'\b(?:title|aria-label)\s*=\s*(["\'])(.*?)\1', re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _extract_readable_text(raw: str) -> str:
    """Strip scripts/styles/tags while preserving readable title/aria-label hints."""
    if not raw:
        return ""
    stripped = _SCRIPT_STYLE_RE.sub(" ", raw)
    hints = [m.group(2) for m in _ATTR_HINT_RE.finditer(stripped)]
    visible = _TAG_RE.sub(" ", stripped)
    combined = visible + (" " + " ".join(hints) if hints else "")
    decoded = html.unescape(combined)
    return re.sub(r"\s+", " ", decoded).strip()


def beginner_readiness_check(text: str) -> dict[str, Any]:
    """Audit report/HTML text for bare jargon missing its plain-English companion."""
    cleaned = _extract_readable_text(str(text or ""))
    low = cleaned.lower()

    covered_terms: list[str] = []
    bare_jargon: list[str] = []
    suggestions: list[str] = []

    for label, pattern, companions, plain_label, hint in _JARGON_RULES:
        if not pattern.search(cleaned):
            continue
        if any(phrase in low for phrase in companions):
            covered_terms.append(label)
        else:
            bare_jargon.append(label)
            suggestions.append(
                f"Pair '{label}' with plain-English label '{plain_label}' (e.g., {hint})."
            )

    total = len(covered_terms) + len(bare_jargon)
    score = 100 if total == 0 else int(round((len(covered_terms) / total) * 100))

    return {
        "score": score,
        "covered_terms": covered_terms,
        "bare_jargon": bare_jargon,
        "suggestions": suggestions,
    }
