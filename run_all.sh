#!/usr/bin/env bash
# Rebuild everything from the raw Kaggle CSV.
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
$PY src/prepare.py                       # clean data + data-quality log -> data/processed/
$PY notebooks/build_notebook.py          # (re)generate the notebook from its source
(cd notebooks && ../.venv/bin/jupyter nbconvert --to notebook --execute --inplace paid_search_analysis.ipynb)  # figures/, tableau CSVs
$PY src/build_excel.py                   # excel/paid_search_bid_model.xlsx
$PY dashboard/build_twb.py               # dashboard/paid_search_dashboard.twbx (Tableau workbook + .hyper extracts)
rm -f hyperd*.log
echo "Done."
