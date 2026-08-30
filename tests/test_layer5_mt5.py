"""
Unit tests for Layer 5 & Layer 0 — MetaTrader 5 Integration Adapter
"""
import pytest
from unittest.mock import patch, MagicMock
from layer5_accounts.account_agent import ComplianceConstraints, AccountState
from layer5_accounts.mt5_agent import MT5AccountAgent
from layer0_execution.mt5_gateway import MT5ExecutionGateway


def test_mt5_account_agent_refresh_state():
    """Verifies that MT5AccountAgent queries the REST bridge and updates local state."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "equity": 10500.0,
        "balance": 10000.0,
        "open_positions": {"EURUSD": 0.1},
        "daily_pnl": 500.0
    }

    constraints = ComplianceConstraints(max_daily_loss=1000.0)
    agent = MT5AccountAgent(account_id="mt5_prop_1", constraints=constraints, bridge_url="http://mock_bridge")

    with patch("requests.get", return_value=mock_response) as mock_get:
        state = agent.refresh_state()

        assert state.equity == 10500.0
        assert state.open_positions == {"EURUSD": 0.1}
        assert state.daily_pnl == 500.0
        assert state.version == 1  # State changed, version bumped

        mock_get.assert_called_once_with("http://mock_bridge/account", params={"account_id": "mt5_prop_1"}, timeout=5)


def test_mt5_account_agent_compliance_check():
    """Verifies compliance constraints block validation locally inside MT5AccountAgent."""
    # Setup agent with daily loss limit of $500
    constraints = ComplianceConstraints(max_daily_loss=500.0)
    agent = MT5AccountAgent(account_id="mt5_prop_2", constraints=constraints)
    
    # 1. Healthy state
    agent._state.daily_pnl = -100.0
    valid, reason = agent.validate_claim(0.1)
    assert valid is True
    assert reason == "ok"

    # 2. Breached daily loss limit
    agent._state.daily_pnl = -600.0
    valid, reason = agent.validate_claim(0.1)
    assert valid is False
    assert "daily loss limit already breached" in reason


def test_mt5_execution_gateway_submit_order():
    """Verifies MT5ExecutionGateway routes order requests correctly and handles success statuses."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "status": "success",
        "ticket": 482093
    }

    gateway = MT5ExecutionGateway(bridge_url="http://mock_bridge")

    with patch("requests.post", return_value=mock_response) as mock_post:
        success = gateway.submit_order(
            account_id="mt5_prop_1",
            instrument="EUR_USD",
            side="buy",
            size=0.1,
            stop_loss=1.0800,
            take_profit=1.0950
        )

        assert success == 482093
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert kwargs["json"]["symbol"] == "EURUSD"
        assert kwargs["json"]["side"] == "BUY"
        assert kwargs["json"]["volume"] == 0.1
        assert kwargs["json"]["stop_loss"] == 1.0800
