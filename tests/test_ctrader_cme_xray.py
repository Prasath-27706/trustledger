"""
Unit & Integration Tests for Native Debian cTrader Bridge and CME X-Ray Provider.
Validates:
  - BasisSyncEngine direct and inverted pair translation.
  - CME X-Ray full-depth L2 translation and real Options GEX calculation.
  - cTrader Bridge ECN depth normalization and Pre-Trade Execution Refusal Gate
    (EDL epistemic uncertainty u <= 0.50 & Zero Gamma Flip check).
"""

import pytest
from layer0_execution.execution_gate import ExecutionRefusalPacketException
from layer1_data.providers.cme_xray_provider import BasisSyncEngine, CMEXRayProvider
from layer1_data.providers.ctrader_bridge import CTraderBridgeProvider


def test_basis_sync_engine_direct_pairs():
    engine = BasisSyncEngine()
    engine.update_spot("EURUSD", 1.08500)
    engine.update_futures("6E", 1.08535)

    offset = engine.get_basis_offset("EURUSD")
    assert offset > 0

    cme_price = 1.08600
    spot_translated = engine.translate_cme_to_spot(cme_price, "EURUSD")
    assert spot_translated < cme_price
    assert abs(spot_translated - (cme_price - offset)) < 0.00001


def test_basis_sync_engine_inverted_pairs():
    engine = BasisSyncEngine()
    # 6J: 1 JPY = 0.00645 USD -> 1/0.00645 = ~155.038 USDJPY
    cme_6j_quote = 0.00645
    spot_usdjpy = 155.00
    engine.update_spot("USDJPY", spot_usdjpy)
    engine.update_futures("6J", cme_6j_quote)

    translated = engine.translate_cme_to_spot(cme_6j_quote, "USDJPY")
    assert translated > 150.0 and translated < 160.0


def test_cme_xray_depth_and_gex():
    cme = CMEXRayProvider()
    depth = cme.get_depth("EURUSD", limit=15)
    assert depth is not None
    assert len(depth.bids) == 15
    assert len(depth.asks) == 15
    assert depth.spread > 0
    assert -1.0 <= depth.obi <= 1.0

    # Test Options GEX calculation
    gex = cme.get_options_gex("EURUSD", current_spot=1.0850)
    assert gex["symbol"] == "EURUSD"
    assert gex["flipPrice"] is not None
    assert gex["callWall"] is not None
    assert gex["putWall"] is not None
    assert gex["regime"] in ("POSITIVE", "NEGATIVE")
    assert len(gex["strikes"]) > 0


def test_ctrader_bridge_depth_and_refusal_gate():
    ctrader = CTraderBridgeProvider()
    depth = ctrader.get_depth("EURUSD", limit=10)
    assert depth is not None
    assert len(depth.bids) == 10
    assert len(depth.asks) == 10
    assert depth.microprice > 0

    # 1. Refusal Gate Check: High Epistemic Uncertainty (u > 0.50)
    with pytest.raises(ExecutionRefusalPacketException) as exc_info:
        ctrader.dispatch_ctrader_order(
            symbol="EURUSD",
            volume=0.10,
            trade_side="BUY",
            epistemic_uncertainty=0.65,
        )
    assert "HIGH_EPISTEMIC_UNCERTAINTY" in str(exc_info.value)

    # 2. Refusal Gate Check: Long Order Below Zero Gamma Flip Ray
    with pytest.raises(ExecutionRefusalPacketException) as exc_info:
        ctrader.dispatch_ctrader_order(
            symbol="EURUSD",
            volume=0.10,
            trade_side="BUY",
            spot_price=1.0820,
            zero_gamma_flip=1.0850,
            epistemic_uncertainty=0.10,
        )
    assert "ZERO_GAMMA_REGIME_VIOLATION" in str(exc_info.value)

    # 3. Approved Order: Passes all gates
    res = ctrader.dispatch_ctrader_order(
        symbol="EURUSD",
        volume=0.05,
        trade_side="BUY",
        spot_price=1.0860,
        zero_gamma_flip=1.0850,
        epistemic_uncertainty=0.10,
    )
    assert res["status"] == "FILLED"
    assert res["venue"] == "CTRADER_OPEN_API"
    assert res["volume"] == 0.05


def test_circuit_breaker_state_machine():
    from layer1_data.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError, CircuitState
    import time

    cb = CircuitBreaker("test_breaker", failure_threshold=3, recovery_timeout=0.1, success_threshold=2)
    assert cb.state == CircuitState.CLOSED
    assert cb.can_execute() is True

    # Record 2 failures -> still closed
    cb.record_failure(RuntimeError("err1"))
    cb.record_failure(RuntimeError("err2"))
    assert cb.state == CircuitState.CLOSED

    # 3rd failure -> trips to OPEN
    cb.record_failure(RuntimeError("err3"))
    assert cb.state == CircuitState.OPEN
    assert cb.can_execute() is False

    with pytest.raises(CircuitBreakerOpenError):
        cb.call(lambda: "should_not_run")

    # Wait for recovery timeout
    time.sleep(0.12)
    assert cb.can_execute() is True
    assert cb.state == CircuitState.HALF_OPEN

    # 1st success in HALF_OPEN -> stays HALF_OPEN
    cb.record_success()
    assert cb.state == CircuitState.HALF_OPEN

    # 2nd success in HALF_OPEN -> transitions back to CLOSED
    cb.record_success()
    assert cb.state == CircuitState.CLOSED
    assert cb.failure_count == 0


def test_provider_circuit_breaker_integration():
    from layer1_data.circuit_breaker import CircuitBreakerOpenError
    cme = CMEXRayProvider()
    assert cme.get_circuit_status()["state"] == "CLOSED"

    # Trip CME circuit breaker manually
    for i in range(5):
        cme.circuit_breaker.record_failure(RuntimeError("Simulated CME disconnect"))

    assert cme.get_circuit_status()["state"] == "OPEN"
    with pytest.raises(CircuitBreakerOpenError):
        cme.get_depth("EURUSD")


