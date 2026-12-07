"""Generate dashboard/paid_search_dashboard.twbx (Tableau workbook + .hyper extracts) from dashboard/tableau_data/*.csv.

Run from the repo root:  .venv/bin/python dashboard/build_twb.py
Then open the .twbx in Tableau Public and use File > Save to Tableau Public.
"""
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr
import tempfile
import zipfile

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TD = ROOT / "dashboard" / "tableau_data"
TWBX = ROOT / "dashboard" / "paid_search_dashboard.twbx"
REPO_URL = "github.com/woo-elliot/paid-search-campaign-analysis"

FMT_USD = "c&quot;$&quot;#,##0"
FMT_USD2 = "c&quot;$&quot;#,##0.00"
FMT_X = "n#,##0.00"
FMT_PCT = "p0.0%"

# ------------------------------------------------------------------ data
fact = pd.read_csv(TD / "fact_adgroup_month.csv")
fact["month_label"] = fact["month_start"].str[:7] + " " + fact["month"].str[:3]  # "2021-07 Jul" sorts correctly as text
fact = fact[["ad_group", "month_label", "match_type", "device", "keyword_theme",
             "impressions", "clicks", "conversions", "cost", "revenue"]]

bids = pd.read_csv(TD / "bid_recommendations_dec.csv")
bids["overview"] = (bids["cost"].rank(method="first", ascending=False) <= 15).map({True: "Yes", False: "No"})  # top 15 by spend
bids = bids[["ad_group", "overview", "match_type", "device", "keyword_theme", "action", "multiplier",
             "actual_cpa", "target_cpa", "conversions", "cost"]]

an = pd.read_csv(TD / "anomaly_flags.csv")
an = an[an["flag_type"].str.startswith("Statistical")].copy()
an["flag"] = an["ad_group"].str.replace("Shop - ", "", regex=False) + " | " + an["metric"] + " | " + an["month"].str[:3]
an["overview"] = (an["robust_z"].abs().rank(method="first", ascending=False) <= 15).map({True: "Yes", False: "No"})
an = an[["flag", "overview", "ad_group", "month", "metric", "prev_value", "value", "pct_change", "account_median_change", "robust_z", "direction"]]

# (name, tableau datatype, role, type, format)
SOURCES = {
    "fact": dict(caption="Ad group x month", df=fact, cols=[
        ("ad_group", "string", "dimension", "nominal", None), ("month_label", "string", "dimension", "nominal", None),
        ("match_type", "string", "dimension", "nominal", None), ("device", "string", "dimension", "nominal", None),
        ("keyword_theme", "string", "dimension", "nominal", None),
        ("impressions", "real", "measure", "quantitative", "n#,##0"), ("clicks", "real", "measure", "quantitative", "n#,##0"),
        ("conversions", "real", "measure", "quantitative", "n#,##0"), ("cost", "real", "measure", "quantitative", FMT_USD),
        ("revenue", "real", "measure", "quantitative", FMT_USD)]),
    "bids": dict(caption="Bid recommendations", df=bids, cols=[
        ("ad_group", "string", "dimension", "nominal", None), ("overview", "string", "dimension", "nominal", None),
        ("match_type", "string", "dimension", "nominal", None),
        ("device", "string", "dimension", "nominal", None), ("keyword_theme", "string", "dimension", "nominal", None),
        ("action", "string", "dimension", "nominal", None), ("multiplier", "real", "measure", "quantitative", "n0.000"),
        ("actual_cpa", "real", "measure", "quantitative", FMT_USD2), ("target_cpa", "real", "measure", "quantitative", FMT_USD2),
        ("conversions", "real", "measure", "quantitative", "n#,##0"), ("cost", "real", "measure", "quantitative", FMT_USD)]),
    "anom": dict(caption="Anomaly flags", df=an, cols=[
        ("flag", "string", "dimension", "nominal", None), ("overview", "string", "dimension", "nominal", None), ("ad_group", "string", "dimension", "nominal", None),
        ("month", "string", "dimension", "nominal", None), ("metric", "string", "dimension", "nominal", None),
        ("prev_value", "real", "measure", "quantitative", "n#,##0.00"), ("value", "real", "measure", "quantitative", "n#,##0.00"),
        ("pct_change", "real", "measure", "quantitative", FMT_PCT),
        ("account_median_change", "real", "measure", "quantitative", FMT_PCT),
        ("robust_z", "real", "measure", "quantitative", "n0.0"), ("direction", "string", "dimension", "nominal", None)]),
}
CALCS = {  # source: {name: (caption, formula, datatype, role, type, format)}
    "fact": {
        "Calculation_ROAS": ("ROAS", "SUM([revenue]) / SUM([cost])", "real", "measure", "quantitative", FMT_X),
        "Calculation_Profit": ("Profit", "SUM([revenue]) - SUM([cost])", "real", "measure", "quantitative", FMT_USD),
        "Calculation_CPA": ("CPA", "SUM([cost]) / SUM([conversions])", "real", "measure", "quantitative", FMT_USD2),
        "Calculation_CPC": ("CPC", "SUM([cost]) / SUM([clicks])", "real", "measure", "quantitative", FMT_USD2),
        "Calculation_CTR": ("CTR", "SUM([clicks]) / SUM([impressions])", "real", "measure", "quantitative", FMT_PCT),
        "Calculation_CVR": ("CVR", "SUM([conversions]) / SUM([clicks])", "real", "measure", "quantitative", FMT_PCT),
        "Calculation_BECPA": ("Break-even CPA", "SUM([revenue]) / SUM([conversions])", "real", "measure", "quantitative", FMT_USD2),
        "Calculation_Sign": ("Profit or loss", 'IF SUM([revenue]) - SUM([cost]) >= 0 THEN "Profit" ELSE "Loss" END',
                             "string", "measure", "nominal", None),
    },
    "bids": {}, "anom": {},
}


def ds_name(key):
    return f"federated.paidsearch_{key}"


def D(key):
    return f"[{ds_name(key)}]"


def col_decl(name, dt, role, typ, fmt=None, caption=None, formula=None):
    a = f"caption={quoteattr(caption)} " if caption else ""
    f = f" default-format='{fmt}'" if fmt else ""
    if formula:
        return (f"<column {a}datatype='{dt}'{f} name='[{name}]' role='{role}' type='{typ}'>"
                f"<calculation class='tableau' formula={quoteattr(formula)} /></column>")
    return f"<column {a}datatype='{dt}'{f} name='[{name}]' role='{role}' type='{typ}' />"


def palette(field, mapping):
    maps = "".join(f"<map to='{c}'><bucket>&quot;{escape(k)}&quot;</bucket></map>" for k, c in mapping.items())
    return f"<encoding attr='color' field='{field}' type='palette'>{maps}</encoding>"


PAL = {
    "fact": [("[usr:Calculation_Sign:nk]", {"Profit": "#257de0", "Loss": "#ec4647"})],
    "bids": [("[none:action:nk]", {"Decrease bid": "#ec4647", "Increase bid": "#257de0", "Hold (low data)": "#a6a6a6",
                                   "Hold (on target)": "#7a7a7a", "Cut (spend, no conversions)": "#8b1e1e"})],
    "anom": [("[none:direction:nk]", {"worse": "#ec4647", "better": "#257de0"})],
}


def datasource_xml(key):
    s = SOURCES[key]
    cols = "\n".join(col_decl(n, dt, r, t, f) for n, dt, r, t, f in s["cols"])
    calcs = "\n".join(col_decl(k, v[2], v[3], v[4], v[5], v[0], v[1]) for k, v in CALCS[key].items())
    pals = "".join(palette(f, m) for f, m in PAL[key])
    return f"""
<datasource caption={quoteattr(s['caption'])} inline='true' name='{ds_name(key)}' version='18.1'>
  <connection class='federated'>
    <named-connections>
      <named-connection caption='{key}' name='hyper.paidsearch_{key}'>
        <connection authentication='auth-none' author-locale='en_US' class='hyper' dbname='Data/{key}.hyper' default-settings='yes' port='' sslmode='' username='tableau_internal_user' />
      </named-connection>
    </named-connections>
    <relation connection='hyper.paidsearch_{key}' name='Extract' table='[Extract].[Extract]' type='table' />
  </connection>
  <aliases enabled='yes' />
{cols}
{calcs}
  <style><style-rule element='mark'>{pals}</style-rule></style>
</datasource>"""


def deps(key, instances):
    """instances: list of (column, derivation) -> declares the column (or calc) and its instance."""
    out, seen = [], set()
    for col, deriv in instances:
        if col in seen:
            continue
        seen.add(col)
        if col in CALCS[key]:
            v = CALCS[key][col]
            out.append(col_decl(col, v[2], v[3], v[4], v[5], v[0], v[1]))
        else:
            n, dt, r, t, f = next(c for c in SOURCES[key]["cols"] if c[0] == col)
            out.append(col_decl(n, dt, r, t, f))
    for col, deriv in instances:
        out.append(f"<column-instance column='[{col}]' derivation='{deriv}' name='{inst(key, col, deriv)}' pivot='key' "
                   f"type='{inst_type(key, col, deriv)}' />")
    return f"<datasource-dependencies datasource='{ds_name(key)}'>\n" + "\n".join(dict.fromkeys(out)) + "\n</datasource-dependencies>"


def inst_type(key, col, deriv):
    if col in CALCS[key]:
        return CALCS[key][col][4]
    return "quantitative" if deriv == "Sum" else "nominal"


def inst(key, col, deriv):
    if deriv == "User":
        code = "qk" if CALCS[key][col][4] == "quantitative" else "nk"
        return f"[usr:{col}:{code}]"
    if deriv == "Sum":
        return f"[sum:{col}:qk]"
    return f"[none:{col}:nk]"


def F(key, col, deriv):
    return f"{D(key)}.{inst(key, col, deriv)}"


def member_filter(key, col, member):
    field = inst(key, col, "None")
    return (f"<filter class='categorical' column='{D(key)}.{field}'>"
            f"<groupfilter function='member' level='{field}' member='&quot;{escape(member)}&quot;' "
            f"user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate' /></filter>")


def worksheet(name, title, key, instances, mark, encodings, rows, cols, sort="", label=False, filters="", slices=""):
    lab = ("<style><style-rule element='mark'><format attr='mark-labels-show' value='true' />"
           "<format attr='mark-labels-cull' value='true' /></style-rule></style>") if label else ""
    return f"""
<worksheet name={quoteattr(name)}>
  <layout-options><title><formatted-text><run fontsize='11' bold='true'>{escape(title)}</run></formatted-text></title></layout-options>
  <table>
    <view>
      <datasources><datasource caption={quoteattr(SOURCES[key]['caption'])} name='{ds_name(key)}' /></datasources>
      {deps(key, instances)}
      {filters}
      {sort}
      {slices}
      <aggregation value='true' />
    </view>
    <style />
    <panes>
      <pane selection-relaxation-option='selection-relaxation-allow'>
        <view><breakdown value='auto' /></view>
        <mark class='{mark}' />
        <encodings>{encodings}</encodings>
        {lab}
      </pane>
    </panes>
    <rows>{rows}</rows>
    <cols>{cols}</cols>
  </table>
</worksheet>"""


def tips(key, cols):
    return "".join(f"<tooltip column='{F(key, c, d)}' />" for c, d in cols)


FACT_TIPS = [("Calculation_ROAS", "User"), ("Calculation_CPA", "User"), ("Calculation_BECPA", "User"),
             ("Calculation_CTR", "User"), ("Calculation_CPC", "User"), ("Calculation_CVR", "User"),
             ("cost", "Sum"), ("revenue", "Sum"), ("conversions", "Sum")]

# 1. Profit by month
ws1 = worksheet(
    "Profit by Month", "Profit (revenue - cost) by month", "fact",
    [("month_label", "None"), ("Calculation_Profit", "User"), ("Calculation_Sign", "User")] + FACT_TIPS,
    "Bar", f"<color column='{F('fact', 'Calculation_Sign', 'User')}' />" + tips("fact", FACT_TIPS),
    F("fact", "Calculation_Profit", "User"), F("fact", "month_label", "None"), label=True)

# 2. ROAS by month
ws2 = worksheet(
    "ROAS by Month", "ROAS (revenue / cost) by month - break-even is 1.00", "fact",
    [("month_label", "None"), ("Calculation_ROAS", "User")] + FACT_TIPS,
    "Line", tips("fact", FACT_TIPS),
    F("fact", "Calculation_ROAS", "User"), F("fact", "month_label", "None"), label=True)

# 3. Match type x device heat table
ws3 = worksheet(
    "Match Type x Device", "ROAS by match type and device", "fact",
    [("match_type", "None"), ("device", "None"), ("Calculation_ROAS", "User")] + FACT_TIPS,
    "Square",
    f"<color column='{F('fact', 'Calculation_ROAS', 'User')}' /><text column='{F('fact', 'Calculation_ROAS', 'User')}' />"
    + tips("fact", FACT_TIPS),
    F("fact", "match_type", "None"), F("fact", "device", "None"))

# 4. Keyword theme profit
ws4 = worksheet(
    "Keyword Theme Profit", "Profit by keyword theme, Jul-Nov 2021", "fact",
    [("keyword_theme", "None"), ("Calculation_Profit", "User"), ("Calculation_Sign", "User")] + FACT_TIPS,
    "Bar", f"<color column='{F('fact', 'Calculation_Sign', 'User')}' />" + tips("fact", FACT_TIPS),
    F("fact", "keyword_theme", "None"), F("fact", "Calculation_Profit", "User"),
    sort=f"<computed-sort column='{F('fact', 'keyword_theme', 'None')}' direction='ASC' using='{F('fact', 'Calculation_Profit', 'User')}' />",
    label=True)

# 5. Bid recommendations (overview: top 15 by spend; detail: all 39)
BID_TIPS = [("action", "None"), ("actual_cpa", "Sum"), ("target_cpa", "Sum"), ("conversions", "Sum"), ("cost", "Sum")]


def bid_sheet(name, title, top_only):
    inst_ = [("ad_group", "None"), ("multiplier", "Sum")] + BID_TIPS + ([("overview", "None")] if top_only else [])
    return worksheet(
        name, title, "bids", inst_,
        "Bar", f"<color column='{F('bids', 'action', 'None')}' />" + tips("bids", BID_TIPS),
        F("bids", "ad_group", "None"), F("bids", "multiplier", "Sum"),
        sort=f"<computed-sort column='{F('bids', 'ad_group', 'None')}' direction='ASC' using='{F('bids', 'multiplier', 'Sum')}' />",
        label=True,
        filters=member_filter("bids", "overview", "Yes") if top_only else "",
        slices=f"<slices><column>{F('bids', 'overview', 'None')}</column></slices>" if top_only else "")


ws5 = bid_sheet("Bid Recs (Top 15)", "Next-cycle bid multiplier, 15 highest-spend ad groups (1.0 = no change)", True)
ws5b = bid_sheet("Bid Recs (All)", "Next-cycle bid multiplier, all 39 ad groups (from November data; 1.0 = no change)", False)

# 6. Anomaly flags (overview: 15 strongest; detail: all 32)
AN_TIPS = [("prev_value", "Sum"), ("value", "Sum"), ("pct_change", "Sum"), ("account_median_change", "Sum"), ("direction", "None")]


def anom_sheet(name, title, top_only):
    inst_ = [("flag", "None"), ("robust_z", "Sum")] + AN_TIPS + ([("overview", "None")] if top_only else [])
    return worksheet(
        name, title, "anom", inst_,
        "Bar", f"<color column='{F('anom', 'direction', 'None')}' />" + tips("anom", AN_TIPS),
        F("anom", "flag", "None"), F("anom", "robust_z", "Sum"),
        sort=f"<computed-sort column='{F('anom', 'flag', 'None')}' direction='DESC' using='{F('anom', 'robust_z', 'Sum')}' />",
        label=True,
        filters=member_filter("anom", "overview", "Yes") if top_only else "",
        slices=f"<slices><column>{F('anom', 'overview', 'None')}</column></slices>" if top_only else "")


ws6 = anom_sheet("Anomalies (Top 15)", "15 strongest anomaly flags (robust z of MoM change vs account)", True)
ws6b = anom_sheet("Anomalies (All)", "All 32 anomaly flags: month-over-month change vs account (robust z, |z| >= 3)", False)

OVERVIEW = ["Profit by Month", "ROAS by Month", "Match Type x Device", "Keyword Theme Profit", "Bid Recs (Top 15)", "Anomalies (Top 15)"]
DETAIL = ["Bid Recs (All)", "Anomalies (All)"]
SHEETS = OVERVIEW + DETAIL
W, H = 1366, 768  # Tableau "Generic Desktop" preset: fits a 1080p monitor's browser window without scrolling

# ------------------------------------------------------------------ dashboard
t = fact[["impressions", "clicks", "conversions", "cost", "revenue"]].sum()
kpi = (f"Spend ${t.cost:,.0f}   |   Revenue ${t.revenue:,.0f}   |   ROAS {t.revenue / t.cost:.2f}   |   "
       f"Profit -${(t.cost - t.revenue):,.0f}   |   Conversions {t.conversions:,.0f}   |   CPA ${t.cost / t.conversions:.2f} "
       f"(break-even ${t.revenue / t.conversions:.2f})")
takeaways = ("Takeaways: the account ran below break-even in 4 of 5 months. Phrase on mobile (ROAS 0.72) and 'Sale' keywords "
             "(ROAS 0.40) are the biggest leaks. The target-CPA rule recommends lowering bids on 26 of 39 ad groups.")
footer = ("Data: Kaggle 'Shopping Mall Paid Search Campaign Dataset' (CC0), described by its uploader as a real, anonymized 2021 "
          "Google Search campaign. Monthly data (Jul-Nov 2021), so this is a month-over-month report. ROAS = revenue / cost. "
          "Bid multipliers come from a target-CPA rule (target CPA = revenue per conversion / target ROAS 1.0, capped at +/-20%) "
          f"applied to November. Projected impacts are simulations, not observed results. Code and method: {REPO_URL}")


def text_zone(zid, x, y, w, h, text, size, bold=False, color="#191919"):
    b = " bold='true'" if bold else ""
    return (f"<zone h='{h}' id='{zid}' type-v2='text' w='{w}' x='{x}' y='{y}'><formatted-text>"
            f"<run fontalignment='0' fontcolor='{color}' fontsize='{size}'{b}>{escape(text)}</run></formatted-text></zone>")


DS_LIST = "".join(f"<datasource caption={quoteattr(SOURCES[k]['caption'])} name='{ds_name(k)}' />" for k in SOURCES)


def dashboard(name, zones):
    return f"""
<dashboard name={quoteattr(name)}>
  <style />
  <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />
  <datasources>{DS_LIST}</datasources>
  <zones>
    <zone h='100000' id='1' type-v2='layout-basic' w='100000' x='0' y='0'>
{zones}
    </zone>
  </zones>
</dashboard>"""


def sheet_zone(zid, name, x, y, w, h):
    return f"<zone h='{h}' id='{zid}' name={quoteattr(name)} w='{w}' x='{x}' y='{y}' />"


# Overview: header (0-11.5%), two rows of three charts, footer (95-100%)
cw, gap, x0 = 32000, 1000, 1000
xs = [x0, x0 + cw + gap, x0 + 2 * (cw + gap)]
overview_zones = "\n".join([
    text_zone(2, 1000, 500, 98000, 4200, "Paid Search Performance and Bid Recommendations: Jul-Nov 2021", 16, True),
    text_zone(3, 1000, 4700, 98000, 3300, kpi, 11, True, "#1f3a5f"),
    text_zone(4, 1000, 8000, 98000, 3500, takeaways + "  Full lists on the Detail tab.", 9, False, "#444444"),
    sheet_zone(5, "Profit by Month", xs[0], 12000, cw, 34000),
    sheet_zone(6, "ROAS by Month", xs[1], 12000, cw, 34000),
    sheet_zone(7, "Match Type x Device", xs[2], 12000, cw, 34000),
    sheet_zone(8, "Keyword Theme Profit", xs[0], 47000, cw, 47500),
    sheet_zone(9, "Bid Recs (Top 15)", xs[1], 47000, cw, 47500),
    sheet_zone(10, "Anomalies (Top 15)", xs[2], 47000, cw, 47500),
    text_zone(11, 1000, 95000, 98000, 5000, footer, 7, False, "#666666"),
])
detail_zones = "\n".join([
    text_zone(2, 1000, 500, 98000, 4500, "Detail: all bid recommendations and anomaly flags", 16, True),
    sheet_zone(3, "Bid Recs (All)", 1000, 5500, 48500, 89000),
    sheet_zone(4, "Anomalies (All)", 50500, 5500, 48500, 89000),
    text_zone(5, 1000, 95000, 98000, 5000, footer, 7, False, "#666666"),
])
dash = dashboard("Overview", overview_zones) + dashboard("Detail", detail_zones)

windows = "".join(f"<window class='worksheet' name={quoteattr(n)}><cards><edge name='left'><strip size='160'>"
                  f"<card type='pages' /><card type='filters' /><card type='marks' /></strip></edge></cards></window>"
                  for n in SHEETS)
for dname, names, active in [("Overview", OVERVIEW, True), ("Detail", DETAIL, False)]:
    windows += (f"<window class='dashboard' {'maximized=' + chr(39) + 'true' + chr(39) + ' ' if active else ''}name='{dname}'><viewpoints>"
                + "".join(f"<viewpoint name={quoteattr(n)}><zoom type='entire-view' /></viewpoint>" for n in names)
                + "</viewpoints><active id='-1' /></window>")

twb = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook source-build='2026.3.2' source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <document-format-change-manifest>
    <SortTagCleanup />
  </document-format-change-manifest>
  <preferences />
  <datasources>{''.join(datasource_xml(k) for k in SOURCES)}
  </datasources>
  <worksheets>{ws1}{ws2}{ws3}{ws4}{ws5}{ws5b}{ws6}{ws6b}
  </worksheets>
  <dashboards>{dash}
  </dashboards>
  <windows source-height='30'>{windows}
  </windows>
</workbook>
"""


def build_hyper(path, key):
    from tableauhyperapi import (HyperProcess, Telemetry, Connection, CreateMode, TableDefinition, SqlType,
                                 TableName, Inserter, NULLABLE)
    s = SOURCES[key]
    types = {"string": SqlType.text(), "real": SqlType.double()}
    table = TableDefinition(TableName("Extract", "Extract"),
                            [TableDefinition.Column(n, types[dt], NULLABLE) for n, dt, _, _, _ in s["cols"]])
    rows = []
    for r in s["df"][[c[0] for c in s["cols"]]].itertuples(index=False):
        rows.append([None if pd.isna(v) else (float(v) if dt == "real" else str(v))
                     for (n, dt, _, _, _), v in zip(s["cols"], r)])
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
            z.writestr("paid_search_dashboard.twb", twb)
            for k in SOURCES:
                h = Path(tmp) / "Data" / f"{k}.hyper"
                counts[k] = build_hyper(h, k)
                z.write(h, f"Data/{k}.hyper")
    print(f"wrote {TWBX} rows: {counts}")
