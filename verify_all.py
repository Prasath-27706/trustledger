"""One-command reproduction check for the TrustLedger capstone package.

Run from the package root:
    python3 verify_all.py

It locates the code and dataset regardless of whether this file sits at the
repository root (./research_suite) or the packaged root (./trustledger).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _find_code_root() -> Path:
    for candidate in (ROOT, ROOT / "trustledger"):
        if (candidate / "research_suite").is_dir() and (candidate / "tests").is_dir():
            return candidate
    raise SystemExit("Could not find research_suite/ and tests/ next to verify_all.py")


def _find_data_dir(code_root: Path) -> Path | None:
    for candidate in (
        Path(os.environ.get("TRUSTLEDGER_DATA_DIR", "")),
        code_root / "data",
        ROOT / "data",
        code_root.parent / "data",
        code_root.parent.parent / "data",
    ):
        if candidate and (candidate / "XAUUSD_1h.csv").exists():
            return candidate
    return None


def _run(label: str, cmd: list[str], cwd: Path, env: dict) -> bool:
    print("\n" + "=" * 78)
    print(label)
    print("=" * 78)
    print("$ " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=str(cwd), env=env)
    ok = result.returncode == 0
    print(f"[{'PASS' if ok else 'FAIL'}] {label}")
    return ok


def _check_canonical_payload(payload: dict) -> bool:
    required = {
        "entries", "missing_entries", "population", "aurc", "auec",
        "random_aurc", "oracle_aurc", "chain_coverage", "equity_arms",
        "oos_post_2023_arms",
    }
    missing_keys = sorted(required - payload.keys())
    if missing_keys:
        print("Missing canonical output fields:", ", ".join(missing_keys))
        return False

    entries = int(payload.get("entries", 0))
    missing_entries = list(payload.get("missing_entries") or [])
    chain_coverage = float((payload.get("chain_coverage") or {}).get("overall", 0.0))
    arms = payload.get("equity_arms") or {}
    baseline = arms.get("baseline") or {}
    sizing = arms.get("sizing_only") or {}

    checks = [
        ("1,895 baseline entries", entries == 1895),
        ("no dropped entries", not missing_entries),
        ("all baseline entries retained", int(baseline.get("n", 0)) == entries),
        ("all sizing entries retained", int(sizing.get("n", 0)) == entries),
        ("P-CRC coverage near nominal", abs(chain_coverage - 0.95) <= 0.02),
        ("sizing improves profit factor", float(sizing.get("pf", 0.0)) > float(baseline.get("pf", 0.0))),
        ("sizing reduces drawdown", float(sizing.get("max_dd_dollars", float("inf"))) < float(baseline.get("max_dd_dollars", 0.0))),
    ]
    for label, ok in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {label}")

    print(f"Entries             : {entries:,}; dropped: {len(missing_entries)}")
    print(f"P-CRC coverage      : {chain_coverage:.4f} (target 0.95)")
    print(f"Baseline PF / DD    : {float(baseline.get('pf', 0.0)):.3f} / ${float(baseline.get('max_dd_dollars', 0.0)):,.2f}")
    print(f"Sizing PF / DD      : {float(sizing.get('pf', 0.0)):.3f} / ${float(sizing.get('max_dd_dollars', 0.0)):,.2f}")
    return all(ok for _, ok in checks)


def run_safety_verification() -> int:
    code_root = _find_code_root()
    data_dir = _find_data_dir(code_root)
    if data_dir is None:
        print("ERROR: data/XAUUSD_1h.csv was not found.")
        return 2

    env = os.environ.copy()
    env["TRUSTLEDGER_DATA_DIR"] = str(data_dir)
    env["TRUSTLEDGER_OFFLINE"] = "1"
    env["OMP_NUM_THREADS"] = "2"
    env["MKL_NUM_THREADS"] = "2"

    e13_runner = """import sys
from pathlib import Path
import research_suite.e13_risk_coverage as e13
report_path = Path(sys.argv[1])
sys.argv = [sys.argv[0]]
e13.REPORT_PATH = report_path
raise SystemExit(e13.main())
"""

    safety_tests = [
        "tests/test_mechanism_pipeline.py",
        "tests/test_stationary_risk_pipeline.py",
        "tests/test_dynamic_sizing.py",
        "tests/test_isotonic_sizing.py",
        "tests/test_gate_guard.py",
        "tests/test_live_mechanisms.py",
        "tests/test_live_restart_warmup.py",
        "tests/test_layer2_guardian.py",
        "tests/test_layer3_conflict_resolver.py",
        "tests/test_layer4_calibration.py",
        "tests/test_layer4_pcrc_benchmark.py",
        "tests/test_api_edl_socket_gate.py",
        "tests/test_ebpf_gate.py",
        "tests/test_layer0_socket_refusal_benchmark.py",
        "tests/test_integration_closed_loop.py",
        "tests/test_cross_asset_approval_rates.py",
    ]

    results: list[bool] = []
    print("\nCanonical safety verification (not the full test suite; no Monte Carlo).")
    print(f"Code root : {code_root}")
    print(f"Data dir  : {data_dir}")

    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "e13_risk_coverage.json"
        ran = _run(
            "Step 1 - canonical E13 calibration, refusal, sizing, and out-of-sample measurement",
            [sys.executable, "-c", e13_runner, str(report_path)],
            code_root,
            env,
        )
        results.append(ran)
        if ran and report_path.exists():
            try:
                payload = json.loads(report_path.read_text(encoding="utf-8"))
                results.append(_check_canonical_payload(payload))
            except (OSError, ValueError, TypeError) as exc:
                print(f"FAIL: could not validate canonical output: {exc}")
                results.append(False)
        elif ran:
            print("FAIL: canonical E13 output was not created")
            results.append(False)

    results.append(_run(
        "Step 2 - targeted safety and mechanism regression tests",
        [sys.executable, "-m", "pytest", *safety_tests, "-q"],
        code_root,
        env,
    ))

    ok = all(results)
    print("\n" + "=" * 78)
    print(f"SAFETY VERIFICATION: {'ALL CHECKS PASSED' if ok else 'ONE OR MORE CHECKS FAILED'}")
    print("Scope: canonical checks passed; full test suite and other project claims not checked." if ok else "Fix the failed checks above; do not reuse stale result tables.")
    print("=" * 78)
    return 0 if ok else 1


def main() -> int:
    code_root = _find_code_root()
    data_dir = _find_data_dir(code_root)

    env = os.environ.copy()
    if data_dir:
        env["TRUSTLEDGER_DATA_DIR"] = str(data_dir)

    print(f"Code root : {code_root}")
    print(f"Data dir  : {data_dir or 'NOT FOUND'}")
    print(f"Python    : {sys.version.split()[0]}")

    if data_dir is None:
        print(
            "\nERROR: data/XAUUSD_1h.csv was not found. The 15-year benchmark "
            "cannot run without it."
        )
        return 2

    checks: list[tuple[str, list[str], Path]] = [
        (
            "Step 1 - 15-year institutional backtest",
            [sys.executable, str(code_root / "research_suite" / "gold_snap_benchmark.py")],
            ROOT,
        ),
        (
            "Step 2 - Monte Carlo + sensor fault gauntlet",
            [
                sys.executable,
                str(code_root / "research_suite" / "stress_test_monte_carlo_sensor.py"),
            ],
            ROOT,
        ),
        (
            "Step 4 - socket refusal + P-CRC unit tests",
            [
                sys.executable,
                "-m",
                "pytest",
                str(code_root / "tests" / "test_layer0_socket_refusal_benchmark.py"),
                str(code_root / "tests" / "test_layer4_pcrc_benchmark.py"),
                "-q",
            ],
            ROOT,
        ),
    ]

    results = [_run(label, cmd, cwd, env) for label, cmd, cwd in checks]

    print("\n" + "=" * 78)
    print("Step 3 - trained model metadata")
    print("=" * 78)
    meta_path = code_root / "models" / "1h" / "edl_weights_meta.json"
    weights_path = code_root / "models" / "1h" / "edl_weights.npz"
    if meta_path.exists() and weights_path.exists():
        import numpy as np
        meta = json.loads(meta_path.read_text())
        k = int(meta.get("num_classes", 0))
        w3 = int(np.load(weights_path)["W3"].shape[1])
        print(f"file                : {meta_path}")
        print(f"timeframe           : {meta.get('timeframe')}")
        print(f"training_samples    : {meta.get('train_samples', meta.get('training_samples'))}")
        print(f"holdout_samples     : {meta.get('holdout_samples')}")
        print(f"task                : {meta.get('task', 'Volatility Expansion (K=2)')}")
        print(f"num_classes (meta)  : {k}")
        print(f"num_classes (W3)    : {w3}")
        print(f"label_names         : {meta.get('label_names')}")
        print(f"operating_threshold : {meta.get('operating_threshold')}")
        print(f"threshold_selection : {meta.get('threshold_selection')}")
        print(f"validation_protocol : {meta.get('validation_protocol')}")
        print(f"holdout_acc         : {float(meta.get('holdout_acc', 0.0)):.4f}")
        print(f"holdout_bal_acc     : {float(meta.get('holdout_bal_acc', 0.0)):.4f}")
        print(f"holdout_roc_auc     : {float(meta.get('holdout_roc_auc', 0.0)):.4f}")
        if k != w3:
            print(f"ERROR: metadata says K={k}, weights have {w3} outputs")
            results.append(False)
        else:
            print("weight/metadata K   : MATCH")
            print("[PASS] Step 3 - trained model metadata")
            results.append(True)
    else:
        print(f"ERROR: missing {meta_path} or {weights_path}")
        results.append(False)

    ok = all(results)
    print("\n" + "=" * 78)
    print(f"OVERALL: {'ALL CHECKS PASSED' if ok else 'ONE OR MORE CHECKS FAILED'}")
    print("=" * 78)
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--safety"]:
        raise SystemExit(run_safety_verification())
    raise SystemExit(main())
