"""
BCL Core Domain Model — ConnectionStatus
Universal connection state enum enforced across all connectors.
"""

from enum import Enum, auto


class ConnectionStatus(Enum):
    """
    Standard connection lifecycle states.
    All connector drivers must transition through these explicit states.
    """
    UNINITIALIZED = auto()
    DISCONNECTED = auto()
    CONNECTING = auto()
    AUTHENTICATING = auto()
    CONNECTED = auto()
    RECONNECTING = auto()
    ERROR = auto()
