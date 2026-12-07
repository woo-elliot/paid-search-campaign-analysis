"""Target-CPA bid adjustment rule and a month-by-month backtest.

Rule (applied once per month, per ad group, using the PREVIOUS month's results):
  target_cpa   = value per conversion / target ROAS        (value = revenue / conversions)
                 - uses the ad group's own value if it had >= min_conv conversions, else the account's
  multiplier   = target_cpa / actual_cpa, clipped to [1 - max_change, 1 + max_change]
  guards       - fewer than min_conv conversions: hold the bid (multiplier 1.0), unless the ad group spent
                   more than 2x target CPA with zero conversions, in which case cut by max_change

Simulation of what the next month would have looked like (ASSUMPTIONS, not observed data):
  clicks'  = clicks  * m ** elasticity     (click response to bid; not identifiable from this data, see notebook)
  cpc'     = cpc     * m                   (CPC moves one-for-one with the bid; conservative)
  CVR and value per conversion unchanged   (bids change traffic volume, not shopper intent)
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class RuleParams:
    target_roas: float = 1.0      # break-even on revenue
    max_change: float = 0.20      # +/-20% per cycle
    min_conv: int = 30            # minimum conversions to act on an ad group's own CPA
    elasticity: float = 0.5       # assumed click elasticity to bid (scenario input)
    allow_increase: bool = True   # False = "cut-only" variant (never raise a bid)


def recommend(prev: pd.DataFrame, p: RuleParams) -> pd.DataFrame:
    """prev: one row per ad group with impressions/clicks/conversions/cost/revenue. Returns multipliers."""
    r = prev.copy()
    acct_value = r["revenue"].sum() / r["conversions"].sum()
    own_value = r["revenue"] / r["conversions"].where(r["conversions"] > 0)
    enough = r["conversions"] >= p.min_conv
    r["value_per_conv"] = np.where(enough, own_value, acct_value)
    r["target_cpa"] = r["value_per_conv"] / p.target_roas
    r["actual_cpa"] = r["cost"] / r["conversions"].where(r["conversions"] > 0)
    raw = r["target_cpa"] / r["actual_cpa"]
    r["multiplier"] = np.where(enough, raw.clip(1 - p.max_change, 1 + p.max_change), 1.0)
    if not p.allow_increase:
        r["multiplier"] = r["multiplier"].clip(upper=1.0)
    dead_spend = (r["conversions"] == 0) & (r["cost"] > 2 * r["target_cpa"])
    r.loc[dead_spend, "multiplier"] = 1 - p.max_change
    r["action"] = np.select(
        [dead_spend, ~enough, r["multiplier"] < 0.995, r["multiplier"] > 1.005],
        ["Cut (spend, no conversions)", "Hold (low data)", "Decrease bid", "Increase bid"],
        default="Hold (on target)",
    )
    return r


def apply_to_month(actual: pd.DataFrame, mult: pd.Series, p: RuleParams) -> pd.DataFrame:
    """Re-cost an observed month as if bids had been scaled by `mult` (indexed by ad_group)."""
    a = actual.set_index("ad_group").copy()
    m = mult.reindex(a.index).fillna(1.0)  # ad groups new this month (no prior data) keep their bid
    a["multiplier"] = m
    cpc = a["cost"] / a["clicks"].where(a["clicks"] > 0)
    cvr = a["conversions"] / a["clicks"].where(a["clicks"] > 0)
    vpc = a["revenue"] / a["conversions"].where(a["conversions"] > 0)
    a["sim_clicks"] = a["clicks"] * m ** p.elasticity
    a["sim_cost"] = (a["sim_clicks"] * cpc * m).fillna(0)
    a["sim_conversions"] = (a["sim_clicks"] * cvr).fillna(0)
    a["sim_revenue"] = (a["sim_conversions"] * vpc).fillna(0)
    return a.reset_index()


def backtest(df: pd.DataFrame, p: RuleParams) -> pd.DataFrame:
    """For each month after the first, set bids from the prior month and re-cost the observed month."""
    out = []
    months = sorted(df["month_num"].unique())
    for prev_m, cur_m in zip(months[:-1], months[1:]):
        prev = df[df.month_num == prev_m]
        rec = recommend(prev, p).set_index("ad_group")
        cur = df[df.month_num == cur_m]
        sim = apply_to_month(cur, rec["multiplier"], p)
        sim["action"] = sim["ad_group"].map(rec["action"]).fillna("Hold (new ad group)")
        out.append(sim)
    return pd.concat(out, ignore_index=True)


def backtest_totals(bt: pd.DataFrame) -> pd.Series:
    t = bt[["clicks", "conversions", "cost", "revenue", "sim_clicks", "sim_conversions", "sim_cost", "sim_revenue"]].sum()
    return pd.Series({
        "actual_cost": t.cost, "sim_cost": t.sim_cost,
        "actual_revenue": t.revenue, "sim_revenue": t.sim_revenue,
        "actual_profit": t.revenue - t.cost, "sim_profit": t.sim_revenue - t.sim_cost,
        "actual_roas": t.revenue / t.cost, "sim_roas": t.sim_revenue / t.sim_cost,
        "actual_conversions": t.conversions, "sim_conversions": t.sim_conversions,
        "actual_cpa": t.cost / t.conversions, "sim_cpa": t.sim_cost / t.sim_conversions,
    })


def blanket_backtest(df: pd.DataFrame, p: RuleParams, m: float) -> pd.DataFrame:
    """Same months as backtest(), but every ad group gets the same multiplier m."""
    months = sorted(df["month_num"].unique())[1:]
    return pd.concat([apply_to_month(df[df.month_num == mo], pd.Series(m, index=df[df.month_num == mo].ad_group), p)
                      for mo in months], ignore_index=True)


def matched_blanket(df: pd.DataFrame, p: RuleParams, target_cost: float) -> tuple[float, pd.Series]:
    """Find the uniform multiplier whose simulated spend equals target_cost (fair comparison for a rule)."""
    from scipy.optimize import brentq
    m = brentq(lambda m: blanket_backtest(df, p, m)["sim_cost"].sum() - target_cost, 0.3, 1.5)
    return m, backtest_totals(blanket_backtest(df, p, m))
