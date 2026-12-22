# Tableau Public dashboard: build guide

**Shortcut:** `dashboard/paid_search_dashboard.twbx` is a generated packaged workbook (built by `dashboard/build_twb.py`, data extracts included) with five dashboard tabs, all 1366 × 768 (Tableau's Generic Desktop size), already laid out on one pixel grid, with navigation buttons on every page (worksheet tabs are hidden):
- **Overview:** KPI tiles and six charts. A Metric picker switches the monthly chart (Profit, ROAS, CPA, CTR, CVR). Clicking a keyword theme or a match type × device cell filters the bid list. Clicking any ad group bar opens it on the Ad group tab.
- **Findings:** the four takeaways, each pointing to the chart that shows it.
- **Bid simulator:** sliders for the bid cap, minimum conversions, target ROAS and click elasticity. Calculated fields rerun the target-CPA rule from `src/bidsim.py` live, and November is re-costed at the new bids. At the default settings it matches the published rule exactly (26 down, 4 up, 9 held; ROAS 0.90 to 0.98 simulated).
- **Ad group:** a drill-down filtered by the click actions: profit and ROAS by month, a month-by-month table with CPA vs break-even and that month's anomaly flags, and the ad group's December bid.
- **Anomalies:** all 32 statistical flags.

 Open it in Tableau Public, check it, then File → Save to Tableau Public As. The manual steps below describe how to build a richer version by hand.

This is a "weekly performance report"-style dashboard, built monthly because the data is monthly. Plan on about 2–3 hours.
You have **Tableau Public (Apple silicon)** installed. Publishing needs a free Tableau Public account (sign in from the app).

## Data sources (all in `dashboard/tableau_data/`)

| File | Grain | Used for |
|---|---|---|
| `fact_adgroup_month.csv` | ad group × month (190 rows), raw counts only | KPIs, trends, match type/device, keyword themes |
| `anomaly_flags.csv` | one row per flag (32 statistical + 15 business-rule) | Anomaly table |
| `bid_recommendations_dec.csv` | one row per ad group (39) | Bid recommendation table |
| `backtest_simulated.csv` | ad group × month, Aug–Nov, actual + simulated | Backtest chart (**label as simulated**) |

Connect: **Data → New Data Source → Text file**, one at a time. Don't join them; each sheet uses its own source.
In `fact_adgroup_month`, set `month_start` to Date. Sort `month` by `month_num` (right-click month → Sort → Field `month_num`).

## Calculated fields (in `fact_adgroup_month`)

Always compute ratios as SUM/SUM. Never average a ratio column.

```
CTR            = SUM([clicks]) / SUM([impressions])
CPC            = SUM([cost]) / SUM([clicks])
CVR            = SUM([conversions]) / SUM([clicks])
CPA            = SUM([cost]) / SUM([conversions])
ROAS           = SUM([revenue]) / SUM([cost])
Profit         = SUM([revenue]) - SUM([cost])
Break-even CPA = SUM([revenue]) / SUM([conversions])
ROAS vs target = [ROAS] - [Target ROAS]          // after creating the parameter below
```

Parameter **Target ROAS** (float, default 1.0, range 0.8–1.5, step 0.05). Show its control on the dashboard.

For month-over-month KPI tiles, use a table calc: `ZN([ROAS]) - LOOKUP(ZN([ROAS]), -1)` along `month`, or simply show the
monthly line beside each tile.

## Sheets

1. **KPI tiles** (5 small sheets or one sheet with Measure Names): Spend, Revenue, ROAS, CPA, Conversions. Filter: month
   (single-value dropdown, default November). Big number plus a "vs prior month" line underneath.
2. **Spend vs revenue by month:** side-by-side bars (`month` on Columns, Measure Values = SUM(cost), SUM(revenue)).
   Use one axis only; never a dual axis.
3. **ROAS trend:** line, `month` × ROAS, with a reference line at the Target ROAS parameter labelled "target".
4. **Match type × device heat table:** Rows `match_type`, Columns `device`, text = ROAS and CPA. Colour by ROAS vs target,
   diverging, centred at 0 (red below, blue above).
5. **Keyword theme profit:** horizontal bars, `keyword_theme` sorted by Profit, colour by sign (Profit < 0). Tooltip:
   spend, ROAS, CPA, break-even CPA, CVR.
6. **Anomaly table** (`anomaly_flags.csv`): ad_group, month, flag_type, metric, prev_value → value, pct_change, robust_z,
   direction. Filter flag_type. Colour `direction` (worse = red, better = blue) and keep the text label.
7. **Bid recommendations** (`bid_recommendations_dec.csv`): ad_group, action, multiplier, actual_cpa, target_cpa,
   conversions, cost. Sort by cost. Colour `action`.
8. *(Optional)* **Backtest** (`backtest_simulated.csv`): monthly SUM(revenue − cost) vs SUM(sim_revenue − sim_cost).
   **Title must say "SIMULATED: assumes click elasticity 0.5, ±20% cap".**

## Dashboard layout for a manual build (1200 × 900, "Paid Search Performance: Jul–Nov 2021")

```
[ Title + month filter + Target ROAS control                                  ]
[ Spend ][ Revenue ][ ROAS ][ CPA ][ Conversions ]
[ Spend vs revenue by month        ][ ROAS trend with target line            ]
[ Match type × device heat table   ][ Keyword theme profit bars              ]
[ Anomaly flags table (filterable)                                           ]
[ Next-cycle bid recommendations table                                       ]
[ Footnote                                                                   ]
```

Make the month filter apply to sheets 1, 4 and 5 (Filter → Apply to Worksheets → Selected). Clicking a keyword theme
should filter the anomaly and bid tables: Dashboard → Actions → Filter, matching on `keyword_theme`.

**Footnote text (paste in):**
> Data: Kaggle "Shopping Mall Paid Search Campaign Dataset" (CC0), described by its uploader as a real, anonymized 2021 Google
> Search campaign. Monthly data, Jul–Nov 2021. ROAS = revenue / cost. Bid recommendations come from a target-CPA rule
> applied to November; projected impacts are simulations under stated assumptions, not observed results. Analysis and
> code: [GitHub link].

## Publish

1. In Tableau Public: **File → Save to Tableau Public As…**, then sign in or create your free account.
2. Name it "Paid Search Performance & Bid Recommendations".
3. Published version: https://public.tableau.com/app/profile/elliot.woo6630/viz/PaidSearchDashboard_17967018683040/Overview
4. Optional: in the workbook settings on Tableau Public, turn on "Allow workbook to be downloaded" so reviewers can inspect it.
