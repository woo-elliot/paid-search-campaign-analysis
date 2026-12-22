"""Generate dashboard/paid_search_dashboard.twbx (Tableau workbook + .hyper extracts) from dashboard/tableau_data/*.csv.

Run from the repo root:  .venv/bin/python dashboard/build_twb.py
Then open the .twbx in Tableau Public and use File > Save to Tableau Public As.

Design notes
- Dashboard size 1366 x 768 (Tableau "Generic Desktop"), two tabs: Overview and Detail.
- Each chart reads a small pre-aggregated extract, so colour palettes can be bound to plain dimension columns
  (Tableau ignores palettes bound to aggregate calculations) and no worksheet needs a filter.
- Colours follow the notebook: blue = good / profit, red = bad / loss, greys = hold.
"""
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr
import tempfile
import zipfile

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TD = ROOT / "dashboard" / "tableau_data"
TWBX = Path(__import__("os").environ.get("TWBX_OUT", ROOT / "dashboard" / "paid_search_dashboard.twbx"))
REPO_URL = "github.com/woo-elliot/paid-search-campaign-analysis"
W, H = 1366, 768

# Look (2026-12-22 restyle): cream page, white cards with a thin ink outline, Georgia titles, a coral mono kicker.
# Fonts are ones Tableau Public renders on the web (Georgia, Courier New, Tableau's own).
BLUE, RED, GREY, DARKGREY, INK, MUTED = "#2F6BFF", "#FF5A36", "#c9c4ba", "#8a857c", "#1B1B1F", "#6E6A63"
CREAM, CORAL, CARD = "#FAF6EE", "#FF5A36", "#FFFFFF"
SERIF, MONO = "Georgia", "Courier New"
RAMP_BLUE = ["#E4EAFF", "#A9BBFF", "#5C82FF", "#1F3FCC"]
FMT_USD = "c&quot;$&quot;#,##0;-&quot;$&quot;#,##0"
FMT_USD2 = "c&quot;$&quot;#,##0.00"
FMT_X = "n0.00"
FMT_PCT = "p0.0%"
FMT_INT = "n#,##0"

# ------------------------------------------------------------------ data
fact = pd.read_csv(TD / "fact_adgroup_month.csv")
fact["month_label"] = fact["month"].str[:3]
MONTH_ORDER = {"Jul": 1, "Aug": 2, "Sep": 3, "Oct": 4, "Nov": 5}


def agg(df, by):
    g = df.groupby(by)[["impressions", "clicks", "conversions", "cost", "revenue"]].sum().reset_index()
    g["profit"] = g.revenue - g.cost
    g["roas"] = g.revenue / g.cost
    g["cpa"] = g.cost / g.conversions.where(g.conversions > 0)
    g["breakeven_cpa"] = g.revenue / g.conversions.where(g.conversions > 0)
    g["ctr"] = g.clicks / g.impressions
    g["cvr"] = g.conversions / g.clicks
    g["result"] = g.profit.ge(0).map({True: "Profit", False: "Loss"})
    return g


month = agg(fact, ["month_label"])
month["month_order"] = month.month_label.map(MONTH_ORDER)
theme = agg(fact, ["keyword_theme"])
mtd = agg(fact, ["match_type", "device"])

t = fact[["impressions", "clicks", "conversions", "cost", "revenue"]].sum()
kpi = pd.DataFrame([
    (1, "Spend", f"${t.cost / 1e3:,.0f}K"),
    (2, "Revenue", f"${t.revenue / 1e3:,.0f}K"),
    (3, "Profit", f"-${(t.cost - t.revenue) / 1e3:,.1f}K"),
    (4, "ROAS", f"{t.revenue / t.cost:.2f}"),
    (5, "CPA", f"${t.cost / t.conversions:.2f}"),
    (6, "Break-even CPA", f"${t.revenue / t.conversions:.2f}"),
    (7, "Conversions", f"{t.conversions / 1e3:,.1f}K"),
    (8, "CTR", f"{t.clicks / t.impressions:.1%}"),   # was one "CTR / CVR" tile: too wide, cut off on the web
    (9, "CVR", f"{t.conversions / t.clicks:.1%}"),
], columns=["kpi_order", "kpi", "kpi_value"])


def short(ag):
    return ag.str.replace("Shop - ", "", regex=False).str.replace("1:1", "SKAG", regex=False)


bids = pd.read_csv(TD / "bid_recommendations_dec.csv")
bids["ad_group_short"] = short(bids.ad_group)
bids["bid_change"] = bids["multiplier"] - 1
bids = bids[["ad_group_short", "ad_group", "match_type", "device", "keyword_theme", "action", "bid_change", "multiplier",
             "actual_cpa", "target_cpa", "conversions", "cost", "clicks", "revenue"]]
ACCT_VALUE = bids.revenue.sum() / bids.conversions.sum()   # November revenue per conversion, account-wide (rule fallback)

an = pd.read_csv(TD / "anomaly_flags.csv")
an = an[an["flag_type"].str.startswith("Statistical")].copy()
an["flag"] = short(an.ad_group).str.replace(" - ", " ", regex=False) + " · " + an.metric + " " + an.month.str[:3]
an["strength"] = an.robust_z.abs()
an = an[["flag", "ad_group", "month", "metric", "prev_value", "value", "pct_change", "account_median_change",
         "robust_z", "strength", "direction"]]
an_top = an.loc[an.robust_z.abs().nlargest(15).index]

# Ad group drill-down: one row per ad group x month, with that month's anomaly flags and the December bid joined on.
ag = agg(fact, ["ad_group", "month_label"])
ag["month_order"] = ag.month_label.map(MONTH_ORDER)
ag["ad_group_short"] = short(ag.ad_group)
ag = ag.merge(fact[["ad_group", "match_type", "device", "keyword_theme"]].drop_duplicates(), on="ad_group")
_fl = an.assign(month_label=an.month.str[:3], txt=an["metric"] + " " + an["pct_change"].map(lambda v: f"{v:+.0%}") + " (z "
                + an["robust_z"].map(lambda v: f"{v:.1f}") + ", " + an["direction"] + ")")
_fl = _fl.groupby(["ad_group", "month_label"]).txt.agg(" · ".join).rename("flags").reset_index()
ag = ag.merge(_fl, on=["ad_group", "month_label"], how="left")
ag["has_flag"] = ag["flags"].notna().map({True: "yes", False: "no"})
ag["flags"] = ag["flags"].fillna("")
_dec = bids.set_index("ad_group")[["action", "multiplier", "target_cpa", "actual_cpa"]].add_prefix("dec_")
ag = ag.join(_dec, on="ad_group")
ag["dec_action"] = ag["dec_action"].fillna("No November data")
ag = ag[["ad_group", "ad_group_short", "match_type", "device", "keyword_theme", "month_label", "month_order", "impressions",
         "clicks", "conversions", "cost", "revenue", "profit", "roas", "cpa", "breakeven_cpa", "ctr", "cvr", "flags",
         "has_flag", "dec_action", "dec_multiplier", "dec_target_cpa", "dec_actual_cpa"]]


def cols_for(df, fmts):
    out = []
    for c in df.columns:
        if df[c].dtype == object or str(df[c].dtype) in ("str", "string"):
            out.append((c, "string", "dimension", "nominal", None))
        else:
            out.append((c, "real", "measure", "quantitative", fmts.get(c, "n#,##0.00")))
    return out


MONEY = {"cost": FMT_USD, "revenue": FMT_USD, "profit": FMT_USD, "cpa": FMT_USD2, "breakeven_cpa": FMT_USD2,
         "actual_cpa": FMT_USD2, "target_cpa": FMT_USD2, "roas": FMT_X, "ctr": FMT_PCT, "cvr": FMT_PCT,
         "impressions": FMT_INT, "clicks": FMT_INT, "conversions": FMT_INT, "multiplier": "n0.00", "bid_change": "p+0%;-0%;0%",
         "pct_change": "p+0%;-0%;0%", "strength": "n0.0", "account_median_change": FMT_PCT, "robust_z": "n0.0", "month_order": "n0", "kpi_order": "n0",
         "dec_multiplier": "n0.00", "dec_target_cpa": FMT_USD2, "dec_actual_cpa": FMT_USD2}

SOURCES = {
    "kpi": ("Headline KPIs", kpi),
    "month": ("By month", month),
    "theme": ("By keyword theme", theme),
    "mtd": ("By match type and device", mtd),
    "bids_all": ("Bid recommendations (all)", bids),
    "anom_top": ("Anomaly flags (15 strongest)", an_top),
    "anom_all": ("Anomaly flags (all)", an),
    "adgroup": ("Ad group by month", ag),
}
COLS = {k: cols_for(df, MONEY) for k, (_, df) in SOURCES.items()}

PALETTES = {  # source: (column, {value: colour})
    "month": ("result", {"Profit": BLUE, "Loss": RED}),
    "theme": ("result", {"Profit": BLUE, "Loss": RED}),
    "bids_all": ("action", {"Decrease bid": RED, "Increase bid": BLUE, "Hold (low data)": GREY,
                            "Hold (on target)": DARKGREY, "Cut (spend, no conversions)": "#B3260B"}),
    "anom_top": ("direction", {"worse": RED, "better": BLUE}),
}
PALETTES["anom_all"] = PALETTES["anom_top"]
EXTRA_PALETTES = {"bids_all": [("wi_action", PALETTES["bids_all"][1])]}


# ------------------------------------------------------------------ parameters + calculated fields
# What-if sliders (Bid simulator) and the metric picker (Overview). Defaults = the rule as published (src/bidsim.py).
PARAMS = [  # name, caption, datatype, format, default, (min, max, step)
    ("p_cap", "Bid cap ±", "real", "p0%", 0.2, (0.05, 0.5, 0.05)),
    ("p_minconv", "Min conv.", "integer", "n0", 30, (0, 200, 10)),
    ("p_troas", "ROAS goal", "real", "n0.00", 1.0, (0.8, 1.5, 0.05)),
    ("p_elast", "Elasticity", "real", "n0.00", 0.5, (0.25, 1.0, 0.25)),
]
METRICS = ["Profit", "ROAS", "CPA", "CTR", "CVR"]


def params_cols():
    out = []
    for n, cap, dt, fmt, val, (lo, hi, step) in PARAMS:
        out.append(f"<column caption={quoteattr(cap)} datatype='{dt}' default-format='{fmt}' name='[{n}]' param-domain-type='range' "
                   f"role='measure' type='quantitative' value='{val}'><calculation class='tableau' formula='{val}' />"
                   f"<range granularity='{step}' max='{hi}' min='{lo}' /></column>")
    members = "".join(f"<member value='&quot;{m}&quot;' />" for m in METRICS)
    out.append("<column caption='Metric' datatype='string' name='[p_metric]' param-domain-type='list' role='measure' "
               "type='nominal' value='&quot;ROAS&quot;'><calculation class='tableau' formula='&quot;ROAS&quot;' />"
               f"<members>{members}</members></column>")
    return "\n".join(out)


PARAMS_DS = f"""
<datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>
  <aliases enabled='yes' />
{params_cols()}
</datasource>"""

P = "[Parameters]"
DEAD = f"[conversions] = 0 AND [cost] > 2 * [wi_target_cpa]"
LOW = f"([conversions] < {P}.[p_minconv] OR [conversions] = 0)"
CALCS = {  # source: [(name, caption, datatype, role, type, formula, format)]
    "bids_all": [
        ("wi_target_cpa", "Target CPA (what-if)", "real", "measure", "quantitative",
         f"(IF [conversions] >= {P}.[p_minconv] AND [conversions] > 0 THEN [revenue] / [conversions] ELSE {ACCT_VALUE:.6f} END)"
         f" / {P}.[p_troas]", FMT_USD2),
        ("wi_multiplier", "Bid multiplier (what-if)", "real", "measure", "quantitative",
         f"IF {DEAD} THEN 1 - {P}.[p_cap] ELSEIF {LOW} THEN 1 ELSE MAX(1 - {P}.[p_cap], MIN(1 + {P}.[p_cap], "
         f"[wi_target_cpa] / ([cost] / [conversions]))) END", "n0.00"),
        ("wi_bid_change", "Bid change (what-if)", "real", "measure", "quantitative", "[wi_multiplier] - 1", "p+0%;-0%;0%"),
        ("wi_action", "Action (what-if)", "string", "dimension", "nominal",
         f'IF {DEAD} THEN "Cut (spend, no conversions)" ELSEIF {LOW} THEN "Hold (low data)" '
         f'ELSEIF [wi_multiplier] < 0.995 THEN "Decrease bid" ELSEIF [wi_multiplier] > 1.005 THEN "Increase bid" '
         f'ELSE "Hold (on target)" END', None),
        # re-cost November at the new bids: clicks x m^elasticity, CPC x m, same CVR and value per conversion
        ("wi_sim_clicks", "Simulated clicks", "real", "measure", "quantitative",
         f"[clicks] * POWER([wi_multiplier], {P}.[p_elast])", FMT_INT),
        ("wi_sim_cost", "Simulated cost", "real", "measure", "quantitative",
         "IF [clicks] > 0 THEN [wi_sim_clicks] * [cost] / [clicks] * [wi_multiplier] ELSE 0 END", FMT_USD),
        ("wi_sim_rev", "Simulated revenue", "real", "measure", "quantitative",
         "IF [clicks] > 0 THEN [wi_sim_clicks] * [revenue] / [clicks] ELSE 0 END", FMT_USD),
        ("k_down", "Bids down", "integer", "measure", "quantitative", 'SUM(IF [wi_action] = "Decrease bid" THEN 1 ELSE 0 END)', "n0"),
        ("k_up", "Bids up", "integer", "measure", "quantitative", 'SUM(IF [wi_action] = "Increase bid" THEN 1 ELSE 0 END)', "n0"),
        ("k_hold", "Held", "integer", "measure", "quantitative",
         'SUM(IF STARTSWITH([wi_action], "Hold") OR STARTSWITH([wi_action], "Cut") THEN 1 ELSE 0 END)', "n0"),
        ("k_roas_now", "ROAS (actual)", "real", "measure", "quantitative", "SUM([revenue]) / SUM([cost])", "n0.00"),
        ("k_roas_sim", "ROAS (simulated)", "real", "measure", "quantitative", "SUM([wi_sim_rev]) / SUM([wi_sim_cost])", "n0.00"),
        ("k_profit_delta", "Profit change (simulated)", "real", "measure", "quantitative",
         "SUM([wi_sim_rev]) - SUM([wi_sim_cost]) - (SUM([revenue]) - SUM([cost]))",
         "c&quot;+$&quot;#,##0;&quot;-$&quot;#,##0"),
        ("k_spend_delta", "Spend change (simulated)", "real", "measure", "quantitative",
         "SUM([wi_sim_cost]) / SUM([cost]) - 1", "p+0.0%;-0.0%;0.0%"),
    ],
    "month": [
        ("ms_value", "Metric value", "real", "measure", "quantitative",
         f'CASE {P}.[p_metric] WHEN "Profit" THEN SUM([revenue]) - SUM([cost]) WHEN "ROAS" THEN SUM([revenue]) / SUM([cost]) '
         f'WHEN "CPA" THEN SUM([cost]) / SUM([conversions]) WHEN "CTR" THEN SUM([clicks]) / SUM([impressions]) '
         f'WHEN "CVR" THEN SUM([conversions]) / SUM([clicks]) END', "n#,##0.00"),
        ("ms_label", "Metric label", "string", "measure", "nominal",
         f'CASE {P}.[p_metric] WHEN "Profit" THEN (IF SUM([revenue]) < SUM([cost]) THEN "-$" ELSE "+$" END) '
         f'+ STR(ROUND(ABS(SUM([revenue]) - SUM([cost])) / 1000, 1)) + "K" '
         f'WHEN "ROAS" THEN STR(ROUND(SUM([revenue]) / SUM([cost]), 2)) '
         f'WHEN "CPA" THEN "$" + STR(ROUND(SUM([cost]) / SUM([conversions]), 2)) '
         f'WHEN "CTR" THEN STR(ROUND(100 * SUM([clicks]) / SUM([impressions]), 1)) + "%" '
         f'WHEN "CVR" THEN STR(ROUND(100 * SUM([conversions]) / SUM([clicks]), 1)) + "%" END', None),
    ],
    "adgroup": [
        ("ag_name", "Ad group", "string", "measure", "nominal",
         'IF COUNTD([ad_group]) = 1 THEN ATTR([ad_group_short]) ELSE "All ad groups" END', None),
        ("ag_desc", "Ad group details", "string", "measure", "nominal",
         'IF COUNTD([ad_group]) = 1 THEN ATTR([match_type]) + "  ·  " + ATTR([device]) + "  ·  " + ATTR([keyword_theme]) + " keywords" '
         'ELSE "Totals for all 40 ad groups" END', None),
        ("ag_profit", "Profit", "real", "measure", "quantitative", "SUM([revenue]) - SUM([cost])", FMT_USD),
        ("ag_roas", "ROAS", "real", "measure", "quantitative", "SUM([revenue]) / SUM([cost])", "n0.00"),
        ("ag_cpa", "CPA", "real", "measure", "quantitative", "SUM([cost]) / SUM([conversions])", FMT_USD2),
        ("ag_be", "Break-even CPA", "real", "measure", "quantitative", "SUM([revenue]) / SUM([conversions])", FMT_USD2),
        ("ag_cvr", "CVR", "real", "measure", "quantitative", "SUM([conversions]) / SUM([clicks])", FMT_PCT),
        ("ag_bid", "December bid", "string", "measure", "nominal",
         'IF COUNTD([ad_group]) = 1 THEN (IF ISNULL(AVG([dec_multiplier])) THEN ATTR([dec_action]) ELSE '
         '(IF AVG([dec_multiplier]) >= 1 THEN "+" ELSE "" END) + STR(ROUND((AVG([dec_multiplier]) - 1) * 100)) + "%  ·  " '
         '+ ATTR([dec_action]) + (IF ISNULL(AVG([dec_actual_cpa])) THEN "" ELSE "  ·  November CPA $" '
         '+ STR(ROUND(AVG([dec_actual_cpa]), 2)) + " vs target $" + STR(ROUND(AVG([dec_target_cpa]), 2)) END) END) '
         'ELSE "Published rule, November data. Open one ad group to see its bid." END', None),
        ("ag_flags", "Anomaly flags", "string", "measure", "nominal",
         'IF COUNTD([ad_group]) = 1 THEN (IF MAX([flags]) = "" THEN "No anomaly flag" ELSE "Flagged  " + MAX([flags]) END) '
         'ELSE STR(SUM(IF [has_flag] = "yes" THEN 1 ELSE 0 END)) + " ad groups flagged this month" END', None),
    ],
}
CALC = {k: {c[0]: c for c in v} for k, v in CALCS.items()}
USES_PARAMS = {"bids_all", "month"}


def calc_decl(key, name):
    n, cap, dt, role, typ, formula, fmt = CALC[key][name]
    f = f" default-format='{fmt}'" if fmt else ""
    return (f"<column caption={quoteattr(cap)} datatype='{dt}'{f} name='[{n}]' role='{role}' type='{typ}'>"
            f"<calculation class='tableau' formula={quoteattr(formula)} /></column>")


# ------------------------------------------------------------------ xml helpers
def ds(key):
    return f"federated.ps_{key}"


def is_calc(key, name):
    return name in CALC.get(key, {})


def is_agg_calc(key, name):  # formulas that aggregate themselves (no SUM() around them in the view)
    return is_calc(key, name) and name.split("_")[0] in ("k", "ms", "ag")


def col_decl(key, name):
    if is_calc(key, name):
        return calc_decl(key, name)
    n, dt, role, typ, fmt = next(c for c in COLS[key] if c[0] == name)
    f = f" default-format='{fmt}'" if fmt else ""
    cap = name.replace("_", " ").replace("roas", "ROAS").replace("cpa", "CPA").replace("ctr", "CTR").replace("cvr", "CVR")
    cap = cap[0].upper() + cap[1:]
    return f"<column caption={quoteattr(cap)} datatype='{dt}'{f} name='[{n}]' role='{role}' type='{typ}' />"


def is_dim(key, name):
    if is_calc(key, name):
        return CALC[key][name][4] == "nominal"
    return next(c[3] for c in COLS[key] if c[0] == name) == "nominal"


def ci(key, name):
    """column-instance name: dimensions -> none:..:nk, measures -> sum:..:qk, aggregate calcs -> usr:.."""
    if is_agg_calc(key, name):
        return f"[usr:{name}:{'nk' if is_dim(key, name) else 'qk'}]"
    return f"[none:{name}:nk]" if is_dim(key, name) else f"[sum:{name}:qk]"


def inst_decl(key, c):
    deriv = "User" if is_agg_calc(key, c) else ("None" if is_dim(key, c) else "Sum")
    return (f"<column-instance column='[{c}]' derivation='{deriv}' name='{ci(key, c)}' pivot='key' "
            f"type='{'nominal' if is_dim(key, c) else 'quantitative'}' />")


def F(key, name):
    return f"[{ds(key)}].{ci(key, name)}"


def datasource_xml(key):
    caption, _ = SOURCES[key]
    cols = "\n".join([col_decl(key, c[0]) for c in COLS[key]] + [calc_decl(key, c[0]) for c in CALCS.get(key, [])])
    style = ""
    pals = ([PALETTES[key]] if key in PALETTES else []) + EXTRA_PALETTES.get(key, [])
    if pals:
        inst, encs = "", ""
        for col, mapping in pals:
            maps = "".join(f"<map to='{c}'><bucket>&quot;{escape(v)}&quot;</bucket></map>" for v, c in mapping.items())
            inst += f"<column-instance column='[{col}]' derivation='None' name='[none:{col}:nk]' pivot='key' type='nominal' />"
            encs += f"<encoding attr='color' field='[none:{col}:nk]' type='palette'>{maps}</encoding>"
        style = f"{inst}<style><style-rule element='mark'>{encs}</style-rule></style>"
    return f"""
<datasource caption={quoteattr(caption)} inline='true' name='{ds(key)}' version='18.1'>
  <connection class='federated'>
    <named-connections>
      <named-connection caption='{key}' name='hyper.ps_{key}'>
        <connection authentication='auth-none' author-locale='en_US' class='hyper' dbname='Data/{key}.hyper' default-settings='yes' port='' sslmode='' username='tableau_internal_user' />
      </named-connection>
    </named-connections>
    <relation connection='hyper.ps_{key}' name='Extract' table='[Extract].[Extract]' type='table' />
  </connection>
  <aliases enabled='yes' />
{cols}
{style}
</datasource>"""


def title_xml(title, subtitle):
    sub = (f"<run>Æ&#10;</run><run fontcolor='{MUTED}' fontsize='9'>{escape(subtitle)}</run>") if subtitle else ""
    # "{metric}" in a title becomes the live value of the Metric parameter
    title = escape(title).replace("{metric}", "&lt;[Parameters].[p_metric]&gt;")
    return (f"<layout-options><title><formatted-text><run fontcolor='{INK}' fontname='{SERIF}' fontsize='13'>{title}</run>"
            f"{sub}</formatted-text></title></layout-options>")


def worksheet(name, key, title, subtitle, mark, rows, cols, used, color=None, text=None, tooltips=(), sort_by=None,
              sort_dir="ASC", sort_field=None, labels=False, hide_axis=(), extra_style="", ramp=None, row_header=None,
              lod=(), label_runs=None, mark_color=None):
    used = list(dict.fromkeys(list(used) + list(lod)))
    texts = [text] if isinstance(text, str) else list(text or [])
    on_shelf = {color, *texts}
    tooltips = [c for c in tooltips if c not in on_shelf]  # a field on two encodings invalidates the sheet
    ramp_xml = ""
    if ramp:
        ramp_xml = (f"<style-rule element='mark'><encoding attr='color' field='{F(key, color)}' type='custom-interpolated'>"
                    "<color-palette custom='true' name='' type='ordered-sequential'>"
                    + "".join(f"<color>{c}</color>" for c in ramp) + "</color-palette></encoding></style-rule>")
    # a calculated field needs every column it can reference declared too: declare the whole source then
    declared = ([c[0] for c in COLS[key]] + [c[0] for c in CALCS.get(key, [])]
                if any(is_calc(key, c) for c in used) else used)
    deps = "\n".join([col_decl(key, c) for c in declared] + [inst_decl(key, c) for c in used])
    param_ds = ""
    if key in USES_PARAMS and any(is_calc(key, c) for c in used) or "{metric}" in (title or ""):
        param_ds = f"<datasource-dependencies datasource='Parameters'>{params_cols()}</datasource-dependencies>"
    enc = ""
    if color:
        enc += f"<color column='{F(key, color)}' />"
    enc += "".join(f"<text column='{F(key, c)}' />" for c in texts)
    enc += "".join(f"<lod column='{F(key, c)}' />" for c in lod)
    enc += "".join(f"<tooltip column='{F(key, c)}' />" for c in tooltips)
    sort = (f"<computed-sort column='{F(key, sort_field)}' direction='{sort_dir}' using='{F(key, sort_by)}' />"
            if sort_by else "")
    axis = "".join(f"<format attr='title' class='0' field='{F(key, c)}' scope='{scope}' value='' />" for c, scope in hide_axis)
    lab = ("<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' />"
           if labels else "")
    # Bar labels were cut off with ".."; a fixed row-header width (column, px) shows them whole.
    hdr_w = f"<format attr='width' field='{F(key, row_header[0])}' value='{row_header[1]}' />" if row_header else ""
    return f"""
<worksheet name={quoteattr(name)}>
  {title_xml(title, subtitle)}
  <table>
    <view>
      <datasources><datasource caption={quoteattr(SOURCES[key][0])} name='{ds(key)}' />{"<datasource name='Parameters' />" if param_ds else ""}</datasources>
      <datasource-dependencies datasource='{ds(key)}'>
{deps}
      </datasource-dependencies>
      {param_ds}
      {sort}
      <aggregation value='true' />
    </view>
    <style>
      <style-rule element='axis'>{axis}</style-rule>
      <style-rule element='worksheet'>
        <format attr='display-field-labels' scope='cols' value='false' />
        <format attr='display-field-labels' scope='rows' value='false' />
      </style-rule>
      <style-rule element='table'><format attr='show-null-value-warning' value='false' /></style-rule>
      <style-rule element='gridline'><format attr='line-visibility' scope='cols' value='off' /></style-rule>
      <style-rule element='header'><format attr='color' value='{MUTED}' /><format attr='font-size' value='9' />{hdr_w}</style-rule>
      <style-rule element='gridline'><format attr='stroke-color' scope='rows' value='#EFEAE0' /></style-rule>
      {ramp_xml}
      {extra_style}
    </style>
    <panes>
      <pane selection-relaxation-option='selection-relaxation-allow'>
        <view><breakdown value='auto' /></view>
        <mark class='{mark}' />
        <encodings>{enc}</encodings>
        {custom_label(key, label_runs)}
        <style><style-rule element='mark'>{lab}{"" if color else f"<format attr='mark-color' value='{mark_color or (INK if mark == 'Line' else BLUE)}' />"}</style-rule></style>
      </pane>
    </panes>
    <rows>{rows}</rows>
    <cols>{cols}</cols>
  </table>
</worksheet>"""


def custom_label(key, runs):
    """runs: (text_or_field, size, colour[, font, bold]); a field is written as "=name"; "\n" is a line break."""
    if not runs:
        return ""
    out = []
    for r in runs:
        txt, size, colour = r[:3]
        font = f" fontname='{r[3]}'" if len(r) > 3 and r[3] else ""
        bold = " bold='true'" if len(r) > 4 and r[4] else ""
        if txt == "\n":
            out.append("<run>Æ&#10;</run>")
        elif txt.startswith("="):
            out.append(f"<run fontcolor='{colour}'{font} fontsize='{size}'{bold}><![CDATA[<{F(key, txt[1:])}>]]></run>")
        else:
            out.append(f"<run fontcolor='{colour}'{font} fontsize='{size}'{bold}>{escape(txt)}</run>")
    return f"<customized-label><formatted-text>{''.join(out)}</formatted-text></customized-label>"


# ------------------------------------------------------------------ worksheets
WS = {}

WS["KPIs"] = worksheet(
    "KPIs", "kpi", "Jul-Nov 2021 at a glance", None, "Text",
    rows="", cols=F("kpi", "kpi"), used=["kpi", "kpi_value", "kpi_order"], text="kpi_value",
    sort_by="kpi_order", sort_field="kpi",
    extra_style=(f"<style-rule element='cell'><format attr='font-size' value='22' /><format attr='font-family' value='{SERIF}' />"
                 f"<format attr='color' value='{INK}' /><format attr='text-align' value='center' /></style-rule>"
                 f"<style-rule element='header'><format attr='font-size' value='9' /><format attr='color' value='{MUTED}' />"
                 f"<format attr='text-align' value='center' /></style-rule>"
                 "<style-rule element='gridline'><format attr='line-visibility' scope='rows' value='off' /></style-rule>"))

MONTH_TIPS = ["cost", "revenue", "roas", "cpa", "breakeven_cpa", "conversions", "ctr", "cvr"]
WS["Profit by Month"] = worksheet(
    "Profit by Month", "month", "Profit by month", "Revenue minus cost. Only October cleared break-even.", "Bar",
    rows=F("month", "profit"), cols=F("month", "month_label"),
    used=["month_label", "month_order", "profit", "result"] + MONTH_TIPS, color="result", tooltips=MONTH_TIPS,
    sort_by="month_order", sort_field="month_label", labels=True, hide_axis=[("profit", "rows")])

WS["Match Type x Device"] = worksheet(
    "Match Type x Device", "mtd", "ROAS by match type and device", "Darker = better. Phrase on mobile is the weakest cell.",
    "Square", rows=F("mtd", "match_type"), cols=F("mtd", "device"),
    used=["match_type", "device", "roas", "cost", "cpa", "cvr", "profit"], color="roas", text="roas",
    tooltips=["cost", "cpa", "cvr", "profit"], ramp=RAMP_BLUE, labels=True,
    extra_style=("<style-rule element='cell'><format attr='font-size' value='13' /><format attr='font-weight' value='bold' />"
                 "<format attr='text-align' value='center' /></style-rule>"))

WS["Keyword Theme Profit"] = worksheet(
    "Keyword Theme Profit", "theme", "Profit by keyword theme", "Coupon themes carry the spend; 'Sale' is worst (ROAS 0.40).",
    "Bar", rows=F("theme", "keyword_theme"), cols=F("theme", "profit"),
    used=["keyword_theme", "profit", "result", "roas", "cost", "cpa", "breakeven_cpa", "cvr"], color="result",
    tooltips=["roas", "cost", "cpa", "breakeven_cpa", "cvr"], sort_by="profit", sort_field="keyword_theme",
    labels=True, hide_axis=[("profit", "cols")])


WS["Metric by Month"] = worksheet(
    "Metric by Month", "month", "{metric} by month", "Pick a metric above. Blue months made money, red lost it.", "Bar",
    rows=F("month", "ms_value"), cols=F("month", "month_label"),
    used=["month_label", "month_order", "ms_value", "ms_label", "result"] + MONTH_TIPS, color="result", text="ms_label",
    tooltips=MONTH_TIPS, sort_by="month_order", sort_field="month_label", labels=True, hide_axis=[("ms_value", "rows")])

BID_TIPS = ["wi_multiplier", "wi_target_cpa", "actual_cpa", "conversions", "cost"]


def bids_ws(name, title, subtitle, label_px):
    """Bid bars follow the what-if sliders (Bid simulator tab); at the default slider values they equal the published rule."""
    return worksheet(
        name, "bids_all", title, subtitle, "Bar", rows=F("bids_all", "ad_group_short"), cols=F("bids_all", "wi_bid_change"),
        used=["ad_group_short", "wi_bid_change", "wi_action"] + BID_TIPS,
        color="wi_action", tooltips=BID_TIPS, sort_by="wi_bid_change",
        sort_field="ad_group_short", labels=True, hide_axis=[("wi_bid_change", "cols")],
        row_header=("ad_group_short", label_px), lod=["ad_group"])


def anom_ws(name, key, title, subtitle, label_px):
    return worksheet(
        name, key, title, subtitle, "Bar", rows=F(key, "flag"), cols=F(key, "strength"),
        used=["flag", "strength", "direction", "pct_change", "prev_value", "value", "account_median_change", "robust_z"],
        color="direction", text="pct_change",
        tooltips=["prev_value", "value", "account_median_change", "robust_z"], sort_by="strength", sort_field="flag",
        sort_dir="DESC", labels=True, hide_axis=[("strength", "cols")],
        row_header=("flag", label_px), lod=["ad_group"])


WS["Bid Recs (Overview)"] = bids_ws("Bid Recs (Overview)", "Next-cycle bid changes",
                                    "All 39 ad groups (scroll). Click a bar to open the ad group.", 205)
WS["Anomalies (Top 15)"] = anom_ws("Anomalies (Top 15)", "anom_top", "Biggest anomalies",
                                   "Bar = |robust z|, label = change, red = worse. Click to open.", 215)
WS["Bid Sim (All)"] = bids_ws("Bid Sim (All)", "Bid change per ad group at these settings",
                              "Max-CPC change from November data. Click a bar to open the ad group.", 230)
WS["Anomalies (All)"] = anom_ws("Anomalies (All)", "anom_all", "All 32 anomaly flags",
                                "Bar = |robust z| of the monthly change, net of the account's move (flag at 3). Label = raw change.", 240)

# One text card that restates the sliders' result in words
WS["Sim Summary"] = worksheet(
    "Sim Summary", "bids_all", "What these settings would do", None, "Text", rows="", cols="",
    used=["k_down", "k_up", "k_hold", "k_roas_now", "k_roas_sim", "k_profit_delta", "k_spend_delta"],
    text=["k_down", "k_up", "k_hold", "k_roas_now", "k_roas_sim", "k_profit_delta", "k_spend_delta"],
    labels=True,
    label_runs=[("=k_down", 22, BLUE, SERIF), (" down   ", 10, MUTED), ("=k_up", 22, BLUE, SERIF), (" up   ", 10, MUTED),
                ("=k_hold", 22, INK, SERIF), (" held or cut", 10, MUTED), ("\n", 6, INK),
                ("November ROAS  ", 10, MUTED), ("=k_roas_now", 22, INK, SERIF), ("  →  ", 14, MUTED),
                ("=k_roas_sim", 22, BLUE, SERIF), ("  simulated", 10, MUTED), ("\n", 6, INK),
                ("Profit  ", 10, MUTED), ("=k_profit_delta", 22, BLUE, SERIF), ("   spend  ", 10, MUTED),
                ("=k_spend_delta", 22, INK, SERIF), ("\n", 6, INK),
                ("Simulated on November traffic. Clicks move with bid^elasticity, CPC with the bid, conversion rate "
                 "and value per conversion stay the same.", 8, MUTED)],
    extra_style="<style-rule element='cell'><format attr='text-align' value='left' /><format attr='vertical-align' value='top' /></style-rule>")

# ---- Ad group drill-down (filtered by the click actions below; with nothing picked it shows the account)
AG_TIPS = ["impressions", "clicks", "conversions", "cost", "revenue"]
WS["AG Header"] = worksheet(
    "AG Header", "adgroup", "", None, "Text", rows="", cols="",
    used=["ag_name", "ag_desc", "ag_bid"], text=["ag_name", "ag_desc", "ag_bid"],
    labels=True,
    label_runs=[("=ag_name", 20, INK, SERIF), ("\n", 4, INK), ("=ag_desc", 10, MUTED), ("\n", 8, INK),
                ("DECEMBER BID   ", 8, CORAL, MONO, True), ("=ag_bid", 11, INK)],
    extra_style="<style-rule element='cell'><format attr='text-align' value='left' /><format attr='vertical-align' value='top' /></style-rule>")
WS["AG Profit"] = worksheet(
    "AG Profit", "adgroup", "Profit by month", "Revenue minus cost.", "Bar",
    rows=F("adgroup", "ag_profit"), cols=F("adgroup", "month_label"),
    used=["month_label", "month_order", "ag_profit", "ag_roas"] + AG_TIPS, tooltips=["ag_roas"] + AG_TIPS,
    sort_by="month_order", sort_field="month_label", labels=True, hide_axis=[("ag_profit", "rows")], mark_color=INK)
WS["AG ROAS"] = worksheet(
    "AG ROAS", "adgroup", "ROAS by month", "Revenue / cost. Above 1.00 = made money.", "Line",
    rows=F("adgroup", "ag_roas"), cols=F("adgroup", "month_label"),
    used=["month_label", "month_order", "ag_roas", "ag_profit"] + AG_TIPS, tooltips=["ag_profit"] + AG_TIPS,
    sort_by="month_order", sort_field="month_label", labels=True, hide_axis=[("ag_roas", "rows")])
WS["AG Months"] = worksheet(
    "AG Months", "adgroup", "Month by month  ·  CPA above break-even means each sale lost money", None, "Text",
    rows=F("adgroup", "month_label"), cols="",
    used=["month_label", "month_order", "cost", "revenue", "conversions", "ag_cpa", "ag_be", "ag_cvr", "ag_flags"],
    text=["cost", "revenue", "conversions", "ag_cpa", "ag_be", "ag_cvr", "ag_flags"],
    sort_by="month_order", sort_field="month_label", labels=True,
    label_runs=[("Spend ", 9, MUTED), ("=cost", 11, INK), ("   Revenue ", 9, MUTED), ("=revenue", 11, INK),
                ("   Conversions ", 9, MUTED), ("=conversions", 11, INK), ("   CPA ", 9, MUTED), ("=ag_cpa", 11, INK, None, True),
                (" vs break-even ", 9, MUTED), ("=ag_be", 11, INK), ("   CVR ", 9, MUTED), ("=ag_cvr", 11, INK),
                ("\n", 4, INK), ("=ag_flags", 9, CORAL)],
    extra_style="<style-rule element='cell'><format attr='text-align' value='left' /></style-rule>")

OVERVIEW = ["KPIs", "Profit by Month", "Metric by Month", "Match Type x Device", "Keyword Theme Profit",
            "Bid Recs (Overview)", "Anomalies (Top 15)"]
SIM = ["Sim Summary", "Bid Sim (All)"]
ADG = ["AG Header", "AG Profit", "AG ROAS", "AG Months"]
ANOM = ["Anomalies (All)"]

# ------------------------------------------------------------------ dashboards
# One pixel grid for every page (1366 x 768). Cards carry a 5 px margin, so tiles placed edge to edge leave
# 10 px gutters, and every text box has padding so no text touches a border or the page edge.
footer = ["Data: Kaggle 'Shopping Mall Paid Search Campaign Dataset' (CC0), an anonymized 2021 Google Search campaign, monthly.",
          "Bid changes and simulated figures are model output, not observed results. Method and code: " + REPO_URL]

PAD = 8                    # page edge to the outer box of every zone (cards add their 5 px margin inside it)
HEAD = (4, 94)             # header band, y from-to in px
NAV = (96, 130)            # navigation buttons
BODY = (130, 722)          # charts
FOOT = (722, 766)          # footer
LEFT, RIGHT = PAD, W - PAD  # usable width 1350 px


def X(px):
    return round(px / W * 100000)


def Y(px):
    return round(px / H * 100000)


def box(x0, y0, x1, y1):
    """px rectangle -> zone attributes"""
    return f"h='{Y(y1) - Y(y0)}' w='{X(x1) - X(x0)}' x='{X(x0)}' y='{Y(y0)}'"


CARD_STYLE = (f"<zone-style><format attr='border-color' value='{INK}' /><format attr='border-style' value='solid' />"
              f"<format attr='border-width' value='1' /><format attr='margin' value='5' /><format attr='padding' value='8' />"
              f"<format attr='background-color' value='{CARD}' /></zone-style>")
TEXT_STYLE = "<zone-style><format attr='margin' value='0' /><format attr='padding' value='5' /></zone-style>"
FINDING_STYLE = CARD_STYLE.replace("value='8' />", "value='18' />")


def text_zone(zid, rect, runs, style=TEXT_STYLE):
    """runs: (text, size, bold, colour[, font]); "\\n" is a line break."""
    def run(txt, s, b, c, font=None):
        if txt == "\\n":
            return "<run>Æ&#10;</run>"
        f = f" fontname='{font}'" if font else ""
        return (f"<run fontalignment='0' fontcolor='{c}'{f} fontsize='{s}'{' bold=' + chr(39) + 'true' + chr(39) if b else ''}>"
                f"{escape(txt)}</run>")
    body = "".join(run(*r) for r in runs)
    return f"<zone {box(*rect)} id='{zid}' type-v2='text'><formatted-text>{body}</formatted-text>{style}</zone>"


def sheet_zone(zid, name, rect, show_title=True):
    st = "" if show_title else " show-title='false'"
    return f"<zone {box(*rect)} id='{zid}' name={quoteattr(name)}{st}>{CARD_STYLE}</zone>"


def param_zone(zid, param, rect, mode="slider"):
    return f"<zone {box(*rect)} id='{zid}' mode='{mode}' param='[Parameters].[{param}]' type-v2='paramctrl'>{CARD_STYLE}</zone>"


def window_id(name):
    return "{" + str(__import__("uuid").uuid5(__import__("uuid").NAMESPACE_URL, "ps-window:" + name)).upper() + "}"


PAGE_NAMES = ["Overview", "Findings", "Bid simulator", "Ad group", "Anomalies"]


def nav(first_id, current):
    """One Tableau navigation button per page; the current page is marked and shaded."""
    bw = (RIGHT - LEFT) / len(PAGE_NAMES)
    out = []
    for i, target in enumerate(PAGE_NAMES):
        on = target == current
        style = (f"<zone-style><format attr='border-color' value='{INK}' /><format attr='border-style' value='solid' />"
                 f"<format attr='border-width' value='1' /><format attr='margin' value='5' />"
                 f"<format attr='background-color' value='{'#EFE6D6' if on else CARD}' /></zone-style>")
        out.append(f"<zone {box(LEFT + i * bw, NAV[0], LEFT + (i + 1) * bw, NAV[1])} id='{first_id + i}' type-v2='dashboard-object'>"
                   f"<button action='tabdoc:goto-sheet window-id=&quot;{window_id(target)}&quot;' button-type='text'>"
                   f"<button-visual-state><caption>{'● ' if on else ''}{escape(target)}</caption></button-visual-state></button>"
                   f"{style}</zone>")
    return "\n".join(out)


DS_LIST = "".join(f"<datasource caption={quoteattr(c)} name='{ds(k)}' />" for k, (c, _) in SOURCES.items())


def dashboard(name, zones):
    return f"""
<dashboard name={quoteattr(name)}>
  <style><style-rule element='table'><format attr='background-color' value='{CREAM}' /></style-rule></style>
  <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />
  <datasources>{DS_LIST}<datasource name='Parameters' /></datasources>
  <zones>
    <zone h='100000' id='1' type-v2='layout-basic' w='100000' x='0' y='0'>
{zones}
{nav(90, name)}
{text_zone(99, (LEFT, FOOT[0], RIGHT, FOOT[1]), [(footer[0], 8, False, MUTED), ("\\n", 8, False, MUTED), (footer[1], 8, False, MUTED)])}
    </zone>
  </zones>
</dashboard>"""


def header(zid, kicker, title, sub):
    return text_zone(zid, (LEFT, HEAD[0], RIGHT, HEAD[1]),
                     [(kicker, 8, True, CORAL, MONO), ("\\n", 4, False, INK), (title, 22, False, INK, SERIF),
                      ("\\n", 4, False, INK), (sub, 9, False, MUTED)])


SUB = ("Anonymized US shopping-mall coupon campaign, Google Search, Jul-Nov 2021. Lost money in 4 of 5 months. "
       "Click a theme or a grid cell to filter the bids, click any ad group bar to open it.")

T, B = BODY
cols3 = [LEFT + i * (RIGHT - LEFT) / 3 for i in range(4)]
k1, r1 = T + 86, T + 86 + 246          # KPI band, first chart row
overview = "\n".join([
    header(2, "PAID SEARCH  ·  GOOGLE ADS  ·  JUL–NOV 2021", "Paid search: what lost money, and what to bid next", SUB),
    sheet_zone(3, "KPIs", (LEFT, T, RIGHT, k1), show_title=False),
    sheet_zone(4, "Profit by Month", (cols3[0], k1, cols3[1], r1)),
    param_zone(11, "p_metric", (cols3[1], k1, cols3[2], k1 + 46), mode="compact"),
    sheet_zone(5, "Metric by Month", (cols3[1], k1 + 46, cols3[2], r1)),
    sheet_zone(6, "Match Type x Device", (cols3[2], k1, cols3[3], r1)),
    sheet_zone(7, "Keyword Theme Profit", (cols3[0], r1, cols3[1], B)),
    sheet_zone(8, "Bid Recs (Overview)", (cols3[1], r1, cols3[2], B)),
    sheet_zone(9, "Anomalies (Top 15)", (cols3[2], r1, cols3[3], B)),
])

# Findings: the four things to take away, each tied to the chart that shows it
FINDINGS = [
    ("$6.62 vs $5.85", "Every sale cost more than it earned",
     "A conversion brought in $5.85 of revenue and cost $6.62 to buy. That gap is the -$73.4K loss. "
     "Only October cleared break-even (ROAS 1.01), and the Black Friday month fell back to 0.90.",
     "See: Overview, Profit by month and the metric picker"),
    ("ROAS 0.40", "'Sale' keywords are the worst spend",
     "$10.6K spent on 'sale' searches at a 4.0% conversion rate against 10.4% for the account. "
     "They hold 18 of the 32 anomaly flags. Cheaper clicks won't fix intent: pause them or send them to a sale page.",
     "See: Overview, Profit by keyword theme, then Anomalies"),
    ("ROAS 0.72", "Phrase match on mobile is the weakest cell",
     "Phrase on mobile returned 72 cents per dollar over the five months. Exact single-keyword groups "
     "carry 73% of spend at 0.89. Lower the mobile bid on Phrase and add negatives.",
     "See: Overview, ROAS by match type and device (click the cell)"),
    ("26 of 39", "The bid rule mostly cuts, and the cut is the value",
     "Bidding to break-even CPA lowers 26 of 39 ad groups. Re-costed on November traffic, ROAS goes 0.90 to 0.98 "
     "(simulated). It did not beat a flat cut of the same spend, so the gain is in bidding the account down.",
     "Try it: Bid simulator tab"),
]
mx, my = (LEFT + RIGHT) / 2, (T + B) / 2
fpos = [(LEFT, T, mx, my), (mx, T, RIGHT, my), (LEFT, my, mx, B), (mx, my, RIGHT, B)]
findings = "\n".join(
    [header(2, "FINDINGS", "Four things this account says",
            "The numbers behind each are on the other tabs. Simulated figures are model output, not observed results.")]
    + [text_zone(3 + i, rect, [(big, 40, False, CORAL, SERIF), ("\\n", 6, False, INK), (head, 17, True, INK, SERIF),
                               ("\\n", 6, False, INK), (body, 12, False, INK), ("\\n", 8, False, INK),
                               (see, 9, True, MUTED, MONO)], style=FINDING_STYLE)
       for i, ((big, head, body, see), rect) in enumerate(zip(FINDINGS, fpos))])

lw, ph = 420, 54
sim = "\n".join(
    [header(2, "BID SIMULATOR  ·  WHAT IF", "Change the rule, watch the bids move",
            "Target CPA = revenue per conversion / target ROAS. The bid moves toward it, capped, and holds when data is thin. "
            "The Overview bid chart follows these sliders too.")]
    + [param_zone(3 + i, p, (LEFT, T + i * ph, LEFT + lw, T + (i + 1) * ph))
       for i, p in enumerate(["p_cap", "p_minconv", "p_troas", "p_elast"])]
    + [sheet_zone(7, "Sim Summary", (LEFT, T + 4 * ph, LEFT + lw, B)),
       sheet_zone(8, "Bid Sim (All)", (LEFT + lw, T, RIGHT, B))])

a1, a2 = T + 100, T + 100 + 236
adg = "\n".join([
    header(2, "AD GROUP DRILL-DOWN", "One ad group, month by month",
           "Click a bar on Overview, Bid simulator or Anomalies to pick one. With nothing picked it shows the whole account."),
    sheet_zone(3, "AG Header", (LEFT, T, RIGHT, a1), show_title=False),
    sheet_zone(4, "AG Profit", (LEFT, a1, mx, a2)),
    sheet_zone(5, "AG ROAS", (mx, a1, RIGHT, a2)),
    sheet_zone(6, "AG Months", (LEFT, a2, RIGHT, B)),
])
anom = "\n".join([
    header(2, "THE FINE PRINT", "Every anomaly flag", "Hover any bar for the numbers behind it, click one to open its ad group."),
    sheet_zone(3, "Anomalies (All)", (LEFT, T, RIGHT, B)),
])
TABS = [("Overview", overview, OVERVIEW), ("Findings", findings, []), ("Bid simulator", sim, SIM),
        ("Ad group", adg, ADG), ("Anomalies", anom, ANOM)]
assert [n for n, _, _ in TABS] == PAGE_NAMES
DASH = "".join(dashboard(n, z) for n, z, _ in TABS)


# ------------------------------------------------------------------ actions (click to filter, click to drill)
def esc_name(n):
    return n.replace(" ", "%20")


def filter_action(i, caption, src_dash, src_sheet, target_dash, key, fields, exclude=()):
    expr = "&amp;".join(f"%5B{ds(key)}%5D.%5B{f}%5D~s0=&lt;[{f}]~na&gt;" for f in fields)
    ex = f"<param name='exclude' value={quoteattr(','.join(exclude))} />" if exclude else ""
    return (f"<action caption={quoteattr(caption)} name='[Action{i}_PS{i:028d}]'>"
            f"<activation auto-clear='true' type='on-select' />"
            f"<source dashboard={quoteattr(src_dash)} type='sheet' worksheet={quoteattr(src_sheet)} />"
            f"<link caption={quoteattr(caption)} delimiter=',' escape='\\' expression='tsl:{esc_name(target_dash)}?{expr}' "
            f"include-null='true' multi-select='true' url-escape='true' />"
            f"<command command='tsc:tsl-filter'>{ex}<param name='target' value={quoteattr(target_dash)} /></command></action>")


not_bids = [s for s in OVERVIEW if s != "Bid Recs (Overview)"]
ACTIONS = [
    filter_action(1, "Open ad group (bids)", "Overview", "Bid Recs (Overview)", "Ad group", "adgroup", ["ad_group"]),
    filter_action(2, "Open ad group (anomalies)", "Overview", "Anomalies (Top 15)", "Ad group", "adgroup", ["ad_group"]),
    filter_action(3, "Open ad group (simulator)", "Bid simulator", "Bid Sim (All)", "Ad group", "adgroup", ["ad_group"]),
    filter_action(4, "Open ad group (all anomalies)", "Anomalies", "Anomalies (All)", "Ad group", "adgroup", ["ad_group"]),
    filter_action(5, "Filter bids by theme", "Overview", "Keyword Theme Profit", "Overview", "bids_all", ["keyword_theme"],
                  exclude=not_bids),
    filter_action(6, "Filter bids by match type and device", "Overview", "Match Type x Device", "Overview", "bids_all",
                  ["match_type", "device"], exclude=not_bids),
]
ACTION_DEPS = "".join(
    f"<datasource-dependencies datasource='{ds(k)}'>{''.join(col_decl(k, c) for c in cols)}</datasource-dependencies>"
    for k, cols in [("adgroup", ["ad_group"]), ("bids_all", ["ad_group", "keyword_theme", "match_type", "device"]),
                    ("anom_top", ["ad_group"]), ("anom_all", ["ad_group"]), ("theme", ["keyword_theme"]),
                    ("mtd", ["match_type", "device"])])
ACTIONS_XML = (f"<actions>{''.join(ACTIONS)}<datasources>"
               + "".join(f"<datasource caption={quoteattr(SOURCES[k][0])} name='{ds(k)}' />"
                         for k in ["adgroup", "bids_all", "anom_top", "anom_all", "theme", "mtd"])
               + f"</datasources>{ACTION_DEPS}</actions>")

# Dashboards first (Overview open), then every worksheet hidden, so the web view shows only the five pages.
# Row lists keep normal row height ("Fit width") and scroll inside their card instead of squeezing labels together.
SCROLL = {"Keyword Theme Profit", "Bid Recs (Overview)", "Anomalies (Top 15)", "Bid Sim (All)", "Anomalies (All)", "AG Months"}
windows = ""
for i, (dname, _, names) in enumerate(TABS):
    m = " maximized='true'" if i == 0 else ""
    windows += (f"<window class='dashboard'{m} name={quoteattr(dname)}><viewpoints>"
                + "".join(f"<viewpoint name={quoteattr(n)}><zoom type='{'fit-width' if n in SCROLL else 'entire-view'}' /></viewpoint>"
                          for n in names)
                + f"</viewpoints><active id='-1' /><simple-id uuid='{window_id(dname)}' /></window>")
windows += "".join(f"<window class='worksheet' hidden='true' name={quoteattr(n)}><cards><edge name='left'><strip size='160'>"
                   f"<card type='pages' /><card type='filters' /><card type='marks' /></strip></edge></cards>"
                   f"<simple-id uuid='{window_id(n)}' /></window>" for n in WS)


TWB = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook source-build='2026.3.2' source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <document-format-change-manifest>
    <BasicButtonObject />
    <BasicButtonObjectTextSupport />
    <SortTagCleanup />
    <WindowsPersistSimpleIdentifiers />
  </document-format-change-manifest>
  <preferences />
  <datasources>{PARAMS_DS}{''.join(datasource_xml(k) for k in SOURCES)}
  </datasources>
  {ACTIONS_XML}
  <worksheets>{''.join(WS.values())}
  </worksheets>
  <dashboards>{DASH}
  </dashboards>
  <windows source-height='30'>{windows}
  </windows>
</workbook>
"""


def build_hyper(path, key):
    from tableauhyperapi import (HyperProcess, Telemetry, Connection, CreateMode, TableDefinition, SqlType,
                                 TableName, Inserter, NULLABLE)
    _, df = SOURCES[key]
    types = {"string": SqlType.text(), "real": SqlType.double()}
    table = TableDefinition(TableName("Extract", "Extract"),
                            [TableDefinition.Column(n, types[dt], NULLABLE) for n, dt, _, _, _ in COLS[key]])
    rows = [[None if pd.isna(v) else (float(v) if dt == "real" else str(v)) for (n, dt, _, _, _), v in zip(COLS[key], r)]
            for r in df[[c[0] for c in COLS[key]]].itertuples(index=False)]
    path.parent.mkdir(parents=True, exist_ok=True)
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hp:
        with Connection(hp.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as con:
            con.catalog.create_schema("Extract")
            con.catalog.create_table(table)
            with Inserter(con, table) as ins:
                ins.add_rows(rows)
                ins.execute()
    return len(rows)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        counts = {}
        with zipfile.ZipFile(TWBX, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("paid_search_dashboard.twb", TWB)
            for k in SOURCES:
                h = Path(tmp) / "Data" / f"{k}.hyper"
                counts[k] = build_hyper(h, k)
                z.write(h, f"Data/{k}.hyper")
    print(f"wrote {TWBX} rows: {counts}")
