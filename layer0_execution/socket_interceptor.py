"""
Layer 0 — User-Space TCP Socket Packet Interceptor
Wraps outbound network socket connections with inline policy + Guardian inspection.

If EBPFExecutionGate policy checks or MetaCognitiveGuardian invalidate execution,
the interceptor suppresses socket `sendall()` and returns SocketInterceptionResult.
Note: Currently exercised in `/api/v1/socket-gate/inspect` and unit tests; real
API order routes enforce refusal via `GateGuard` -> `ExecutionGate`.
"""
import time
import socket
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, Tuple, Callable
from layer0_execution.execution_gate import ExecutionGate, ExecutionRefusalPacketException
from layer0_execution.ebpf_gate import EBPFExecutionGate
from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth
from layer3_regime.classifier import Regime


@dataclass
class SocketInterceptionResult:
    """Telemetry output of socket packet inspection."""
    dispatched: bool
    latency_microseconds: float
    bytes_sent: int
    refusal_reason: Optional[str] = None
    metrics: Dict[str, float] = field(default_factory=dict)
    ebpf_action: str = "XDP_PASS"


class TCPSocketInterceptor:
    """
    Inline Network Socket Interceptor with in-kernel eBPF offload.
    Evaluates execution safety at sub-millisecond latency (< 1ms target) before socket sendall().
    """
    def __init__(
        self,
        gate: Optional[ExecutionGate] = None,
        ebpf_gate: Optional[EBPFExecutionGate] = None,
    ) -> None:
        self.gate = gate or ExecutionGate()
        self.ebpf_gate = ebpf_gate or EBPFExecutionGate()

    def inspect_and_send_packet(
        self,
        raw_packet_bytes: bytes,
        socket_obj: Optional[socket.socket],
        strategy_id: str,
        feed_health: MarketFeedHealth,
        conformal_radius: float,
        regime: Regime,
        epistemic_uncertainty: float = 0.0,
        vol_expansion_detected: Optional[bool] = None,
    ) -> SocketInterceptionResult:
        """
        Sub-millisecond inline packet inspection wrapper.
        First passes through in-kernel eBPF filter (< 1us), then verifies Guardian M_t hull.
        """
        t_start = time.perf_counter()

        # 1. Update & evaluate eBPF Line-Rate Kernel Gate
        is_exp = vol_expansion_detected if vol_expansion_detected is not None else True
        self.ebpf_gate.update_policy(
            latency_ms=feed_health.latency_ms,
            epistemic_u=epistemic_uncertainty,
            vol_expansion=is_exp,
            kill_switch=False,
            is_stale=bool(feed_health.is_stale),
        )
        ebpf_res = self.ebpf_gate.inspect_packet(raw_packet_bytes)

        if ebpf_res.dropped:
            t_end = time.perf_counter()
            latency_us = (t_end - t_start) * 1_000_000.0
            return SocketInterceptionResult(
                dispatched=False,
                latency_microseconds=latency_us,
                bytes_sent=0,
                refusal_reason=ebpf_res.reason or "EBPF_LINE_RATE_DROP",
                metrics={"ebpf_latency_ns": ebpf_res.latency_nanoseconds},
                ebpf_action=ebpf_res.action,
            )
        
        # Guardian Inspection
        decision = self.gate.guardian.inspect_decision(
            strategy_id=strategy_id,
            feed_health=feed_health,
            conformal_radius=conformal_radius,
            regime=regime,
            epistemic_uncertainty=epistemic_uncertainty,
            vol_expansion_detected=vol_expansion_detected
        )
        
        t_end = time.perf_counter()
        latency_us = (t_end - t_start) * 1_000_000.0  # Convert seconds to microseconds
        
        if not decision.approved:
            reason = decision.refusal_reason or "GUARDIAN_REFUSAL"
            return SocketInterceptionResult(
                dispatched=False,
                latency_microseconds=latency_us,
                bytes_sent=0,
                refusal_reason=reason,
                metrics=decision.metrics
            )
            
        # Physical Socket Dispatch (if socket provided)
        bytes_sent = len(raw_packet_bytes)
        if socket_obj:
            try:
                socket_obj.sendall(raw_packet_bytes)
            except Exception as e:
                return SocketInterceptionResult(
                    dispatched=False,
                    latency_microseconds=latency_us,
                    bytes_sent=0,
                    refusal_reason=f"SOCKET_ERROR: {str(e)}",
                    metrics=decision.metrics
                )
                
        return SocketInterceptionResult(
            dispatched=True,
            latency_microseconds=latency_us,
            bytes_sent=bytes_sent,
            metrics=decision.metrics
        )
