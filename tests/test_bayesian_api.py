"""
Test FastAPI Bayesian Continual Learning endpoints.
"""
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)

def test_bayesian_state_endpoint():
    res = client.get('/api/v1/bayesian/state?timeframe=1m')
    assert res.status_code == 200
    data = res.json()
    assert data['status'] == 'success'
    assert 'telemetry' in data
    assert data['telemetry']['decay_lambda'] == 0.98
    assert len(data['telemetry']['alpha_stream']) == 3

def test_bayesian_update_and_reset_endpoints():
    # Update with evidence
    res = client.post('/api/v1/bayesian/update', json={
        'timeframe': '1m',
        'evidence': {'high_volatility': 4.0}
    })
    assert res.status_code == 200
    telemetry = res.json()['telemetry']
    assert telemetry['total_updates'] >= 1
    assert telemetry['alpha_stream'][2] > 1.0

    # Reset
    reset_res = client.post('/api/v1/bayesian/reset?timeframe=1m')
    assert reset_res.status_code == 200
    reset_data = reset_res.json()
    assert reset_data['telemetry']['total_updates'] == 0
    assert reset_data['telemetry']['alpha_stream'] == [1.0, 1.0, 1.0]
