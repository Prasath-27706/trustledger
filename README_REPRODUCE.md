# TrustLedger — Faculty Replication Guide

This package is self-contained. All headline numbers in the evaluation guide can be
reproduced on a normal laptop without a GPU, broker account, or internet connection.

## 1. Environment

Python 3.10+ is required. From the package root:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install numpy pandas scipy pytest
```

`requirements.txt` lists the full platform dependencies. The verification scripts
intentionally need only the four lightweight packages above.

## 2. One-command verification

### Currently supported safety check (recommended; no Monte Carlo)

```bash
python3 verify_all.py --safety
```

Expected result: `SAFETY VERIFICATION: ALL CHECKS PASSED`.

This runs currently verified **E13 calibration, refusal analysis, sizing, out-of-sample outputs**, checks no dropped entries / P-CRC coverage / measured sizing improvements, and runs 16 targeted safety + mechanism test files. It writes temporary outputs, not shipped results. **It does not run full test suite, live broker, kernel, or full stale claims.**

### Full legacy verification (heavy; not `<8GB`-safe alongside other jobs)

```bash
python3 verify_all.py
```

Expected result: `OVERALL: ALL CHECKS PASSED`.

The script runs, in order:

| Step | Script | What it proves |
|---|---|---|
| 1 | `research_suite/gold_snap_benchmark.py` | 15-year XAUUSD backtest: baseline vs Binary Guard vs P-CRC |
| 2 | `research_suite/stress_test_monte_carlo_sensor.py` | Monte Carlo + sensor fault gauntlet |
| 3 | `models/1h/edl_weights_meta.json` | Trained K=2 model metadata + holdout results |
| 4 | `pytest tests/test_layer0_socket_refusal_benchmark.py tests/test_layer4_pcrc_benchmark.py` | Socket refusal + P-CRC DAG behaviour |

**Full reproduction is not equivalent to `--safety`.** Several historical printed claims remain separate; see `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md`. Canonical verified safety scope is `verify_all.py --safety`. Full currently checked-in test suite passes **81/81 test files, run individually offline**; this does not test live MT5/external services, run separate full legacy `verify_all`, prove shipped reports, or validate every historical claim. See verification log for test migrations, mocks, and scope.

## 3. Manual steps (same as the Word guide)

```bash
python3 research_suite/gold_snap_benchmark.py
python3 research_suite/stress_test_monte_carlo_sensor.py
cat models/1h/edl_weights_meta.json
python3 -m pytest trustledger/tests/test_layer0_socket_refusal_benchmark.py \
                    trustledger/tests/test_layer4_pcrc_benchmark.py -v
```

## 4. Dataset

`data/XAUUSD_1h.csv` (43,151 hourly bars, 2011-11-02 to 2026-09-03) is included at
the package root. Code resolves it automatically. To use a different location:

```bash
export TRUSTLEDGER_DATA_DIR=/absolute/path/to/data
```

## 5. Metric scope (important)

Do not mix results from **different evaluation targets or harnesses**:

- **Currently deployed model:** `BinaryExpansionHead`, K=2, volatility expansion.
  It is not a 3-class regime-distillation model. Rule-based regime selection remains; sensor-only assets can run without a trained head.
- **Canonical checked-in K=2 heads:** `models/1h`, `models/4h`, `models/xauusd_1h`, each `W3` output dimension `2`.
- **Canonical verified headline for `--safety`:** currently checked-out `e13_risk_coverage` run; `43,151` XAUUSD bars; `1,895` entries; P-CRC `.9517`; baseline PF `1.617` / DD `$1,664.73`; `sizing_only` PF `2.028` / DD `$874.64`; `gate_plus_sizing` PF `2.462` / DD `$620.75`.
- **Research harness `gold_snap_benchmark` numbers are not automatically deployed-chain numbers.** Fresh outputs, checked-in generated JSON, shipped printed reports, and historical documents must be reconciled explicitly.
- **Archived 3-class material** in `models/_archive_3class/`, `tests/test_multi_tf_models`, `tests/test_audit_regression`, old session reports, or historical documents is **not currently verified deployed performance**. Removed per-timeframe K=3 artifacts must not be restored as evidence.
- **`docs/MODEL_RESULTS_SUMMARY.md`** is canonical model-results scope; root `docs/` verified measurement records supersede stale inner/printed claims.

## 6. Common issues

- **`ModuleNotFoundError: pandas`** — install the four packages above.
- **PostgreSQL tests skipped** — expected on a laptop without a local database;
  `conftest.py` skips DB-backed tests automatically.
- **Windows path errors** — run commands from the package root, not from inside
  `trustledger/`.

## 7. Code review starting points

See `CODE_REVIEW_GUIDE.md` for a mechanism-to-file map and suggested reading order.
