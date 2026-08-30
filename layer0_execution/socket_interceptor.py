"""
Layer 0 — Low-Latency TCP Socket Packet Interceptor
Wraps outbound network socket connections (FIX / REST / JSON RPC) with low-overhead inline inspection.

If Meta-Cognitive Guardian invalidates execution (M_t < threshold or stale feed),
the interceptor suppresses packet write at the TCP socket layer and returns a NetworkInhibitedResult.
"""
import time
import socket
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, Tuple, Callable
from layer0_execution.execution_gate import ExecutionGate, ExecutionRefusalPacketException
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


class TCPSocketInterceptor:
    """
    Inline Network Socket Interceptor.
    Evaluates execution safety at sub-millisecond latency (< 1ms target) before socket sendall().
    """
    def __init__(self, gate: Optional[ExecutionGate] = None) -> None:
        self.gate = gate or ExecutionGate()

    def inspect_and_send_packet(
        self,
        raw_packet_bytes: bytes,
        socket_obj: Optional[socket.socket],
        strategy_id: str,
        feed_health: MarketFeedHealth,
        conformal_radius: float,
        regime: Regime,
        epistemic_uncertainty: float = 0.0
    ) -> SocketInterceptionResult:
        """
        Sub-millisecond inline packet inspection wrapper.
        Intercepts outbound TCP bytes and suppresses socket sendall() if Guardian score M_t fails.
        """
        t_start = time.perf_counter()
        
        # Guardian Inspection
        decision = self.gate.guardian.inspect_decision(
            strategy_id=strategy_id,
            feed_health=feed_health,
            conformal_radius=conformal_radius,
            regime=regime,
            epistemic_uncertainty=epistemic_uncertainty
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
