"""
BCL Core Domain Model — ConnectorConfiguration
Universal configuration object for initializing any broker or exchange connector.
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any


@dataclass
class ConnectorConfiguration:
    """
    Unified configuration passed to connectors during initialization.
    Connectors must consume parameters from this object instead of raw positional args.
    """
    broker_name: str
    server: Optional[str] = None
    login: Optional[str] = None
    password: Optional[str] = None
    terminal_path: Optional[str] = None
    bridge_url: str = "http://127.0.0.1:8001"
    default_symbol: str = "EURUSD"
    polling_interval_ms: int = 100
    reconnect_policy: Dict[str, Any] = field(default_factory=lambda: {
        "auto_reconnect": True,
        "max_retries": 10,
        "initial_backoff_sec": 1.0,
        "max_backoff_sec": 30.0
    })
    extra_params: Dict[str, Any] = field(default_factory=dict)
