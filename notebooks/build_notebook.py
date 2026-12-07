"""Builds notebooks/paid_search_analysis.ipynb from the cells below. Run, then execute with nbconvert:

    .venv/bin/python notebooks/build_notebook.py
    .venv/bin/jupyter nbconvert --to notebook --execute --inplace notebooks/paid_search_analysis.ipynb
"""
from pathlib import Path
import nbformat as nbf

cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))

md(r"""
# Paid search campaign analysis & target-CPA bid model

**Data:** [Shopping Mall Paid Search Campaign Dataset](https://www.kaggle.com/datasets/marceaxl82/shopping-mall-paid-search-campaign-dataset)
(Kaggle, CC0). The uploader describes it as *"a real dataset containing data of a 2021 5 months paid search campaign of a US
shopping mall (that for privacy reasons ... has been anonymized) promoting through paid search coupons and promo codes."*
I can't independently verify that it is real; I take the uploader's description at face value and say so in the README.

**Grain:** 40 ad groups × month, July to November 2021, giving 190 rows. Each ad-group name encodes the **match type**,
**device** and **keyword / keyword theme**. Metrics: impressions, clicks, conversions, cost, revenue, sale amount.

**Note on cadence:** the data is monthly, so the "weekly performance report" from the brief is done as a monthly report.

Sections:
1. Load, parse, data-quality checks
2. Account overview by month
3. Match type × device
4. Keyword themes
5. What drives ROAS (CPC vs CVR vs value per conversion)
6. Anomaly flags
7. Can we estimate how clicks respond to bids? (No, and why.)
8. Target-CPA bid rule: backtest and sensitivity
9. Next-cycle bid recommendations (feeds the Excel model)
10. Exports for Excel and Tableau
""")

code(r"""
import sys
from pathlib import Path
ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(ROOT / "src"))

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import statsmodels.formula.api as smf

from prepare import load_clean, summarize, add_metrics, MONTHS
from anomalies import mom_anomalies, rule_flags
from bidsim import RuleParams, recommend, apply_to_month, backtest, backtest_totals, matched_blanket

pd.set_option("display.width", 200); pd.set_option("display.max_columns", 30)
pd.set_option("display.float_format", "{:,.3f}".format)
FIG = ROOT / "figures"; FIG.mkdir(exist_ok=True)

# Chart styling: thin marks, recessive axes, a fixed categorical order (validated palette, first 3 slots)
COL = {"blue": "#257de0", "orange": "#f47230", "aqua": "#00b894", "red": "#ec4647", "grey": "#8a8a8a", "ink": "#191919", "muted": "#666666"}
MATCH_COLORS = {"Exact (1:1 SKAG)": COL["blue"], "Exact (themed)": COL["orange"], "Phrase": COL["aqua"]}
plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 160, "savefig.bbox": "tight", "font.size": 10,
    "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#bbbbbb",
    "axes.grid": True, "axes.grid.axis": "y", "axes.axisbelow": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.8,
    "axes.titleweight": "bold", "axes.titlesize": 11, "axes.labelcolor": COL["muted"],
    "xtick.color": COL["muted"], "ytick.color": COL["muted"], "legend.frameon": False,
})
KPI = ["impressions", "clicks", "conversions", "cost", "revenue", "ctr", "cpc", "cvr", "cpa", "roas", "profit"]
""")

md("## 1. Load, parse, data-quality checks")
code(r"""
df, dq = load_clean()
print(df.shape)
df[["ad_group", "match_type", "device", "keyword_theme"]].drop_duplicates().head(12)
""")
code(r"""
dq
""")
md(r"""
**What the checks say**
- No nulls, duplicates or impossible rows (clicks > impressions, conversions > clicks).
- Reported CTR matches clicks/impressions after rounding. Reported CPC and P&L differ only because cost and revenue are
  stored as whole dollars.
- **The file's `Conv Rate` column can't be reproduced.** It averages 3.3 points below conversions/clicks, and no other
  ratio I tried (conversions/impressions, etc.) matches it either. I drop it and recompute CVR from counts.
- 7 ad-group-months spent money with zero conversions. CPA is undefined there and is kept as NaN, not 0.
- 3 ad groups weren't live all 5 months: the two Black Friday/Cyber Monday ad groups (November only) and Phrase-Desktop-Competitor (3 months).
- **Revenue vs Sale Amount:** revenue per conversion is about \$6, while sale amount per conversion is about \$130. Revenue
  is about 4–5% of sale amount, which looks like the advertiser earns a commission on the sale. **This is my inference;
  the dataset doesn't say.** All ROAS and CPA targets below use `revenue`, because that is the money the advertiser keeps.
""")
code(r"""
df.groupby("ad_group").apply(lambda g: g.revenue.sum() / g.sale_amount.sum(), include_groups=False).describe()
""")

md("## 2. Account overview by month")
code(r"""
total = add_metrics(df[["impressions", "clicks", "conversions", "cost", "revenue", "sale_amount"]].sum().to_frame().T)
monthly = summarize(df, ["month"])
display(total[KPI])
monthly[["month"] + KPI]
""")
code(r"""
fig, axes = plt.subplots(1, 2, figsize=(11, 3.6))
x = np.arange(len(monthly)); w = 0.38
ax = axes[0]
ax.bar(x - w/2 - 0.01, monthly.cost / 1e3, w, color=COL["orange"], label="Cost")
ax.bar(x + w/2 + 0.01, monthly.revenue / 1e3, w, color=COL["blue"], label="Revenue")
ax.set_xticks(x, monthly.month.astype(str)); ax.set_ylabel("$K"); ax.legend(loc="upper left")
ax.set_title("Spend and revenue by month")
ax = axes[1]
ax.plot(x, monthly.roas, color=COL["blue"], lw=2, marker="o", ms=6)
ax.axhline(1, color=COL["grey"], lw=1, ls="--"); ax.text(4.1, 1.0, "break-even", va="center", color=COL["muted"], fontsize=9)
for xi, v in zip(x, monthly.roas): ax.annotate(f"{v:.2f}", (xi, v), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=9)
ax.set_xticks(x, monthly.month.astype(str)); ax.set_ylim(0.7, 1.1); ax.set_title("ROAS (revenue / cost) by month")
fig.savefig(FIG / "01_monthly_overview.png"); plt.show()
""")
md(r"""
**Read-out.** Over 5 months the account spent **\$635K** and brought in **\$562K** of revenue: ROAS **0.88**, a net loss
of **\$73K**. October is the only month above break-even (ROAS 1.01). November spend tripled (Black Friday/Cyber Monday
season), and ROAS fell back to 0.90.
""")

md("## 3. Match type × device")
code(r"""
mt = summarize(df, ["match_type"]); dev = summarize(df, ["device"]); mtd = summarize(df, ["match_type", "device"])
mt["share_of_cost"] = mt.cost / mt.cost.sum()
display(mt[["match_type", "share_of_cost"] + KPI])
display(dev[["device"] + KPI])
mtd[["match_type", "device"] + KPI]
""")
code(r"""
fig, axes = plt.subplots(1, 3, figsize=(12, 3.4), sharey=False)
for ax, (col, title, fmt) in zip(axes, [("roas", "ROAS", "{:.2f}"), ("cpa", "CPA ($)", "${:.2f}"), ("cvr", "Conversion rate", "{:.1%}")]):
    p = mtd.pivot(index="device", columns="match_type", values=col)
    xs = np.arange(len(p.index)); w = 0.26
    for i, m in enumerate(p.columns):
        bars = ax.bar(xs + (i - 1) * (w + 0.02), p[m], w, color=MATCH_COLORS[m], label=m)
        for b, v in zip(bars, p[m]): ax.annotate(fmt.format(v), (b.get_x() + b.get_width()/2, v), textcoords="offset points", xytext=(0, 2), ha="center", fontsize=8)
    ax.set_xticks(xs, p.index); ax.set_title(title)
    if col == "roas": ax.axhline(1, color=COL["grey"], lw=1, ls="--")
    if col == "cvr": ax.yaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=0))
fig.legend(*axes[0].get_legend_handles_labels(), loc="upper right", ncol=3, fontsize=9)
fig.suptitle("Match type × device", x=0.02, ha="left", fontweight="bold"); fig.tight_layout()
fig.savefig(FIG / "02_matchtype_device.png"); plt.show()
""")
md(r"""
**Read-out.**
- **Exact 1:1 single-keyword ad groups carry 73% of spend.** They have the best CTR (39%) and the lowest CPA (\$6.39), but
  ROAS is still 0.89, because value per conversion (\$5.72) is below CPA.
- **Phrase is the weakest match type** (ROAS 0.81, CPA \$7.86), and **Phrase × Mobile is the worst cell** (ROAS 0.72,
  CPA \$8.72). That is the standard pattern: looser matching buys less qualified traffic, and it is worse on mobile.
- **Desktop vs mobile is a trade-off, not a winner.** Desktop CVR is 18.0% vs 7.8% on mobile, but desktop CPC is \$1.22 vs
  \$0.51. CPA ends up similar (\$6.80 vs \$6.48). Mobile has slightly lower value per conversion, so ROAS is close (0.90 vs 0.87).
""")

md("## 4. Keyword themes")
code(r"""
kw = summarize(df, ["keyword_theme"]).sort_values("cost", ascending=False)
kw["share_of_cost"] = kw.cost / kw.cost.sum()
kw["breakeven_cpa"] = kw.rev_per_conv   # CPA at which ROAS = 1
kw[["keyword_theme", "share_of_cost", "clicks", "conversions", "cost", "revenue", "ctr", "cpc", "cvr", "cpa", "breakeven_cpa", "roas", "profit"]]
""")
code(r"""
k = kw.sort_values("profit")
fig, ax = plt.subplots(figsize=(8, 4))
colors = [COL["red"] if v < 0 else COL["blue"] for v in k.profit]
ax.barh(k.keyword_theme, k.profit / 1e3, color=colors, height=0.6)
for y, (v, r) in enumerate(zip(k.profit, k.roas)):
    ax.annotate(f"{'−' if v < 0 else ''}${abs(v)/1e3:,.1f}K  (ROAS {r:.2f})", (v / 1e3, y), textcoords="offset points", xytext=(-4 if v < 0 else 4, 0),
                ha="right" if v < 0 else "left", va="center", fontsize=8, color=COL["ink"])
ax.axvline(0, color=COL["grey"], lw=1); ax.grid(axis="x", color="#e6e6e6"); ax.grid(axis="y", visible=False)
ax.set_xlabel("Profit (revenue − cost), $K, Jul–Nov 2021"); ax.set_xlim(-34, 8)
ax.set_title("Profit by keyword theme")
fig.savefig(FIG / "03_keyword_profit.png"); plt.show()
""")
md(r"""
**Read-out.**
- Three themes make up most of the money: **Promo Code, Coupon and Coupon Code** are 89% of spend, and each loses money
  (ROAS 0.85–0.93).
- **"Sale" is the worst theme by efficiency:** ROAS 0.40, CPA \$15.32 against a ~\$6 break-even, and a 4.0% CVR (account
  average 10.4%). It lost \$6.4K on \$10.6K of spend. Someone searching "shop sale" isn't looking for a code, so the coupon
  landing experience doesn't convert them.
- **Offer** (ROAS 0.74) and **Competitor** (0.77) also run well below break-even.
- **Black Friday/Cyber Monday** was profitable (ROAS 4.4) but tiny (\$47 spend, November only). It is a test worth scaling
  next season, not a finding to lean on.
""")

md(r"""
## 5. What drives ROAS?
ROAS = revenue / cost = (conversions × value per conversion) / (clicks × CPC) = **CVR × value per conversion / CPC**.
Taking logs, an ad group's ROAS gap to the account splits exactly into three additive parts.
""")
code(r"""
acct = total.iloc[0]
def decompose(g):
    g = g.copy()
    g["d_cvr"] = np.log(g.cvr / acct.cvr); g["d_value"] = np.log(g.rev_per_conv / acct.rev_per_conv); g["d_cpc"] = -np.log(g.cpc / acct.cpc)
    g["d_roas"] = np.log(g.roas / acct.roas)
    return g
dd = decompose(pd.concat([mtd.assign(segment=mtd.match_type + " / " + mtd.device), kw.assign(segment="theme: " + kw.keyword_theme)]))
dd = dd[dd.conversions >= 200]
dd[["segment", "roas", "d_roas", "d_cvr", "d_value", "d_cpc"]].sort_values("d_roas").round(3)
""")
md(r"""
**How to read this:** each `d_` column is a log contribution to the ROAS gap vs the account. Positive helps, negative hurts,
and the three parts sum to `d_roas`.
- **Mobile** loses on conversion rate and wins on cheap clicks, and the two nearly cancel. Exact 1:1 Mobile: d_cvr −0.26,
  d_cpc +0.33. Desktop is the mirror image (Exact 1:1 Desktop: d_cvr +0.58, d_cpc −0.59). Device bid adjustments should be
  judged on CPA/ROAS, not on CVR or CPC alone.
- **"Sale"** is a conversion-rate problem (d_cvr ≈ −0.95), not a CPC problem. Lowering bids helps at the margin, but the
  real fix is a better-matched landing page or negative keywords.
- **Phrase × Mobile** has the biggest CVR gap of any match-type/device cell (d_cvr −0.48), and cheap clicks don't make up for
  it. Phrase traffic is less qualified, which supports tightening match type or adding negatives.
- **Free Shipping** is the one *value* problem (d_value −0.98): its conversions are worth about a third of the account average.
""")

md(r"""
## 6. Anomaly flags
Two layers:
1. **Statistical:** month-over-month change in CPA, CPC, CTR, CVR and ROAS for each ad group, minus that month's
   account-wide median change (so November seasonality doesn't flag everything). Scored with a robust z (median/MAD);
   flagged at |z| ≥ 3. Only months with ≥200 clicks (and ≥20 conversions for CPA/CVR/ROAS) in both months are scored.
2. **Business rules:** spend with zero conversions; ROAS < 0.7 on ≥\$1K spend in a month.
""")
code(r"""
an = mom_anomalies(df)
flags = an[an.is_anomaly].sort_values("robust_z", key=abs, ascending=False)
print(f"{len(an)} ad-group-month-metric changes scored, {len(flags)} flagged "
      f"({(flags.direction=='worse').sum()} worse, {(flags.direction=='better').sum()} better)")
flags[["ad_group", "month", "metric", "prev_value", "value", "pct_change", "account_median_change", "robust_z", "direction"]].head(15)
""")
code(r"""
rf = rule_flags(df)
display(rf.flag.value_counts())
rf
""")
code(r"""
s = df[df.ad_group == "Shop - Exact - Mob - Sale"].sort_values("month_num")
acct_cpc = monthly.set_index("month").cpc
fig, axes = plt.subplots(1, 2, figsize=(10, 3.2))
axes[0].plot(s.month.astype(str), s.cpc, color=COL["red"], lw=2, marker="o", ms=6, label="Exact / Mobile / Sale")
axes[0].plot(MONTHS, acct_cpc.values, color=COL["grey"], lw=2, marker="o", ms=6, label="Account")
axes[0].set_title("CPC ($)"); axes[0].legend(loc="upper left", fontsize=8)
axes[1].plot(s.month.astype(str), s.cpa, color=COL["red"], lw=2, marker="o", ms=6)
axes[1].plot(MONTHS, monthly.cpa.values, color=COL["grey"], lw=2, marker="o", ms=6)
axes[1].set_title("CPA ($)")
fig.suptitle("Biggest anomaly: Exact / Mobile / 'Sale' in November", x=0.02, ha="left", fontweight="bold"); fig.tight_layout()
fig.savefig(FIG / "04_anomaly_sale_mobile.png"); plt.show()
""")
md(r"""
**Read-out.** The biggest flag is **Exact/Mobile/"Sale" in November**: CPC jumped from \$0.38 to \$1.25 (+228%, while the
account moved +1%), and CPA went from \$10.65 to \$41.89. Most likely Black Friday auction pressure on generic "sale" queries.
In a live account this would trigger a same-week bid cap or pause. The "Sale" ad groups show up again and again in the
flag list, which matches section 4.
""")

md(r"""
## 7. Can we estimate how clicks respond to bids?
A bid simulation needs an **elasticity**: the % change in clicks for a 1% change in bid/CPC. I try to estimate it from the data
with a fixed-effects regression, log(clicks) ~ log(CPC) + ad-group FE + month FE, with errors clustered by ad group.
""")
code(r"""
d = df[(df.clicks >= 100) & (df.conversions > 0)].copy()
d["log_clicks"] = np.log(d.clicks); d["log_cpc"] = np.log(d.cpc); d["mo"] = d.month.astype(str)
fe = smf.ols("log_clicks ~ log_cpc + C(ad_group) + C(mo)", d).fit(cov_type="cluster", cov_kwds={"groups": d.ad_group})
lo, hi = fe.conf_int().loc["log_cpc"]
print(f"n = {len(d)}  elasticity = {fe.params['log_cpc']:.2f}  95% CI [{lo:.2f}, {hi:.2f}]  p = {fe.pvalues['log_cpc']:.2f}")
""")
md(r"""
**Result: not identifiable.** The estimate is 0.17, with a 95% CI of about −0.60 to 0.95, so the data can't separate "no response" from a
strong one. That is expected: we observe CPC, not the bids the advertiser set, and CPC moves with demand and competition
(November), so the regression doesn't isolate a bid change.

**So the simulation uses an explicit assumption:** base elasticity **0.5**, stress-tested at 0.25 and 1.0. Every simulated
number below is a **scenario under these assumptions, not an observed result.**
""")

md(r"""
## 8. Target-CPA bid rule: backtest
**Rule** (monthly, per ad group, using last month's data):
- `target CPA = value per conversion / target ROAS`, with target ROAS = 1.0 (break-even). Value is the ad group's own revenue
  per conversion if it had ≥30 conversions, otherwise the account's.
- `bid multiplier = target CPA / actual CPA`, capped at ±20% per cycle.
- Guards: fewer than 30 conversions → hold the bid. Zero conversions with spend above 2× target CPA → cut 20%.

**Backtest:** for each month from August to November, set multipliers from the previous month, then re-cost the *observed*
month: clicks × m^elasticity, CPC × m, with CVR and value per conversion unchanged. **All "simulated" numbers in this
section are scenarios under these assumptions.**

**Benchmarks**, because a rule only earns its complexity if it beats something simpler:
- *Equal-spend blanket cut*: every ad group gets the same multiplier, sized so simulated spend equals the rule's. It answers
  "does choosing *which* ad groups to cut add anything beyond cutting overall?"
- *Cut-only rule*: the same rule, but it never raises a bid.
- *Perfect foresight*: the rule computed on the same month it is applied to. This is an upper bound and impossible in
  practice, but it shows how much the one-month lag costs.
""")
code(r"""
base = RuleParams()
bt = backtest(df, base)
def foresight(df, p):
    return pd.concat([apply_to_month(df[df.month_num == mo], recommend(df[df.month_num == mo], p).set_index("ad_group").multiplier, p)
                      for mo in range(8, 12)])
SIM = ["sim_cost", "sim_revenue", "sim_profit", "sim_roas", "sim_conversions", "sim_cpa"]
t_rule = backtest_totals(bt)
m_eq, t_blanket = matched_blanket(df, base, t_rule.sim_cost)
t_cut = backtest_totals(backtest(df, RuleParams(allow_increase=False)))
m_eq_cut, t_blanket_cut = matched_blanket(df, base, t_cut.sim_cost)
cmp = pd.DataFrame({
    "Actual (Aug-Nov)": t_rule[["actual_cost", "actual_revenue", "actual_profit", "actual_roas", "actual_conversions", "actual_cpa"]].values,
    "tCPA rule (lagged)": t_rule[SIM].values,
    f"Blanket x{m_eq:.3f} (same spend as rule)": t_blanket[SIM].values,
    "tCPA rule, cut-only": t_cut[SIM].values,
    f"Blanket x{m_eq_cut:.3f} (same spend as cut-only)": t_blanket_cut[SIM].values,
    "tCPA rule, perfect foresight": backtest_totals(foresight(df, base))[SIM].values,
}, index=["cost", "revenue", "profit", "roas", "conversions", "cpa"]).T
cmp["profit_vs_actual"] = cmp.profit - cmp.loc["Actual (Aug-Nov)", "profit"]
cmp["conv_vs_actual"] = cmp.conversions / cmp.loc["Actual (Aug-Nov)", "conversions"] - 1
cmp
""")
code(r"""
# Where did the rule's simulated gain come from? Split by the action it took.
bt["d_profit"] = (bt.sim_revenue - bt.sim_cost) - (bt.revenue - bt.cost)
bt.groupby("action").agg(ad_group_months=("ad_group", "size"), sim_profit_change=("d_profit", "sum")).round(0)
""")
code(r"""
# Why do the bid increases lose money? Test whether an ad group's efficiency persists month to month.
from scipy.stats import spearmanr
p_ = df[df.conversions >= 30].sort_values(["ad_group", "month_num"]).copy()
p_["rel_roas"] = np.log(p_.roas) - np.log(p_.groupby("month_num").roas.transform("median"))  # vs that month's median
p_["prev_rel_roas"] = p_.groupby("ad_group").rel_roas.shift(1)
p_ = p_.dropna(subset=["prev_rel_roas"])
rho, pval = spearmanr(p_.prev_rel_roas, p_.rel_roas)
slope = np.polyfit(p_.prev_rel_roas, p_.rel_roas, 1)[0]
print(f"n = {len(p_)} consecutive ad-group months; Spearman rho = {rho:.2f} (p = {pval:.3f}); regression slope = {slope:.2f}")
""")
code(r"""
grid = []
for e in [0.25, 0.5, 1.0]:
    for cap in [0.1, 0.2, 0.3]:
        p = RuleParams(elasticity=e, max_change=cap); t = backtest_totals(backtest(df, p))
        _, tb = matched_blanket(df, p, t.sim_cost)
        grid.append({"elasticity": e, "cap": f"±{cap:.0%}", "sim_profit": t.sim_profit, "profit_lift": t.sim_profit - t.actual_profit,
                     "sim_roas": t.sim_roas, "conv_change": t.sim_conversions / t.actual_conversions - 1,
                     "rule_minus_equal_spend_blanket": t.sim_profit - tb.sim_profit})
grid = pd.DataFrame(grid)
display(grid.pivot(index="elasticity", columns="cap", values="profit_lift").round(0))
grid
""")
code(r"""
bt_m = bt.groupby("month", observed=True)[["cost", "revenue", "sim_cost", "sim_revenue"]].sum()
bt_m["actual_profit"] = bt_m.revenue - bt_m.cost; bt_m["sim_profit"] = bt_m.sim_revenue - bt_m.sim_cost
fig, ax = plt.subplots(figsize=(7.5, 3.4))
x = np.arange(len(bt_m)); w = 0.38
ax.bar(x - w/2 - 0.01, bt_m.actual_profit / 1e3, w, color=COL["grey"], label="Actual")
ax.bar(x + w/2 + 0.01, bt_m.sim_profit / 1e3, w, color=COL["blue"], label="With tCPA rule (simulated)")
ax.axhline(0, color=COL["muted"], lw=1)
ax.set_xticks(x, bt_m.index.astype(str)); ax.set_ylabel("Profit, $K"); ax.legend(loc="lower left", fontsize=8)
ax.set_title("Backtest: monthly profit, actual vs simulated rule\n(SIMULATED: assumes click elasticity 0.5, ±20% cap)", fontsize=10)
fig.savefig(FIG / "05_backtest_profit.png"); plt.show()
bt_m.round(0)
""")
md(r"""
**Read-out (simulated, base assumptions).**
- **Headline:** over August to November, the lagged rule cuts the loss from **−\$51.5K to about −\$29.3K** (+\$22K), lifts ROAS
  from **0.90 to about 0.94**, and costs about **2.4%** of conversions. Profit improves in every cell of the sensitivity grid.
- **The honest test: it does not beat a blanket cut of the same size.** At equal spend, the blanket cut does marginally
  *better* (by about \$1.3K at base; \$0.2K–\$3.5K across the grid). So in this simulation the gain comes from **bidding the
  account down toward break-even**, not from choosing which ad groups to cut.
- **Why:** the rule's bid *decreases* added profit, and its bid *increases* gave a chunk of it back (table above). Ad-group
  efficiency is only weakly persistent month to month (Spearman ρ ≈ 0.24; about half of last month's ROAS gap disappears the
  next month). Raising bids on last month's winners chases noise. The clearest case is **November**: after a strong October
  the rule raised bids, November regressed, and the simulated November loss is *worse* than actual (−\$34.7K vs −\$27.9K).
  The cut-only variant removes that loss (+\$38.5K vs actual) but still only ties a blanket cut of the same spend.
- **Perfect foresight** (+\$44.1K vs +\$22.1K for the lagged rule) shows what the one-month lag costs: half the potential gain.
  Monthly data is too slow for this account; in practice the rule should run weekly or daily on a trailing window.
- **Caveat on the simulation itself:** every ad group gets the same response curve, and CPC moves one-for-one with the bid,
  so any cut mechanically raises ROAS. That structurally favours simple cuts. A real account's bid landscape is uneven,
  which is exactly where ad-group-level rules earn their keep.
- **The rule alone doesn't make the account profitable.** Value per conversion (~\$6) sits below CPA in most ad groups. The
  structural fixes come from sections 4–5: cut "Sale", rein in Phrase on mobile, and raise value per conversion.
""")

md(r"""
## 9. Next-cycle (December) bid recommendations
The rule is applied to November, the latest month. **Caveat:** November CPCs are inflated by Black Friday/Cyber Monday, so in
practice I'd read these together with October's numbers before pushing them live.
""")
code(r"""
nov = df[df.month_num == 11]
rec = recommend(nov, base)
rec["new_max_cpc_index"] = rec.multiplier  # bids are unknown; express as a multiplier on the current bid
cols = ["ad_group", "match_type", "device", "keyword_theme", "clicks", "conversions", "cost", "revenue", "value_per_conv",
        "target_cpa", "actual_cpa", "multiplier", "action"]
display(rec.action.value_counts())
rec[cols].sort_values("cost", ascending=False)
""")

md("## 10. Exports for Excel and Tableau")
code(r"""
PROC = ROOT / "data" / "processed"; TAB = ROOT / "dashboard" / "tableau_data"; TAB.mkdir(parents=True, exist_ok=True)
fact = df[["ad_group", "month", "month_num", "month_start", "match_type", "device", "keyword", "keyword_theme",
           "impressions", "clicks", "conversions", "cost", "revenue", "sale_amount"]].copy()
fact.to_csv(TAB / "fact_adgroup_month.csv", index=False)

flags_out = flags[["ad_group", "month", "metric", "prev_value", "value", "pct_change", "account_median_change", "robust_z", "direction"]].copy()
flags_out.insert(2, "flag_type", "Statistical (MoM, |robust z| >= 3)")
rf_out = rf.assign(flag_type="Business rule", metric=rf.flag).drop(columns="flag")
pd.concat([flags_out, rf_out], ignore_index=True).to_csv(TAB / "anomaly_flags.csv", index=False)

rec[cols].to_csv(TAB / "bid_recommendations_dec.csv", index=False)
bt_out = bt[["ad_group", "month", "match_type", "device", "keyword_theme", "action", "multiplier", "clicks", "cost", "conversions",
             "revenue", "sim_clicks", "sim_cost", "sim_conversions", "sim_revenue"]]
bt_out.to_csv(TAB / "backtest_simulated.csv", index=False)
grid.to_csv(PROC / "backtest_sensitivity.csv", index=False); cmp.to_csv(PROC / "backtest_comparison.csv")
kw.to_csv(PROC / "keyword_theme_summary.csv", index=False); mtd.to_csv(PROC / "matchtype_device_summary.csv", index=False)
print(sorted(p.name for p in TAB.iterdir()))
""")

nb = nbf.v4.new_notebook(); nb["cells"] = cells
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
out = Path(__file__).with_name("paid_search_analysis.ipynb")
nbf.write(nb, out); print("wrote", out)
