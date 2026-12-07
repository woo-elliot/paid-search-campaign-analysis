"""Load the raw Kaggle file, parse ad-group names, recompute metrics, and run data-quality checks.

Source: "Shopping Mall Paid Search Campaign Dataset" (Kaggle, marceaxl82, CC0).
Grain: one row per ad group x month, July-November 2021.
"""
from pathlib import Path
import re

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "final_shop_6modata.csv"
PROCESSED = ROOT / "data" / "processed"

MONTHS = ["July", "August", "September", "October", "November"]
MONTH_NUM = {m: i + 7 for i, m in enumerate(MONTHS)}

# Ad group names look like "Shop - 1:1 - Desk - [shop coupon code]" or "Shop - Phrase - Mob - Free Shipping".
# Segment 2 = targeting type, segment 3 = device, segment 4 = keyword (1:1) or keyword theme.
MATCH_LABEL = {
    "1:1": "Exact (1:1 SKAG)",  # single-keyword ad groups; [brackets] are Google's exact-match notation
    "Exact": "Exact (themed)",
    "Phrase": "Phrase",
}
DEVICE_LABEL = {"Desk": "Desktop", "Mob": "Mobile"}


def parse_ad_group(name: str) -> dict:
    parts = [p.strip() for p in name.split(" - ")]
    if len(parts) != 4 or parts[0] != "Shop":
        raise ValueError(f"Unexpected ad group format: {name!r}")
    _, match, device, kw = parts
    is_bracketed = bool(re.fullmatch(r"\[.*\]", kw))
    keyword = kw.strip("[]")
    # Map each ad group to a comparable intent theme so 1:1 keywords and themed groups can be compared.
    theme_map = {
        "shop coupon code": "Coupon Code",
        "shop coupon": "Coupon",
        "shop discount code": "Discount Code",
        "shop promo code": "Promo Code",
        "shop promo": "Promo",
    }
    theme = theme_map.get(keyword, keyword)
    return {
        "match_type_raw": match,
        "match_type": MATCH_LABEL[match],
        "match_family": "Phrase" if match == "Phrase" else "Exact",
        "device": DEVICE_LABEL[device],
        "keyword": keyword,
        "keyword_theme": theme,
        "keyword_is_literal": is_bracketed,
    }


def add_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """Recompute rate metrics from raw counts. Ratios with a zero denominator are NaN, never 0."""
    out = df.copy()
    with np.errstate(divide="ignore", invalid="ignore"):
        out["ctr"] = out["clicks"] / out["impressions"].where(out["impressions"] > 0)
        out["cpc"] = out["cost"] / out["clicks"].where(out["clicks"] > 0)
        out["cvr"] = out["conversions"] / out["clicks"].where(out["clicks"] > 0)
        out["cpa"] = out["cost"] / out["conversions"].where(out["conversions"] > 0)
        out["roas"] = out["revenue"] / out["cost"].where(out["cost"] > 0)
        out["rev_per_conv"] = out["revenue"] / out["conversions"].where(out["conversions"] > 0)
        out["sale_per_conv"] = out["sale_amount"] / out["conversions"].where(out["conversions"] > 0)
    out["profit"] = out["revenue"] - out["cost"]
    return out


def summarize(df: pd.DataFrame, by) -> pd.DataFrame:
    """Aggregate counts, then recompute ratios (never average ratios)."""
    cols = ["impressions", "clicks", "conversions", "cost", "revenue", "sale_amount"]
    g = df.groupby(by, observed=True)[cols].sum().reset_index()
    return add_metrics(g)


def load_clean() -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = pd.read_csv(RAW)
    df = raw.rename(columns={
        "Ad Group": "ad_group", "Month": "month", "Impressions": "impressions", "Clicks": "clicks",
        "CTR": "ctr_reported", "Conversions": "conversions", "Conv Rate": "cvr_reported", "Cost": "cost",
        "CPC": "cpc_reported", "Revenue": "revenue", "Sale Amount": "sale_amount", "P&L": "pl_reported",
    })
    parsed = df["ad_group"].apply(parse_ad_group).apply(pd.Series)
    df = pd.concat([df, parsed], axis=1)
    df["month_num"] = df["month"].map(MONTH_NUM)
    df["month_start"] = pd.to_datetime("2021-" + df["month_num"].astype(str) + "-01")
    df["month"] = pd.Categorical(df["month"], categories=MONTHS, ordered=True)
    df = add_metrics(df)

    # ---- Data-quality checks: each check is one row in the DQ log ----
    checks = []

    def log(check, n_rows, detail):
        checks.append({"check": check, "rows_flagged": int(n_rows), "detail": detail})

    log("Missing values", raw.isna().sum().sum(), "Cells with nulls in the raw file")
    log("Duplicate ad group x month", df.duplicated(["ad_group", "month"]).sum(), "Should be 0")
    log("Clicks > impressions", (df.clicks > df.impressions).sum(), "Impossible; should be 0")
    log("Conversions > clicks", (df.conversions > df.clicks).sum(), "Possible with multi-conversion counting, but rare")
    d_ctr = (df.ctr_reported - df.ctr).abs()
    log("Reported CTR != clicks/impressions (>0.01)", (d_ctr > 0.01).sum(), f"Max abs diff {d_ctr.max():.3f}; reported CTR is rounded to 2dp")
    d_cpc = (df.cpc_reported - df.cpc).abs()
    log("Reported CPC != cost/clicks (>0.01)", (d_cpc > 0.01).sum(),
        f"Max abs diff {d_cpc.max():.2f}; all on low-click rows where cost is rounded to whole dollars")
    d_cvr = (df.cvr_reported - df.cvr).abs()
    log("Reported Conv Rate != conversions/clicks (>0.01)", (d_cvr > 0.01).sum(),
        f"Mean diff {(df.cvr_reported - df.cvr).mean():+.3f}; definition of the reported column could not be "
        "reproduced, so it is ignored and CVR is recomputed from counts")
    d_pl = (df.pl_reported - df.profit).abs()
    log("Reported P&L != revenue - cost (>$1)", (d_pl > 1).sum(),
        f"Max abs diff ${d_pl.max():.2f}; cost and revenue are stored as whole dollars, P&L with cents")
    log("Rows with spend but 0 conversions", ((df.cost > 0) & (df.conversions == 0)).sum(), "CPA undefined for these rows")
    counts = df.groupby("ad_group").size()
    partial = counts[counts < 5]
    log("Ad groups not live all 5 months", len(partial), "; ".join(f"{k} ({v} mo)" for k, v in partial.items()))
    dq = pd.DataFrame(checks)
    return df, dq


if __name__ == "__main__":
    PROCESSED.mkdir(parents=True, exist_ok=True)
    df, dq = load_clean()
    keep = ["ad_group", "month", "month_num", "month_start", "match_type", "match_family", "device", "keyword",
            "keyword_theme", "keyword_is_literal", "impressions", "clicks", "conversions", "cost", "revenue",
            "sale_amount", "ctr", "cpc", "cvr", "cpa", "roas", "rev_per_conv", "sale_per_conv", "profit"]
    df[keep].to_csv(PROCESSED / "adgroup_month.csv", index=False)
    dq.to_csv(PROCESSED / "data_quality_log.csv", index=False)
    print(dq.to_string(index=False))
