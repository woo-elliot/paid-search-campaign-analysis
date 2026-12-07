"""Build excel/paid_search_bid_model.xlsx: KPI summary (SUMIFS over the data) + target-CPA bid model with live formulas.

Every number in the model sheets is an Excel formula over the Data sheet and the Inputs sheet, so a user can change the
target ROAS, cap, minimum conversions or elasticity and see the recommendations and projections recalculate.
"""
from pathlib import Path
import sys

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.table import Table, TableStyleInfo

sys.path.insert(0, str(Path(__file__).parent))
from prepare import load_clean, MONTHS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "excel" / "paid_search_bid_model.xlsx"

HDR = PatternFill("solid", fgColor="1F3A5F"); HFONT = Font(bold=True, color="FFFFFF")
INPUT = PatternFill("solid", fgColor="FFF2CC"); TOTAL = PatternFill("solid", fgColor="E7EEF7")
BOLD = Font(bold=True); NOTE = Font(italic=True, color="666666"); TITLE = Font(bold=True, size=14)
thin = Side(style="thin", color="BBBBBB"); BOX = Border(top=thin, bottom=thin, left=thin, right=thin)
FMT = {"int": "#,##0", "usd": "$#,##0", "usd2": "$#,##0.00", "pct": "0.0%", "x": "0.00", "mult": "0.000"}


def header(ws, row, labels, widths=None):
    for j, lab in enumerate(labels, 1):
        c = ws.cell(row=row, column=j, value=lab)
        c.fill, c.font = HDR, HFONT
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[row].height = 32
    if widths:
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w


def main():
    df, _ = load_clean()
    df = df.sort_values(["month_num", "ad_group"]).reset_index(drop=True)
    wb = Workbook()

    # ---------------- About ----------------
    ws = wb.active; ws.title = "About"
    lines = [
        ("Paid search bid model: target-CPA rule", TITLE),
        ("", None),
        ("Data: 'Shopping Mall Paid Search Campaign Dataset', Kaggle (marceaxl82), CC0. Described by the uploader as a real,", None),
        ("anonymized 2021 Google search campaign (Jul-Nov) for a US shopping mall promoting coupon/promo codes. 40 ad groups x month.", None),
        ("", None),
        ("Sheets", BOLD),
        ("  Inputs       - yellow cells are the levers: target ROAS, max bid change, min conversions, click elasticity.", None),
        ("  KPI_Summary  - CTR / CPC / CVR / CPA / ROAS by match type, device, keyword theme and month (SUMIFS over Data).", None),
        ("  Bid_Model    - next-cycle bid multiplier per ad group from the latest month (November 2021), with projected impact.", None),
        ("  Data         - the cleaned ad group x month data (raw counts only; all ratios are formulas).", None),
        ("", None),
        ("Rule", BOLD),
        ("  target CPA = value per conversion / target ROAS   (value = revenue / conversions; account value if < min conversions)", None),
        ("  multiplier = target CPA / actual CPA, capped at 1 +/- max change; hold at 1.0 if conversions < min;", None),
        ("               cut by max change if zero conversions and spend > 2 x target CPA.", None),
        ("", None),
        ("IMPORTANT: projected columns are a SIMULATION, not observed results.", Font(bold=True, color="C00000")),
        ("  Projection assumes clicks scale with multiplier ^ elasticity, CPC scales 1:1 with the bid, and CVR and value per", None),
        ("  conversion stay constant. The click elasticity could not be estimated from this data (see the notebook, section 7),", None),
        ("  so it is an input: 0.5 by default, test 0.25-1.0.", None),
        ("  The notebook backtest also shows this rule did NOT beat a uniform bid cut of the same spend at monthly cadence:", None),
        ("  most of the gain comes from bidding the account down toward break-even, not from ad-group targeting.", None),
        ("", None),
        ("Caveats: data is monthly (not weekly); November is Black Friday/Cyber Monday-inflated; current bids are not in the", None),
        ("data, so recommendations are multipliers on whatever the current max CPC is.", None),
    ]
    for i, (t, f) in enumerate(lines, 1):
        c = ws.cell(row=i, column=1, value=t)
        if f: c.font = f
    ws.column_dimensions["A"].width = 130

    # ---------------- Inputs ----------------
    wi = wb.create_sheet("Inputs")
    wi["A1"] = "Inputs (edit the yellow cells)"; wi["A1"].font = TITLE
    inputs = [
        ("TargetROAS", "Target ROAS (revenue / cost). 1.0 = break-even on revenue", 1.0, FMT["x"]),
        ("MaxChange", "Max bid change per cycle (+/-)", 0.20, "0%"),
        ("MinConv", "Min conversions to act on an ad group's own CPA", 30, FMT["int"]),
        ("Elasticity", "Assumed click elasticity to bid (ASSUMPTION; not estimable from data)", 0.5, FMT["x"]),
        ("AllowIncrease", "Allow bid increases? (1 = yes, 0 = cut-only)", 1, "0"),
    ]
    for i, (name, label, val, fmt) in enumerate(inputs, 3):
        wi.cell(row=i, column=1, value=label)
        c = wi.cell(row=i, column=2, value=val); c.fill, c.number_format, c.border = INPUT, fmt, BOX
        wb.defined_names[name] = DefinedName(name, attr_text=f"Inputs!$B${i}")
    wi.column_dimensions["A"].width = 70; wi.column_dimensions["B"].width = 12
    wi["A10"] = "Named ranges: TargetROAS, MaxChange, MinConv, Elasticity, AllowIncrease"; wi["A10"].font = NOTE

    # ---------------- Data ----------------
    wd = wb.create_sheet("Data")
    dcols = ["ad_group", "month", "month_num", "match_type", "device", "keyword_theme",
             "impressions", "clicks", "conversions", "cost", "revenue", "sale_amount"]
    header(wd, 1, dcols, [44, 11, 9, 17, 9, 24, 12, 10, 11, 10, 10, 12])
    for r_i, r in enumerate(df[dcols].itertuples(index=False), 2):
        for c_i, v in enumerate(r, 1):
            wd.cell(row=r_i, column=c_i, value=str(v) if c_i == 2 else (v.item() if hasattr(v, "item") else v))
    n = len(df) + 1
    tab = Table(displayName="AdData", ref=f"A1:L{n}")
    tab.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
    wd.add_table(tab); wd.freeze_panes = "A2"
    rng = {c: f"Data!${get_column_letter(i)}$2:${get_column_letter(i)}${n}" for i, c in enumerate(dcols, 1)}

    # ---------------- KPI_Summary ----------------
    wk = wb.create_sheet("KPI_Summary")
    wk["A1"] = "KPI summary, Jul-Nov 2021 (all values are SUMIFS formulas over Data)"; wk["A1"].font = TITLE
    kcols = ["Segment", "Impressions", "Clicks", "Conversions", "Cost", "Revenue", "CTR", "CPC", "CVR", "CPA", "ROAS", "Profit", "Break-even CPA"]
    row = 3

    def block(title, field, values):
        nonlocal row
        wk.cell(row=row, column=1, value=title).font = BOLD; row += 1
        header(wk, row, kcols); row += 1
        first = row
        for v in values:
            wk.cell(row=row, column=1, value=v)
            for j, metric in enumerate(["impressions", "clicks", "conversions", "cost", "revenue"], 2):
                wk.cell(row=row, column=j, value=f'=SUMIFS({rng[metric]},{rng[field]},$A{row})')
            _ratios(wk, row)
            row += 1
        wk.cell(row=row, column=1, value="Total").font = BOLD
        for j in range(2, 7):
            L = get_column_letter(j)
            wk.cell(row=row, column=j, value=f"=SUM({L}{first}:{L}{row - 1})")
        _ratios(wk, row)
        for j in range(1, 14): wk.cell(row=row, column=j).fill = TOTAL
        row += 2

    def _ratios(w, r):
        w.cell(row=r, column=7, value=f"=IFERROR(C{r}/B{r},\"\")")
        w.cell(row=r, column=8, value=f"=IFERROR(E{r}/C{r},\"\")")
        w.cell(row=r, column=9, value=f"=IFERROR(D{r}/C{r},\"\")")
        w.cell(row=r, column=10, value=f"=IFERROR(E{r}/D{r},\"\")")
        w.cell(row=r, column=11, value=f"=IFERROR(F{r}/E{r},\"\")")
        w.cell(row=r, column=12, value=f"=F{r}-E{r}")
        w.cell(row=r, column=13, value=f"=IFERROR(F{r}/D{r},\"\")")
        for j, f in zip(range(2, 14), ["int", "int", "int", "usd", "usd", "pct", "usd2", "pct", "usd2", "x", "usd", "usd2"]):
            w.cell(row=r, column=j).number_format = FMT[f]

    block("By match type", "match_type", ["Exact (1:1 SKAG)", "Exact (themed)", "Phrase"])
    block("By device", "device", ["Desktop", "Mobile"])
    block("By keyword theme", "keyword_theme", sorted(df.keyword_theme.unique()))
    block("By month", "month", MONTHS)
    for j, w in enumerate([28, 12, 11, 12, 11, 11, 8, 8, 8, 9, 8, 11, 11], 1):
        wk.column_dimensions[get_column_letter(j)].width = w
    wk.conditional_formatting.add(f"K4:K{row}", CellIsRule(operator="lessThan", formula=["1"], font=Font(color="C00000")))
    wk.conditional_formatting.add(f"L4:L{row}", CellIsRule(operator="lessThan", formula=["0"], font=Font(color="C00000")))

    # ---------------- Bid_Model ----------------
    wm = wb.create_sheet("Bid_Model")
    wm["A1"] = "Next-cycle bid recommendations from November 2021 (latest month)"; wm["A1"].font = TITLE
    wm["A2"] = "Columns P-W are a SIMULATION under the Inputs assumptions, not observed results."; wm["A2"].font = Font(italic=True, color="C00000")
    cols = ["Ad group", "Match type", "Device", "Keyword theme", "Clicks", "Conversions", "Cost", "Revenue",
            "CPC", "CVR", "CPA", "Value / conv", "Target CPA", "Raw multiplier", "Recommended multiplier",
            "Action", "Proj. clicks", "Proj. cost", "Proj. conversions", "Proj. revenue", "Proj. profit",
            "Actual profit", "Profit change", "Proj. ROAS"]
    # Shift: header at row 4, data from row 5
    H = 4
    header(wm, H, cols, [44, 16, 9, 22, 10, 11, 10, 10, 8, 8, 8, 10, 10, 11, 13, 26, 11, 11, 12, 12, 11, 11, 11, 10])
    nov = df[df.month_num == 11].sort_values("cost", ascending=False)
    first = H + 1; last = H + len(nov)
    tot = last + 1
    for i, ag in enumerate(nov.itertuples(), first):
        r = i
        wm.cell(row=r, column=1, value=ag.ad_group)
        wm.cell(row=r, column=2, value=ag.match_type); wm.cell(row=r, column=3, value=ag.device); wm.cell(row=r, column=4, value=ag.keyword_theme)
        crit = f'{rng["ad_group"]},$A{r},{rng["month"]},"November"'
        for j, metric in zip(range(5, 9), ["clicks", "conversions", "cost", "revenue"]):
            wm.cell(row=r, column=j, value=f"=SUMIFS({rng[metric]},{crit})")
        wm.cell(row=r, column=9, value=f'=IFERROR(G{r}/E{r},"")')
        wm.cell(row=r, column=10, value=f'=IFERROR(F{r}/E{r},"")')
        wm.cell(row=r, column=11, value=f'=IF(F{r}>0,G{r}/F{r},"")')
        # value per conv: own if enough conversions, else account (totals row)
        wm.cell(row=r, column=12, value=f"=IF(F{r}>=MinConv,H{r}/F{r},$H${tot}/$F${tot})")
        wm.cell(row=r, column=13, value=f"=L{r}/TargetROAS")
        wm.cell(row=r, column=14, value=f'=IF(F{r}>0,M{r}/K{r},"")')
        wm.cell(row=r, column=15, value=(
            f"=IF(AND(F{r}=0,G{r}>2*M{r}),1-MaxChange,"
            f"IF(F{r}<MinConv,1,"
            f"MIN(IF(AllowIncrease=1,1+MaxChange,1),MAX(1-MaxChange,N{r}))))"))
        wm.cell(row=r, column=16, value=(
            f'=IF(AND(F{r}=0,G{r}>2*M{r}),"Cut (spend, no conversions)",'
            f'IF(F{r}<MinConv,"Hold (low data)",'
            f'IF(O{r}<0.995,"Decrease bid",IF(O{r}>1.005,"Increase bid","Hold (on target)"))))'))
        wm.cell(row=r, column=17, value=f"=E{r}*O{r}^Elasticity")
        wm.cell(row=r, column=18, value=f"=IFERROR(Q{r}*I{r}*O{r},0)")
        wm.cell(row=r, column=19, value=f"=IFERROR(Q{r}*J{r},0)")
        wm.cell(row=r, column=20, value=f"=IFERROR(S{r}*H{r}/F{r},0)")
        wm.cell(row=r, column=21, value=f"=T{r}-R{r}")
        wm.cell(row=r, column=22, value=f"=H{r}-G{r}")
        wm.cell(row=r, column=23, value=f"=U{r}-V{r}")
        wm.cell(row=r, column=24, value=f'=IFERROR(T{r}/R{r},"")')
    wm.cell(row=tot, column=1, value="Total / account").font = BOLD
    for j in [5, 6, 7, 8, 17, 18, 19, 20, 21, 22, 23]:
        L = get_column_letter(j)
        wm.cell(row=tot, column=j, value=f"=SUM({L}{first}:{L}{last})")
    wm.cell(row=tot, column=9, value=f"=G{tot}/E{tot}"); wm.cell(row=tot, column=10, value=f"=F{tot}/E{tot}")
    wm.cell(row=tot, column=11, value=f"=G{tot}/F{tot}"); wm.cell(row=tot, column=12, value=f"=H{tot}/F{tot}")
    wm.cell(row=tot, column=24, value=f"=T{tot}/R{tot}")
    for j in range(1, 25): wm.cell(row=tot, column=j).fill = TOTAL
    fmts = [None, None, None, None, "int", "int", "usd", "usd", "usd2", "pct", "usd2", "usd2", "usd2", "mult", "mult",
            None, "int", "usd", "int", "usd", "usd", "usd", "usd", "x"]
    for r in range(first, tot + 1):
        for j, f in enumerate(fmts, 1):
            if f: wm.cell(row=r, column=j).number_format = FMT[f]
        wm.cell(row=r, column=15).font = BOLD
    wm.conditional_formatting.add(f"O{first}:O{last}", CellIsRule(operator="lessThan", formula=["0.995"], fill=PatternFill("solid", fgColor="F8D7DA")))
    wm.conditional_formatting.add(f"O{first}:O{last}", CellIsRule(operator="greaterThan", formula=["1.005"], fill=PatternFill("solid", fgColor="D4EDDA")))
    wm.freeze_panes = wm.cell(row=first, column=2)

    # Summary block to the right of nothing: put under the table
    s = tot + 2
    wm.cell(row=s, column=1, value="Summary (simulated)").font = BOLD
    summ = [
        ("Actual November cost", f"=G{tot}", "usd"), ("Projected cost", f"=R{tot}", "usd"),
        ("Actual November ROAS", f"=H{tot}/G{tot}", "x"), ("Projected ROAS", f"=X{tot}", "x"),
        ("Profit change vs actual", f"=W{tot}", "usd"), ("Conversion change vs actual", f"=S{tot}/F{tot}-1", "pct"),
        ("Ad groups: decrease", f'=COUNTIF(P{first}:P{last},"Decrease bid")', "int"),
        ("Ad groups: increase", f'=COUNTIF(P{first}:P{last},"Increase bid")', "int"),
        ("Ad groups: hold", f'=COUNTIF(P{first}:P{last},"Hold*")', "int"),
        ("Ad groups: cut (no conversions)", f'=COUNTIF(P{first}:P{last},"Cut*")', "int"),
    ]
    for i, (lab, f, fmt) in enumerate(summ, s + 1):
        wm.cell(row=i, column=1, value=lab); c = wm.cell(row=i, column=2, value=f); c.number_format = FMT[fmt]
    wm.cell(row=s + len(summ) + 2, column=1,
            value="Reading the projection: it re-costs November as if bids had been multiplied. It is a what-if on November's traffic, "
                  "not a December forecast. November is Black Friday/Cyber Monday-inflated.").font = NOTE

    wb.move_sheet("Bid_Model", offset=-2)
    OUT.parent.mkdir(exist_ok=True)
    wb.save(OUT)
    print("wrote", OUT, "| bid model rows", first, "-", last, "| totals row", tot)


if __name__ == "__main__":
    main()
