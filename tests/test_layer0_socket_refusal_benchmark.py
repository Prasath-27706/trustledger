"""
Unit and Latency Benchmark Tests for Layer 0 Network Socket Refusal Gate.
Validates sub-millisecond execution latency overhead (< 1ms target).
"""
import pytest
import time
from layer0_execution.socket_interceptor import TCPSocketInterceptor
from layer2_validation.guardian import MarketFeedHealth
from layer3_regime.classifier import Regime


def test_socket_interceptor_approved_dispatch():
    interceptor = TCPSocketInterceptor()
    feed = MarketFeedHealth(latency_ms=100.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
    
    packet_data = b'{"action": "SUBMIT_ORDER", "symbol": "EURUSD", "volume": 0.1}'
    result = interceptor.inspect_and_send_packet(
        raw_packet_bytes=packet_data,
        socket_obj=None,
        strategy_id="strat_test",
        feed_health=feed,
        conformal_radius=0.0050,
        regime=Regime.TRENDING
    )
    
    assert result.dispatched is True
    assert result.bytes_sent == len(packet_data)
    assert result.latency_microseconds < 1000.0  # Must be sub-millisecond (< 1000 us = < 1 ms)


def test_socket_interceptor_forwards_expansion_refusal_to_guardian():
    class PassThroughEBPF:
        def update_policy(self, **kwargs):
            return None

        def inspect_packet(self, raw_packet_bytes):
            return type("Decision", (), {"dropped": False})()

    class RecordingSocket:
        def __init__(self):
            self.sent = []

        def sendall(self, raw_packet_bytes):
            self.sent.append(raw_packet_bytes)

    interceptor = TCPSocketInterceptor(ebpf_gate=PassThroughEBPF())
    socket_obj = RecordingSocket()
    feed = MarketFeedHealth(latency_ms=20.0, bid_ask_spread=0.0001, normal_spread_baseline=0.0001)
    result = interceptor.inspect_and_send_packet(
        raw_packet_bytes=b'{"action": "SUBMIT_ORDER"}',
        socket_obj=socket_obj,
        strategy_id="strat_test",
        feed_health=feed,
        conformal_radius=0.0010,
        regime=Regime.TRENDING,
        epistemic_uncertainty=0.4,
        vol_expansion_detected=False,
    )

    assert result.dispatched is False
    assert result.bytes_sent == 0
    assert result.refusal_reason == "LOW_VOLATILITY_EXPANSION"
    assert socket_obj.sent == []


def test_socket_interceptor_stale_feed_refusal():
    interceptor = TCPSocketInterceptor()
    stale_feed = MarketFeedHealth(latency_ms=2500.0, bid_ask_spread=0.0005, normal_spread_baseline=0.0001, is_stale=True)
    
    packet_data = b'{"action": "SUBMIT_ORDER", "symbol": "EURUSD", "volume": 0.1}'
    result = interceptor.inspect_and_send_packet(
        raw_packet_bytes=packet_data,
        socket_obj=None,
        strategy_id="strat_test",
        feed_health=stale_feed,
        conformal_radius=0.0050,
        regime=Regime.TRENDING
    )
    
    assert result.dispatched is False
    assert result.bytes_sent == 0
    assert "STALE" in result.refusal_reason or "LATENCY" in result.refusal_reason
    assert result.latency_microseconds < 1000.0  # Must be sub-millisecond (< 1000 us = < 1 ms)


def test_socket_refusal_latency_benchmark():
    interceptor = TCPSocketInterceptor()
    stale_feed = MarketFeedHealth(latency_ms=3000.0, bid_ask_spread=0.0008, normal_spread_baseline=0.0001, is_stale=True)
    packet_data = b'{"action": "SUBMIT_ORDER"}'
    
    latencies = []
    for _ in range(1000):
        t0 = time.perf_counter()
        res = interceptor.inspect_and_send_packet(
            raw_packet_bytes=packet_data,
            socket_obj=None,
            strategy_id="strat_bench",
            feed_health=stale_feed,
            conformal_radius=0.0050,
            regime=Regime.HIGH_VOLATILITY
        )
        t1 = time.perf_counter()
        latencies.append((t1 - t0) * 1000.0)  # ms
        
    avg_latency_ms = sum(latencies) / len(latencies)
    max_latency_ms = max(latencies)
    
    print(f"\n[SOCKET REFUSAL LATENCY BENCHMARK] Avg Latency: {avg_latency_ms:.4f} ms | Max Latency: {max_latency_ms:.4f} ms")
    assert avg_latency_ms < 1.0  # Average latency must be < 1ms
