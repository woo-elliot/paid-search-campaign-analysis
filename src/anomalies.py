"""Flag ad-group months that moved unusually versus the rest of the account.

Method: for each ad group and metric, take the month-over-month log change. Subtract that month's
account-wide median change (so a seasonal shift that hits every ad group, e.g. November, is not an
anomaly). Score the remainder with a robust z-score (median / MAD) and flag |z| >= threshold.
Only months with enough volume in both months are scored, so tiny ad groups don't dominate.
"""
import numpy as np
import pandas as pd

METRICS = {"cpa": "CPA", "cpc": "CPC", "ctr": "CTR", "cvr": "CVR", "roas": "ROAS"}


def mom_anomalies(df: pd.DataFrame, min_clicks: int = 200, min_conv: int = 20, z_threshold: float = 3.0) -> pd.DataFrame:
    d = df.sort_values(["ad_group", "month_num"]).copy()
    rows = []
    for metric, label in METRICS.items():
        prev = d.groupby("ad_group")[metric].shift(1)
        prev_clicks = d.groupby("ad_group")["clicks"].shift(1)
        prev_conv = d.groupby("ad_group")["conversions"].shift(1)
        prev_month = d.groupby("ad_group")["month_num"].shift(1)
        ok = (
            (prev_month == d["month_num"] - 1)
            & (d["clicks"] >= min_clicks) & (prev_clicks >= min_clicks)
            & (d[metric] > 0) & (prev > 0)
        )
        if metric in ("cpa", "cvr", "roas"):
            ok &= (d["conversions"] >= min_conv) & (prev_conv >= min_conv)
        with np.errstate(divide="ignore", invalid="ignore"):
            chg = np.log((d[metric] / prev).where(ok))
        account_shift = chg.groupby(d["month_num"]).transform("median")
        resid = chg - account_shift
        mad = (resid - resid.median()).abs().median()
        z = (resid - resid.median()) / (1.4826 * mad)
        part = d.loc[ok, ["ad_group", "month", "month_num", "match_type", "device", "keyword_theme", "clicks", "conversions", "cost"]].copy()
        part["metric"] = label
        part["prev_value"] = prev[ok]
        part["value"] = d.loc[ok, metric]
        part["pct_change"] = np.exp(chg[ok]) - 1
        part["account_median_change"] = np.exp(account_shift[ok]) - 1
        part["robust_z"] = z[ok]
        rows.append(part)
    out = pd.concat(rows, ignore_index=True)
    out["is_anomaly"] = out["robust_z"].abs() >= z_threshold
    # Direction: is the move bad for the business?
    worse_if_up = out["metric"].isin(["CPA", "CPC"])
    out["direction"] = np.where((out["pct_change"] > 0) == worse_if_up, "worse", "better")
    return out


def rule_flags(df: pd.DataFrame, roas_floor: float = 0.7, min_cost: float = 1000) -> pd.DataFrame:
    """Simple business-rule flags a weekly/monthly report would carry alongside statistical anomalies."""
    flags = []
    for _, r in df.iterrows():
        if r.cost > 0 and r.conversions == 0:
            flags.append((r.ad_group, r.month, "Spend with zero conversions", f"${r.cost:,.0f} spent, 0 conversions"))
        elif r.cost >= min_cost and r.roas < roas_floor:
            flags.append((r.ad_group, r.month, f"ROAS below {roas_floor}", f"ROAS {r.roas:.2f} on ${r.cost:,.0f} spend"))
    return pd.DataFrame(flags, columns=["ad_group", "month", "flag", "detail"])
