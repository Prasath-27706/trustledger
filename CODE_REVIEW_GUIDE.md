# TrustLedger — Code Review Guide (Option C Verified Contract)

This guide maps the **currently verified** research and execution-safety architecture in `trustledger_repo_skeleton/trustledger/`. The repository also contains the trading platform UI/API (`frontend/`, `api/main.py`, broker providers) and historical/research scripts (`scripts/phase*.py`, `models/_archive_3class/`); those are separate from the canonical safety verification scope.

---

## 1. Suggested Reading Order (Verified Pipeline)

| Order | File | Role in Verified System |
|---|---|---|
| 1 | `layer3_regime/stationary_features.py` | Causal 19-D dimensionless OHLCV extractor (`StationaryFeatureStream`, O(1) parity with batch) |
| 2 | `layer3_regime/binary_edl.py` | Deployed `K=2` `BinaryExpansionHead` (`models/1h`, `4h`, `xauusd_1h`; `u`, `p_expand`, `expansion`) |
| 3 | `layer3_regime/online_bayes_meta.py` | Pure-NumPy causal `OnlineBayesMeta` (Newton-IRLS L2 logistic + Laplace `p_loss`, `u_epi`, `risk_ucb`) |
| 4 | `layer4_calibration/isotonic_sizing.py` | `WalkForwardIsotonicSizer` (causal PAVA mapping to `.5x / 1x / 1.5x` + `refuse_quantile=0.80`) |
| 5 | `layer4_calibration/provenance.py` | W3C-PROV DAG (`ProvenanceGraphState`, `compute_path_distance`, `remove_node`) |
| 6 | `layer4_calibration/pcrc.py` | `ProvenanceConformalController` (`prov_scale=150`, `1e-4 * |pred|` floor, marginal 0.95 calibration) |
| 7 | `layer3_regime/conflict_resolver.py` | Corrected order-free R-EECR Dempster fusion + empirical `H(R_t)` discount (advisory in chain) |
| 8 | `layer2_validation/guardian.py` | `MetaCognitiveGuardian` hull `M_t` + hard feed/radius/uncertainty checks |
| 9 | `engine/mechanism_pipeline.py` | Single unified `MechanismChain` orchestrator (`SETTLE_WINDOW=500`, `CHAIN_MAX_CONFORMAL_RADIUS=0.05`, `u<=0.60`) |
| 10 | `layer0_execution/execution_gate.py` & `api/gate_guard.py` | Real user-space order refusal path (`ArmedGate` -> `ExecutionGate.inspect_and_dispatch`) |
| 11 | `research_suite/e13_risk_coverage.py` & `verify_all.py` | Canonical risk-coverage audit + `--safety` lightweight reproduction |

---

## 2. Mechanism-to-Code Map & Active Contract

| Mechanism | Entry point | Active Contract | Primary Tests |
|---|---|---|---|
| 19-D features + K=2 EDL | `binary_edl.py:BinaryExpansionHead.predict` | `K=2` volatility expansion (`NO_EXPANSION`, `VOL_EXPANSION`), 19-D input; `None` -> sensor-only | `tests/test_stationary_risk_pipeline.py`, `tests/test_phase8_target.py` |
| Regime classification | `mechanism_pipeline.py:MechanismChain._rule_classify` | Deterministic rules (`TRENDING`, `RANGING`, `HIGH_VOLATILITY`); K=3 neural regime retired | `tests/test_cross_asset_approval_rates.py` |
| Predictive meta-risk | `online_bayes_meta.py:OnlineBayesMeta.predict` | Causal Laplace logistic regression on settled `(entry_features, pnl <= 0)` (`min_samples=150`) | `tests/test_stationary_risk_pipeline.py`, `tests/test_live_restart_warmup.py` |
| Dynamic sizing & refusal | `isotonic_sizing.py:WalkForwardIsotonicSizer` + `replay_engine.py` | `size_scale` in `{0.5, 1.0, 1.5}` (1.0 cold-start/sensor-only); custom/injected `size_scale <= 0` refuses (`0x`, no `0.01` fallback) | `tests/test_isotonic_sizing.py`, `tests/test_dynamic_sizing.py` |
| P-CRC calibration | `pcrc.py:ProvenanceConformalController.calibrate_prediction` | Marginal 0.95 calibration (`0.9517` XAUUSD); linear-chain fast path in `MechanismChain`; `conf_scale` is telemetry only | `tests/test_layer4_calibration.py`, `tests/test_layer4_pcrc_benchmark.py` |
| R-EECR fusion | `conflict_resolver.py:RegimeConflictResolver.resolve_fusion` | Order-free Dempster fusion + `REGIME_ENTROPY_WINDOW=20`; `REFUSAL_MASS_VETO=False` (advisory; fault-triggered under `scenario.evidence_conflict`) | `tests/test_layer3_conflict_resolver.py` |
| Guardian & chain | `mechanism_pipeline.py:MechanismChain.evaluate` | `u <= 0.60`, `CHAIN_MAX_CONFORMAL_RADIUS=0.05` (or ATR mode), `VOL_EXPANSION_VETO=False`, `PREDICTIVE_RISK_VETO=True` | `tests/test_mechanism_pipeline.py`, `tests/test_layer2_guardian.py` |
| User-space gate | `api/gate_guard.py:ArmedGate.order` -> `execution_gate.py` | Fail-closed when armed (`NO_MECHANISM_SNAPSHOT` / `approved=False` / dispatch re-check); forwards unguarded when disarmed | `tests/test_gate_guard.py`, `tests/test_integration_closed_loop.py` |
| Socket/eBPF wrapper (non-order-route) | `socket_interceptor.py` & `ebpf_gate.py` | User-space policy emulator + `/api/v1/socket-gate/inspect` demo; forwards `is_stale` and `vol_expansion_detected`; **not** kernel-attached and **not** on live API order routes | `tests/test_ebpf_gate.py`, `tests/test_layer0_socket_refusal_benchmark.py` |

---

## 3. Correctness Invariants

1. **Zero lookahead:** `StationaryFeatureStream` is causal O(1); `OnlineBayesMeta` and `WalkForwardIsotonicSizer` only observe outcomes on trade close using entry-bar features (`REBUILD_TAIL_BARS = 1001` reproduces sequential state deterministically).
2. **Binary EDL identity:** `sum(beliefs) + u == 1.0` for `K=2` (`u = 2 / S`).
3. **Zero size-scale refusal:** With pipeline safety enabled, `size_scale <= 0.0` blocks market and pending orders (`GATE_BLOCKED` / rejected); the `0.01` minimum-lot floor applies only to positive scaled sizes.
4. **Fail-closed armed dispatch:** When `ArmedGate` is armed, missing snapshots (`NO_MECHANISM_SNAPSHOT`), refused snapshots (`approved=False`), and `ExecutionGate` exceptions suppress `send_fn`.
5. **Honest scope demarcations (do not overclaim):**
   - Production `MechanismChain` feeds a single linear provenance chain (`_linear_chain = True`), so provenance distance is not separated from bar-index/time lag on single-chain data.
   - `P-CRC` verifies marginal calibration (`0.9517`), not universal distribution-free or branching conditional calibration, and `conf_scale` does not drive `size_scale`.
   - `DirichletBayesianTracker` (`layer3_regime/bayesian_streaming.py`) sits in legacy `MultiTimeframeEDL` (4-D input, incompatible with checked-in 19-D heads) and `strategy_registry.py`; it is **not** wired into `MechanismChain`.
   - `layer0_execution/ebpf/order_filter.bpf.c` is an unattached C policy helper sketch (no `SEC("xdp")`, no BPF maps, no kernel loader).

---

## 4. Verification Commands (`< 8 GB` RAM Safe)

From `trustledger_repo_skeleton/trustledger/`:

```bash
# Canonical lightweight safety + E13 calibration/sizing check (no Monte Carlo):
python3 verify_all.py --safety
```

Expected output: `SAFETY VERIFICATION: ALL CHECKS PASSED` (XAUUSD 1H 43,151 bars, 1,895 entries, P-CRC coverage `0.9517`, `sizing_only` PF `2.028` / DD `$874.64`, `gate_plus_sizing` PF `2.462` / DD `$620.75`, plus 16 targeted safety/mechanism test files).

Full currently checked-in offline test baseline (run sequentially per-file with `TRUSTLEDGER_OFFLINE=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2`): **81 passed / 81 test files** (external-service MT5/bridge tests and heavy `test_api_run_backtest` use explicit mocks; not a live broker or full Monte Carlo check).
