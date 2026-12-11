"""
Unit tests for on-demand MT5 bridge toggle and status endpoints.
Verifies RAM protection and clean subprocess orchestration.
"""
import os
import unittest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from api.main import app, MT5_ENABLED_FLAG_PATH


class TestMT5Switch(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.test_flag = MT5_ENABLED_FLAG_PATH + ".test"

    @patch("api.main.subprocess.run")
    def test_mt5_status_endpoint(self, mock_subproc):
        mock_proc = MagicMock()
        mock_proc.stdout = "inactive\n"
        mock_subproc.return_value = mock_proc

        res = self.client.get("/api/v1/system/mt5/status")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")
        self.assertIn("enabled", data)
        self.assertIn("active", data)
        self.assertIn("service_state", data)
        self.assertIn("port_responsive", data)
        self.assertFalse(data["active"])

    @patch("api.main.subprocess.run")
    @patch("api.main.MT5_ENABLED_FLAG_PATH")
    def test_mt5_toggle_enable_and_disable(self, mock_flag_path, mock_subproc):
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            flag_file = os.path.join(tmpdir, ".mt5_enabled")
            mock_flag_path.__str__.return_value = flag_file
            
            with patch("api.main.MT5_ENABLED_FLAG_PATH", flag_file):
                mock_proc = MagicMock()
                mock_proc.stdout = "active\n"
                mock_subproc.return_value = mock_proc

                # 1. Enable MT5
                res_enable = self.client.post("/api/v1/system/mt5/toggle", json={"enable": True})
                self.assertEqual(res_enable.status_code, 200)
                self.assertTrue(os.path.exists(flag_file))
                
                # Verify systemctl start was requested
                mock_subproc.assert_any_call(["systemctl", "--user", "start", "trustledger-bridge.service"], check=False, timeout=5.0)

                # 2. Disable MT5
                mock_proc.stdout = "inactive\n"
                res_disable = self.client.post("/api/v1/system/mt5/toggle", json={"enable": False})
                self.assertEqual(res_disable.status_code, 200)
                self.assertFalse(os.path.exists(flag_file))

                # Verify systemctl stop and cleanup were requested
                mock_subproc.assert_any_call(["systemctl", "--user", "stop", "trustledger-bridge.service"], check=False, timeout=5.0)
                mock_subproc.assert_any_call(["pkill", "-9", "Xvfb"], check=False, timeout=2.0)
                mock_subproc.assert_any_call(["wineserver", "-k"], check=False, timeout=2.0)


if __name__ == "__main__":
    unittest.main()

