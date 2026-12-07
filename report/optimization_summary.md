# Paid search performance report & optimization recommendations

**Account:** anonymized US shopping mall, Google Search, coupon/promo-code keywords
**Period:** July–November 2021 (monthly data) · **Source:** [Kaggle: Shopping Mall Paid Search Campaign Dataset](https://www.kaggle.com/datasets/marceaxl82/shopping-mall-paid-search-campaign-dataset), CC0
**Note:** the brief asked for a weekly report, but the data is monthly, so this is written as a month-over-month report.
Numbers marked *simulated* come from a bid model with stated assumptions; they are not observed results.

## Headline

| | Jul–Nov 2021 |
|---|---|
| Spend | $635,372 |
| Revenue | $561,960 |
| ROAS (revenue / cost) | **0.88** |
| Profit (revenue − cost) | **−$73,412** |
| Conversions | 95,996 |
| CPA | $6.62 vs break-even CPA of $5.85 (revenue per conversion) |
| CTR / CPC / CVR | 34.6% / $0.69 / 10.4% |

The account lost money in 4 of 5 months. October was the only month above break-even (ROAS 1.01). November spend tripled
to $281K for Black Friday/Cyber Monday, and ROAS fell back to 0.90. **The core problem is that a conversion is worth about
$5.85 in revenue, and the account pays about $6.62 to get one.**

## What's working, what isn't

| Segment | Spend | ROAS | CPA | Note |
|---|---|---|---|---|
| Exact 1:1 single-keyword ad groups | $462.7K (73%) | 0.89 | $6.39 | Best CTR (39%) and CPA, but still below break-even |
| Exact themed ad groups | $105.3K (17%) | 0.89 | $7.00 | |
| Phrase | $67.4K (11%) | 0.81 | $7.86 | Weakest match type |
| **Phrase × Mobile** | $31.3K | **0.72** | $8.72 | Worst match-type/device cell; November ROAS 0.69 on $15.0K |
| Desktop vs Mobile | $287K / $349K | 0.90 / 0.87 | $6.80 / $6.48 | Desktop converts 2.3× better (18.0% vs 7.8%) but pays 2.4× the CPC ($1.22 vs $0.51). Net: close to even |
| **"Sale" keywords** | $10.6K | **0.40** | $15.32 | 4.0% CVR vs 10.4% account. 18 of the 32 statistical anomaly flags |
| "Offer" keywords | $12.1K | 0.74 | $8.81 | |
| "Competitor" keywords | $2.1K | 0.77 | $7.83 | |
| Black Friday/Cyber Monday | $47 | 4.36 | $1.52 | Profitable but tiny test (November only) |

## Anomalies flagged

- **32 statistical flags** (21 worse, 11 better) out of 543 scored month-over-month changes. Each flag is an ad-group change
  in CPA/CPC/CTR/CVR/ROAS that sits ≥3 robust standard deviations from that month's account-wide move.
- **Top flag:** Exact / Mobile / "Sale" in November. CPC went from $0.38 to $1.25 (+228%, account +1%) and CPA from $10.65
  to $41.89. Most likely Black Friday auction pressure on generic "sale" queries.
- **15 business-rule flags:**
  - 8 ad-group-months with ROAS < 0.7 on ≥ $1K spend. Five of these are in November, including both "Sale" groups and
    Phrase / Mobile / Offer (ROAS 0.64 on $5.1K).
  - 7 with spend and zero conversions. All are tiny (≤ $8).
- **Data-quality flag:** the source file's "Conv Rate" column can't be reproduced from its own counts, so CVR is recomputed.

## Recommendations (in priority order)

1. **Bring account-level bids down toward the break-even CPA.** Almost every ad group runs above it.
   - In the Aug–Nov backtest, the target-CPA rule improves *simulated* profit by **+$22K** (ROAS 0.90 → 0.94; −2.4%
     conversions). A cut-only version improves it by **+$38.5K** (ROAS 0.97; −3.9% conversions).
   - Applied to November, the rule recommends decreasing bids on **26 of 39** ad groups. Re-costed on November traffic,
     *simulated* ROAS goes 0.90 → 0.98.
   - See `excel/paid_search_bid_model.xlsx`.
2. **Pause or rebuild the "Sale" ad groups.** $10.6K spend, ROAS 0.40, 4.0% CVR.
   - The ROAS decomposition shows this is a conversion-rate problem, not a CPC problem. People searching "sale" don't
     want a code, so cheaper clicks won't fix it.
   - Either send them to a sale landing page or pause. Pause Exact / Mobile / "Sale" now (ROAS 0.16 in November).
3. **Tighten Phrase on mobile.** ROAS 0.72 over the period.
   - Lower the mobile bid adjustment on Phrase ad groups, and mine the search-terms report for negatives. That report
     isn't in this dataset, so this step needs account access.
   - Cut or pause Offer and Competitor (ROAS 0.74 / 0.77).
4. **No blanket device adjustment.** Desktop and mobile CPA are within 5% ($6.80 vs $6.48). Adjust device bids per ad group on CPA/ROAS.
5. **Work the value side.** Revenue per conversion (~$5.85) is the binding constraint. Revenue is ~4.6% of the "sale amount"
   column, which suggests a commission-style payout (my inference; the dataset doesn't say). Raising value per conversion
   (payout rates, basket size) moves ROAS more than any bid change can.
6. **Speed up the bid cycle and stop raising bids on one good month.**
   - With perfect foresight (same-month data) the rule would have recovered +$44K vs +$22K. The one-month lag costs half the gain.
   - Ad-group efficiency is weakly persistent (Spearman ρ = 0.24 month to month). In the backtest, raising bids on last
     month's winners lost $16.4K. November is the clearest case: bids went up after a strong October, November regressed,
     and the simulated November loss was worse than actual.
   - Run the rule weekly on a trailing window, and require sustained performance before increasing bids.
7. **Plan Black Friday/Cyber Monday as its own campaign next year.** The BFCM ad groups hit ROAS 4.4, but on $47, which is
   too small to size the opportunity.

## What the bid model can and can't tell you

- The click response to a bid change (elasticity) **couldn't be estimated** from this data (estimate 0.17, 95% CI −0.60 to
  0.95), so the simulation uses an assumed 0.5 and is stress-tested at 0.25–1.0. Profit improves in every scenario
  (+$12K to +$27K for the lagged rule).
- **The rule did not beat a uniform bid cut of the same spend** (it trailed by $0.2K–$3.5K across scenarios). At monthly
  cadence, the value is in bidding the account down, not in choosing which ad groups to cut. Part of this comes from the
  simulation giving every ad group the same response curve, which favours simple cuts.
