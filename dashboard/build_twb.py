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
             "actual_cpa", "target_cpa", "conversions", "cost"]]
bids_top = bids.nlargest(15, "cost")

an = pd.read_csv(TD / "anomaly_flags.csv")
an = an[an["flag_type"].str.startswith("Statistical")].copy()
an["flag"] = short(an.ad_group).str.replace(" - ", " ", regex=False) + " · " + an.metric + " " + an.month.str[:3]
an["strength"] = an.robust_z.abs()
an = an[["flag", "ad_group", "month", "metric", "prev_value", "value", "pct_change", "account_median_change",
         "robust_z", "strength", "direction"]]
an_top = an.loc[an.robust_z.abs().nlargest(15).index]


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
         "pct_change": "p+0%;-0%;0%", "strength": "n0.0", "account_median_change": FMT_PCT, "robust_z": "n0.0", "month_order": "n0", "kpi_order": "n0"}

SOURCES = {
    "kpi": ("Headline KPIs", kpi),
    "month": ("By month", month),
    "theme": ("By keyword theme", theme),
    "mtd": ("By match type and device", mtd),
    "bids_top": ("Bid recommendations (top 15 by spend)", bids_top),
    "bids_all": ("Bid recommendations (all)", bids),
    "anom_top": ("Anomaly flags (15 strongest)", an_top),
    "anom_all": ("Anomaly flags (all)", an),
}
COLS = {k: cols_for(df, MONEY) for k, (_, df) in SOURCES.items()}

PALETTES = {  # source: (column, {value: colour})
    "month": ("result", {"Profit": BLUE, "Loss": RED}),
    "theme": ("result", {"Profit": BLUE, "Loss": RED}),
    "bids_top": ("action", {"Decrease bid": RED, "Increase bid": BLUE, "Hold (low data)": GREY,
                            "Hold (on target)": DARKGREY, "Cut (spend, no conversions)": "#B3260B"}),
    "anom_top": ("direction", {"worse": RED, "better": BLUE}),
}
PALETTES["bids_all"] = PALETTES["bids_top"]
PALETTES["anom_all"] = PALETTES["anom_top"]


# ------------------------------------------------------------------ xml helpers
def ds(key):
    return f"federated.ps_{key}"


def col_decl(key, name):
    n, dt, role, typ, fmt = next(c for c in COLS[key] if c[0] == name)
    f = f" default-format='{fmt}'" if fmt else ""
    cap = name.replace("_", " ").replace("roas", "ROAS").replace("cpa", "CPA").replace("ctr", "CTR").replace("cvr", "CVR")
    cap = cap[0].upper() + cap[1:]
    return f"<column caption={quoteattr(cap)} datatype='{dt}'{f} name='[{n}]' role='{role}' type='{typ}' />"


def is_dim(key, name):
    return next(c[3] for c in COLS[key] if c[0] == name) == "nominal"


def ci(key, name):
    """column-instance name: dimensions -> none:..:nk, measures -> sum:..:qk"""
    return f"[none:{name}:nk]" if is_dim(key, name) else f"[sum:{name}:qk]"


def F(key, name):
    return f"[{ds(key)}].{ci(key, name)}"


def datasource_xml(key):
    caption, _ = SOURCES[key]
    cols = "\n".join(col_decl(key, c[0]) for c in COLS[key])
    style = ""
    if key in PALETTES:
        col, mapping = PALETTES[key]
        maps = "".join(f"<map to='{c}'><bucket>&quot;{escape(v)}&quot;</bucket></map>" for v, c in mapping.items())
        style = (f"<column-instance column='[{col}]' derivation='None' name='[none:{col}:nk]' pivot='key' type='nominal' />"
                 f"<style><style-rule element='mark'><encoding attr='color' field='[none:{col}:nk]' type='palette'>"
                 f"{maps}</encoding></style-rule></style>")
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
    return (f"<layout-options><title><formatted-text><run fontcolor='{INK}' fontname='{SERIF}' fontsize='13'>{escape(title)}</run>"
            f"{sub}</formatted-text></title></layout-options>")


def worksheet(name, key, title, subtitle, mark, rows, cols, used, color=None, text=None, tooltips=(), sort_by=None,
              sort_dir="ASC", sort_field=None, labels=False, hide_axis=(), extra_style="", ramp=None, row_header=None):
    used = list(dict.fromkeys(used))
    on_shelf = {color, text}
    tooltips = [c for c in tooltips if c not in on_shelf]  # a field on two encodings invalidates the sheet
    ramp_xml = ""
    if ramp:
        ramp_xml = (f"<style-rule element='mark'><encoding attr='color' field='{F(key, color)}' type='custom-interpolated'>"
                    "<color-palette custom='true' name='' type='ordered-sequential'>"
                    + "".join(f"<color>{c}</color>" for c in ramp) + "</color-palette></encoding></style-rule>")
    deps = "\n".join([col_decl(key, c) for c in used] +
                     [f"<column-instance column='[{c}]' derivation='{'None' if is_dim(key, c) else 'Sum'}' "
                      f"name='{ci(key, c)}' pivot='key' type='{'nominal' if is_dim(key, c) else 'quantitative'}' />"
                      for c in used])
    enc = ""
    if color:
        enc += f"<color column='{F(key, color)}' />"
    if text:
        enc += f"<text column='{F(key, text)}' />"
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
      <datasources><datasource caption={quoteattr(SOURCES[key][0])} name='{ds(key)}' /></datasources>
      <datasource-dependencies datasource='{ds(key)}'>
{deps}
      </datasource-dependencies>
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
        <style><style-rule element='mark'>{lab}{"" if color else f"<format attr='mark-color' value='{INK if mark == 'Line' else BLUE}' />"}</style-rule></style>
      </pane>
    </panes>
    <rows>{rows}</rows>
    <cols>{cols}</cols>
  </table>
</worksheet>"""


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

WS["ROAS by Month"] = worksheet(
    "ROAS by Month", "month", "ROAS by month", "Revenue / cost. Break-even = 1.00; the account averaged 0.88.", "Line",
    rows=F("month", "roas"), cols=F("month", "month_label"),
    used=["month_label", "month_order", "roas"] + MONTH_TIPS, tooltips=MONTH_TIPS,
    sort_by="month_order", sort_field="month_label", labels=True, hide_axis=[("roas", "rows")])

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


def bids_ws(name, key, title, subtitle, label_px):
    return worksheet(
        name, key, title, subtitle, "Bar", rows=F(key, "ad_group_short"), cols=F(key, "bid_change"),
        used=["ad_group_short", "bid_change", "action", "multiplier", "actual_cpa", "target_cpa", "conversions", "cost"],
        color="action", tooltips=["multiplier", "actual_cpa", "target_cpa", "conversions", "cost"], sort_by="bid_change",
        sort_field="ad_group_short", labels=True, hide_axis=[("bid_change", "cols")],
        row_header=("ad_group_short", label_px))


def anom_ws(name, key, title, subtitle, label_px):
    return worksheet(
        name, key, title, subtitle, "Bar", rows=F(key, "flag"), cols=F(key, "strength"),
        used=["flag", "strength", "direction", "pct_change", "prev_value", "value", "account_median_change", "robust_z"],
        color="direction", text="pct_change",
        tooltips=["prev_value", "value", "account_median_change", "robust_z"], sort_by="strength", sort_field="flag",
        sort_dir="DESC", labels=True, hide_axis=[("strength", "cols")],
        row_header=("flag", label_px))


WS["Bid Recs (Top 15)"] = bids_ws("Bid Recs (Top 15)", "bids_top", "Next-cycle bid multipliers",
                                  "Max-CPC change, 15 highest-spend ad groups (November data).", 205)
WS["Anomalies (Top 15)"] = anom_ws("Anomalies (Top 15)", "anom_top", "Biggest anomalies",
                                   "Bar = |robust z|; label = monthly change; red = worse.", 215)
WS["Bid Recs (All)"] = bids_ws("Bid Recs (All)", "bids_all", "Next-cycle bid multipliers: all 39 ad groups",
                               "Max-CPC change. Target CPA = revenue per conversion; capped at ±20%; held under 30 conversions.", 220)
WS["Anomalies (All)"] = anom_ws("Anomalies (All)", "anom_all", "All 32 anomaly flags",
                                "Bar = |robust z| of the monthly change, net of the account's move (flag at 3). Label = raw change.", 240)

OVERVIEW = ["KPIs", "Profit by Month", "ROAS by Month", "Match Type x Device", "Keyword Theme Profit",
            "Bid Recs (Top 15)", "Anomalies (Top 15)"]
DETAIL = ["Bid Recs (All)", "Anomalies (All)"]

# ------------------------------------------------------------------ dashboards
footer = ("Data: Kaggle 'Shopping Mall Paid Search Campaign Dataset' (CC0), described by its uploader as a real, anonymized "
          "2021 Google Search campaign; monthly data, so this is a month-over-month report. Bid multipliers come from a "
          "target-CPA rule and are recommendations, not observed results. Method and code: " + REPO_URL)


def text_zone(zid, x, y, w, h, runs):
    """runs: (text, size, bold, colour[, font]); "\n" is a line break."""
    def run(txt, s, b, c, font=None):
        if txt == "\n":
            return "<run>Æ&#10;</run>"
        f = f" fontname='{font}'" if font else ""
        return (f"<run fontalignment='0' fontcolor='{c}'{f} fontsize='{s}'{' bold=' + chr(39) + 'true' + chr(39) if b else ''}>"
                f"{escape(txt)}</run>")
    body = "".join(run(*r) for r in runs)
    return f"<zone h='{h}' id='{zid}' type-v2='text' w='{w}' x='{x}' y='{y}'><formatted-text>{body}</formatted-text></zone>"


CARD_STYLE = (f"<zone-style><format attr='border-color' value='{INK}' /><format attr='border-style' value='solid' />"
              f"<format attr='border-width' value='1' /><format attr='margin' value='5' /><format attr='padding' value='8' />"
              f"<format attr='background-color' value='{CARD}' /></zone-style>")


def sheet_zone(zid, name, x, y, w, h, show_title=True):
    st = "" if show_title else " show-title='false'"
    return f"<zone h='{h}' id='{zid}' name={quoteattr(name)}{st} w='{w}' x='{x}' y='{y}'>{CARD_STYLE}</zone>"


DS_LIST = "".join(f"<datasource caption={quoteattr(c)} name='{ds(k)}' />" for k, (c, _) in SOURCES.items())


def dashboard(name, zones):
    return f"""
<dashboard name={quoteattr(name)}>
  <style><style-rule element='table'><format attr='background-color' value='{CREAM}' /></style-rule></style>
  <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />
  <datasources>{DS_LIST}</datasources>
  <zones>
    <zone h='100000' id='1' type-v2='layout-basic' w='100000' x='0' y='0'>
{zones}
    </zone>
  </zones>
</dashboard>"""


SUB = ("Anonymized US shopping-mall coupon campaign, Google Search, Jul-Nov 2021. The account lost money in 4 of 5 months: "
       "each conversion earned $5.85 but cost $6.62. Full lists on the Detail tab.")

cw, gap, x0 = 32333, 500, 750
xs = [x0, x0 + cw + gap, x0 + 2 * (cw + gap)]
overview = "\n".join([
    text_zone(2, x0, 500, 98500, 10300, [("PAID SEARCH  ·  GOOGLE ADS  ·  JUL–NOV 2021", 8, True, CORAL, MONO), ("\n", 4, False, INK),
                                        ("Paid search: what lost money, and what to bid next", 22, False, INK, SERIF),
                                        ("\n", 4, False, INK), (SUB, 9, False, MUTED)]),
    sheet_zone(3, "KPIs", x0, 10800, 98500, 10500, show_title=False),
    sheet_zone(4, "Profit by Month", xs[0], 21300, cw, 35000),
    sheet_zone(5, "ROAS by Month", xs[1], 21300, cw, 35000),
    sheet_zone(6, "Match Type x Device", xs[2], 21300, cw, 35000),
    sheet_zone(7, "Keyword Theme Profit", xs[0], 56300, cw, 38700),
    sheet_zone(8, "Bid Recs (Top 15)", xs[1], 56300, cw, 38700),
    sheet_zone(9, "Anomalies (Top 15)", xs[2], 56300, cw, 38700),
    text_zone(10, x0, 95300, 98500, 4400, [(footer, 8, False, MUTED)]),
])
detail = "\n".join([
    text_zone(2, x0, 500, 98500, 10000, [("THE FINE PRINT", 8, True, CORAL, MONO), ("\n", 4, False, INK),
                                        ("Every bid recommendation and anomaly flag", 22, False, INK, SERIF),
                                        ("\n", 4, False, INK),
                                        ("Hover any bar for the numbers behind it.", 9, False, MUTED)]),
    sheet_zone(3, "Bid Recs (All)", x0, 10600, 48900, 84400),
    sheet_zone(4, "Anomalies (All)", x0 + 48900 + 700, 10600, 48900, 84400),
    text_zone(5, x0, 95300, 98500, 4400, [(footer, 8, False, MUTED)]),
])
DASH = dashboard("Overview", overview) + dashboard("Detail", detail)
import os
PREVIEW = os.environ.get("PREVIEW_RIGHT") == "1"
if PREVIEW:  # shift the Overview left so the right-hand column is visible next to the Show Me panel
    DASH += dashboard("PreviewRight", "\n".join([sheet_zone(2, "KPIs", 0, 0, 100000, 20000),
                                                  sheet_zone(3, "Match Type x Device", 750, 19200, 32333, 36500),
                                                  sheet_zone(4, "Anomalies (Top 15)", 750, 56300, 32333, 38600)]))

windows = "".join(f"<window class='worksheet' name={quoteattr(n)}><cards><edge name='left'><strip size='160'>"
                  f"<card type='pages' /><card type='filters' /><card type='marks' /></strip></edge></cards></window>"
                  for n in WS)
# Row lists keep normal row height ("Fit width") and scroll inside their card instead of squeezing labels together.
SCROLL = {"Keyword Theme Profit", "Bid Recs (Top 15)", "Anomalies (Top 15)", "Bid Recs (All)", "Anomalies (All)"}
TABS = [("Overview", OVERVIEW, not PREVIEW), ("Detail", DETAIL, False)]
if PREVIEW:
    TABS.append(("PreviewRight", ["KPIs", "Match Type x Device", "Anomalies (Top 15)"], True))
for dname, names, active in TABS:
    m = " maximized='true'" if active else ""
    windows += (f"<window class='dashboard'{m} name='{dname}'><viewpoints>"
                + "".join(f"<viewpoint name={quoteattr(n)}><zoom type='{'fit-width' if n in SCROLL else 'entire-view'}' /></viewpoint>"
                          for n in names)
                + "</viewpoints><active id='-1' /></window>")

TWB = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook source-build='2026.3.2' source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <document-format-change-manifest>
    <SortTagCleanup />
  </document-format-change-manifest>
  <preferences />
  <datasources>{''.join(datasource_xml(k) for k in SOURCES)}
  </datasources>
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
