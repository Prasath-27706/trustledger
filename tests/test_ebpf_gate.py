"""
Unit and Latency Benchmark Tests for Layer 0 eBPF Execution Refusal Gate.
"""
import pytest
from fastapi.testclient import TestClient
from layer0_execution.ebpf_gate import EBPFExecutionGate, RiskGatePolicy
from layer0_execution.socket_interceptor import TCPSocketInterceptor
from layer2_validation.guardian import MarketFeedHealth
from layer3_regime.classifier import Regime
from api.main import app


def test_ebpf_gate_initialization():
    gate = EBPFExecutionGate(broker_port=8001, max_latency_ms=100.0, max_epistemic_u=0.50)
    assert gate.broker_port == 8001
    assert gate.max_latency_ms == 100.0
    assert gate.max_epistemic_u == 0.50
    telemetry = gate.get_telemetry()
    assert telemetry['status'] == 'active'
    assert telemetry['dropped_packets_total'] == 0
    assert telemetry['approved_packets_total'] == 0


def test_ebpf_packet_pass_on_nominal_conditions():
    gate = EBPFExecutionGate()
    gate.update_policy(latency_ms=15.0, epistemic_u=0.20, vol_expansion=True, kill_switch=False)

    pkt = b'{"action": "BUY", "symbol": "EURUSD", "volume": 0.1}'
    res = gate.inspect_packet(pkt)
    assert res.action == 'XDP_PASS'
    assert res.dropped is False
    assert res.reason is None
    assert gate.policy.approved_packets_total == 1


def test_ebpf_packet_drop_on_latency_spike():
    gate = EBPFExecutionGate(max_latency_ms=100.0)
    gate.update_policy(latency_ms=150.0, epistemic_u=0.20, vol_expansion=True)

    pkt = b'{"action": "BUY", "symbol": "EURUSD", "volume": 0.1}'
    res = gate.inspect_packet(pkt)
    assert res.action == 'XDP_DROP'
    assert res.dropped is True
    assert 'LATENCY_SPIKE' in res.reason
    assert gate.policy.dropped_packets_total == 1


def test_ebpf_packet_drop_on_high_epistemic_uncertainty():
    gate = EBPFExecutionGate(max_epistemic_u=0.50)
    gate.update_policy(latency_ms=15.0, epistemic_u=0.747, vol_expansion=True)

    pkt = b'{"action": "BUY", "symbol": "EURUSD", "volume": 0.1}'
    res = gate.inspect_packet(pkt)
    assert res.action == 'XDP_DROP'
    assert res.dropped is True
    assert 'HIGH_EPISTEMIC_UNCERTAINTY' in res.reason
    assert gate.policy.dropped_packets_total == 1


def test_ebpf_packet_drop_on_killswitch():
    gate = EBPFExecutionGate()
    gate.set_killswitch(True)

    pkt = b'{"action": "BUY", "symbol": "EURUSD", "volume": 0.1}'
    res = gate.inspect_packet(pkt)
    assert res.action == 'XDP_DROP'
    assert res.dropped is True
    assert 'KILLSWITCH' in res.reason


def test_ebpf_latency_micro_benchmark():
    gate = EBPFExecutionGate()
    bench = gate.benchmark_latency(iterations=1000)
    assert bench['iterations'] == 1000
    assert bench['ebpf_mean_latency_us'] < 1000.0  # Must be sub-millisecond (< 1 ms = < 1000 us)
    assert bench['ebpf_mean_latency_ns'] > 0.0


def test_socket_interceptor_with_ebpf_integration():
    interceptor = TCPSocketInterceptor()
    # Stale latency feed
    feed = MarketFeedHealth(latency_ms=250.0, bid_ask_spread=0.0002, normal_spread_baseline=0.0001)
    res = interceptor.inspect_and_send_packet(
        raw_packet_bytes=b'{"action":"SELL"}',
        socket_obj=None,
        strategy_id="test_ebpf",
        feed_health=feed,
        conformal_radius=0.01,
        regime=Regime.TRENDING,
        epistemic_uncertainty=0.15,
        vol_expansion_detected=True,
    )
    assert res.dispatched is False
    assert res.ebpf_action == 'XDP_DROP'
    assert 'LATENCY_SPIKE' in res.refusal_reason


def test_ebpf_api_endpoints():
    client = TestClient(app)
    # Status
    res = client.get('/api/v1/gate/ebpf')
    assert res.status_code == 200
    data = res.json()
    assert data['status'] == 'success'
    assert 'ebpf' in data

    # Arm Killswitch
    res_arm = client.post('/api/v1/gate/ebpf/killswitch', json={'active': True})
    assert res_arm.status_code == 200
    assert res_arm.json()['kill_switch_active'] is True

    # Disarm Killswitch
    res_disarm = client.post('/api/v1/gate/ebpf/killswitch', json={'active': False})
    assert res_disarm.status_code == 200
    assert res_disarm.json()['kill_switch_active'] is False
