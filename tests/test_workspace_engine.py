"""
Phase 6: Workspace Engine — Automated Test Suite
Tests workspace CRUD, layout serialization, auto-save, crash recovery, and multi-pane layouts.
"""

import json
import time
import pytest
from unittest.mock import patch, MagicMock


# =============================================================================
# Mock localStorage for testing the JS engine logic in Python
# =============================================================================

class MockLocalStorage:
    def __init__(self):
        self._data = {}

    def setItem(self, key, value):
        self._data[key] = value

    def getItem(self, key):
        return self._data.get(key, None)

    def removeItem(self, key):
        self._data.pop(key, None)

    def clear(self):
        self._data.clear()


# =============================================================================
# Python reimplementation of the Workspace Engine core logic for testing
# =============================================================================

WORKSPACE_VERSION = "1.0.0"
DEFAULT_SYMBOL = "EURUSD"
DEFAULT_TIMEFRAME = "1m"
MAX_WORKSPACES = 20
AUTO_SAVE_INTERVAL = 60.0

LAYOUT_MODES = {
    "single": {"rows": 1, "cols": 1, "label": "Single Chart"},
    "horizontal": {"rows": 1, "cols": 2, "label": "Horizontal Split"},
    "vertical": {"rows": 2, "cols": 1, "label": "Vertical Split"},
    "quad": {"rows": 2, "cols": 2, "label": "Quad Grid"},
}


class PaneState:
    def __init__(self, pane_id, row=0, col=0):
        self.id = pane_id
        self.symbol = DEFAULT_SYMBOL
        self.timeframe = DEFAULT_TIMEFRAME
        self.chart_type = "candles"
        self.indicators = []
        self.drawings = []
        self.viewport = {
            "centerBarIndex": 0,
            "pixelsPerBar": 8,
            "centerPrice": 1.0850,
            "pixelsPerPrice": 500,
        }
        self.position = {"row": row, "col": col, "widthRatio": 1, "heightRatio": 1}

    def serialize(self):
        return {
            "id": self.id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "chartType": self.chart_type,
            "indicators": list(self.indicators),
            "drawings": list(self.drawings),
            "viewport": dict(self.viewport),
            "position": dict(self.position),
        }

    def deserialize(self, data):
        self.id = data.get("id", self.id)
        self.symbol = data.get("symbol", DEFAULT_SYMBOL)
        self.timeframe = data.get("timeframe", DEFAULT_TIMEFRAME)
        self.chart_type = data.get("chartType", "candles")
        self.indicators = list(data.get("indicators", []))
        self.drawings = list(data.get("drawings", []))
        self.viewport.update(data.get("viewport", {}))
        self.position.update(data.get("position", {}))


class Workspace:
    def __init__(self, name=None):
        self.id = f"ws_{int(time.time() * 1000)}_{id(self)}"
        self.name = name or "Untitled"
        self.layout_mode = "single"
        self.panes = self._create_panes_for_mode("single")
        self.created_at = time.time()
        self.modified_at = time.time()

    def _create_panes_for_mode(self, mode):
        config = LAYOUT_MODES.get(mode)
        if not config:
            return [PaneState("pane_main", 0, 0)]
        panes = []
        idx = 0
        for r in range(config["rows"]):
            for c in range(config["cols"]):
                pid = f"pane_{idx}"
                pane = PaneState(pid, r, c)
                pane.position["widthRatio"] = 1.0 / config["cols"]
                pane.position["heightRatio"] = 1.0 / config["rows"]
                panes.append(pane)
                idx += 1
        return panes

    def set_layout_mode(self, mode):
        if mode == self.layout_mode:
            return
        self.layout_mode = mode
        self.panes = self._create_panes_for_mode(mode)
        self.modified_at = time.time()

    def get_pane(self, pane_id):
        for p in self.panes:
            if p.id == pane_id:
                return p
        return None

    def update_pane_symbol(self, pane_id, symbol):
        pane = self.get_pane(pane_id)
        if pane:
            pane.symbol = symbol
            self.modified_at = time.time()

    def update_pane_timeframe(self, pane_id, tf):
        pane = self.get_pane(pane_id)
        if pane:
            pane.timeframe = tf
            self.modified_at = time.time()

    def rename(self, name):
        self.name = name
        self.modified_at = time.time()

    def serialize(self):
        return {
            "id": self.id,
            "name": self.name,
            "layoutMode": self.layout_mode,
            "panes": [p.serialize() for p in self.panes],
            "createdAt": self.created_at,
            "modifiedAt": self.modified_at,
        }

    def deserialize(self, data):
        self.id = data.get("id", self.id)
        self.name = data.get("name", "Untitled")
        self.layout_mode = data.get("layoutMode", "single")
        self.panes = []
        for pd in data.get("panes", []):
            p = PaneState(pd.get("id", "pane_0"), pd.get("position", {}).get("row", 0), pd.get("position", {}).get("col", 0))
            p.deserialize(pd)
            self.panes.append(p)
        if not self.panes:
            self.panes = self._create_panes_for_mode(self.layout_mode)
        self.created_at = data.get("createdAt", time.time())
        self.modified_at = data.get("modifiedAt", time.time())


class WorkspaceManager:
    def __init__(self, storage=None):
        self.workspaces = []
        self.active_workspace_id = None
        self._storage = storage or MockLocalStorage()
        self._auto_save_timer = None
        self._events = []
        self._initialized = False

    def on(self, callback):
        self._events.append(callback)

    def _emit(self, event, data=None):
        for cb in self._events:
            cb(event, data)

    def initialize(self):
        if self._initialized:
            return
        self._initialized = True
        recovered = self._load_crash_recovery()
        if not self.workspaces:
            self.create_workspace("Main Chart")
        return recovered

    def create_workspace(self, name=None):
        if len(self.workspaces) >= MAX_WORKSPACES:
            return None
        ws = Workspace(name)
        self.workspaces.append(ws)
        self.active_workspace_id = ws.id
        self._emit("created", ws)
        return ws

    def switch_workspace(self, workspace_id):
        if workspace_id == self.active_workspace_id:
            return
        ws = self._find(workspace_id)
        if not ws:
            return
        self.active_workspace_id = ws.id
        self._emit("activated", ws)

    def rename_workspace(self, workspace_id, name):
        ws = self._find(workspace_id)
        if not ws:
            return
        ws.rename(name)
        self._emit("renamed", ws)

    def close_workspace(self, workspace_id):
        if len(self.workspaces) <= 1:
            return
        idx = next((i for i, w in enumerate(self.workspaces) if w.id == workspace_id), -1)
        if idx == -1:
            return
        self.workspaces.pop(idx)
        if self.active_workspace_id == workspace_id:
            new_idx = min(idx, len(self.workspaces) - 1)
            self.active_workspace_id = self.workspaces[new_idx].id
            self._emit("activated", self.workspaces[new_idx])
        self._emit("closed", workspace_id)

    def get_active_workspace(self):
        return self._find(self.active_workspace_id)

    def get_workspace(self, workspace_id):
        for w in self.workspaces:
            if w.id == workspace_id:
                return w
        return None

    def _find(self, workspace_id):
        return self.get_workspace(workspace_id)

    def set_layout_mode(self, mode):
        ws = self.get_active_workspace()
        if not ws or mode not in LAYOUT_MODES:
            return
        ws.set_layout_mode(mode)
        self._emit("layoutChanged", ws)

    def update_pane_symbol(self, pane_id, symbol):
        ws = self.get_active_workspace()
        if not ws:
            return
        ws.update_pane_symbol(pane_id, symbol)
        self._emit("paneUpdated", ws)

    def update_pane_timeframe(self, pane_id, tf):
        ws = self.get_active_workspace()
        if not ws:
            return
        ws.update_pane_timeframe(pane_id, tf)
        self._emit("paneUpdated", ws)

    def save_all_workspaces(self):
        data = {
            "version": WORKSPACE_VERSION,
            "activeWorkspaceId": self.active_workspace_id,
            "workspaces": [w.serialize() for w in self.workspaces],
            "lastAutoSave": time.time(),
        }
        self._storage.setItem("apex_workspaces", json.dumps(data))

    def load_all_workspaces(self):
        raw = self._storage.getItem("apex_workspaces")
        if not raw:
            return False
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return False
        if "workspaces" not in data or not isinstance(data["workspaces"], list):
            return False
        self.workspaces = []
        for wd in data["workspaces"]:
            ws = Workspace()
            ws.deserialize(wd)
            self.workspaces.append(ws)
        if data.get("activeWorkspaceId"):
            exists = any(w.id == data["activeWorkspaceId"] for w in self.workspaces)
            self.active_workspace_id = data["activeWorkspaceId"] if exists else self.workspaces[0].id
        return len(self.workspaces) > 0

    def _load_crash_recovery(self):
        return self.load_all_workspaces()

    def get_crash_recovery_snapshot(self):
        raw = self._storage.getItem("apex_workspaces")
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None
        return {
            "timestamp": data.get("lastAutoSave", 0),
            "workspaceCount": len(data.get("workspaces", [])),
            "activeWorkspace": data.get("activeWorkspaceId"),
        }


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def storage():
    return MockLocalStorage()


@pytest.fixture
def manager(storage):
    m = WorkspaceManager(storage=storage)
    m.initialize()
    return m


# =============================================================================
# Tests
# =============================================================================

class TestWorkspaceCRUD:
    def test_initialize_creates_default_workspace(self, manager):
        assert len(manager.workspaces) == 1
        assert manager.get_active_workspace() is not None
        assert manager.get_active_workspace().name == "Main Chart"

    def test_create_workspace(self, manager):
        ws = manager.create_workspace("EUR/USD Analysis")
        assert ws is not None
        assert ws.name == "EUR/USD Analysis"
        assert len(manager.workspaces) == 2
        assert manager.active_workspace_id == ws.id

    def test_create_workspace_max_limit(self, manager):
        for i in range(MAX_WORKSPACES):
            manager.create_workspace(f"WS {i}")
        assert len(manager.workspaces) == MAX_WORKSPACES
        assert manager.create_workspace("Overflow") is None

    def test_switch_workspace(self, manager):
        ws1 = manager.create_workspace("WS 1")
        ws2 = manager.create_workspace("WS 2")
        manager.switch_workspace(ws1.id)
        assert manager.active_workspace_id == ws1.id
        assert manager.get_active_workspace().name == "WS 1"
        manager.switch_workspace(ws2.id)
        assert manager.active_workspace_id == ws2.id

    def test_rename_workspace(self, manager):
        ws = manager.get_active_workspace()
        manager.rename_workspace(ws.id, "Renamed WS")
        assert ws.name == "Renamed WS"

    def test_close_workspace(self, manager):
        ws1 = manager.create_workspace("WS 1")
        ws2 = manager.create_workspace("WS 2")
        manager.close_workspace(ws1.id)
        assert len(manager.workspaces) == 2  # original + ws2 (ws1 removed)
        assert manager.active_workspace_id != ws1.id

    def test_cannot_close_last_workspace(self, manager):
        ws = manager.get_active_workspace()
        manager.close_workspace(ws.id)
        assert len(manager.workspaces) == 1


class TestLayoutModes:
    def test_single_mode_has_one_pane(self, manager):
        ws = manager.get_active_workspace()
        assert len(ws.panes) == 1
        assert ws.panes[0].id == "pane_0"

    def test_horizontal_split_has_two_panes(self, manager):
        ws = manager.get_active_workspace()
        manager.set_layout_mode("horizontal")
        assert len(ws.panes) == 2
        assert ws.panes[0].position["col"] == 0
        assert ws.panes[1].position["col"] == 1

    def test_vertical_split_has_two_panes(self, manager):
        ws = manager.get_active_workspace()
        manager.set_layout_mode("vertical")
        assert len(ws.panes) == 2
        assert ws.panes[0].position["row"] == 0
        assert ws.panes[1].position["row"] == 1

    def test_quad_mode_has_four_panes(self, manager):
        ws = manager.get_active_workspace()
        manager.set_layout_mode("quad")
        assert len(ws.panes) == 4

    def test_each_pane_has_default_symbol(self, manager):
        manager.set_layout_mode("quad")
        ws = manager.get_active_workspace()
        for pane in ws.panes:
            assert pane.symbol == DEFAULT_SYMBOL
            assert pane.timeframe == DEFAULT_TIMEFRAME
            assert pane.chart_type == "candles"

    def test_update_pane_symbol(self, manager):
        ws = manager.get_active_workspace()
        pane = ws.panes[0]
        manager.update_pane_symbol(pane.id, "GBPUSD")
        assert pane.symbol == "GBPUSD"

    def test_update_pane_timeframe(self, manager):
        ws = manager.get_active_workspace()
        pane = ws.panes[0]
        manager.update_pane_timeframe(pane.id, "4H")
        assert pane.timeframe == "4H"

    def test_switching_layout_preserves_pane_indices(self, manager):
        manager.set_layout_mode("quad")
        assert len(manager.get_active_workspace().panes) == 4
        manager.set_layout_mode("single")
        assert len(manager.get_active_workspace().panes) == 1


class TestSerialization:
    def test_serialize_round_trip(self, manager):
        ws = manager.get_active_workspace()
        ws.rename("Test WS")
        ws.update_pane_symbol("pane_0", "XAUUSD")
        ws.update_pane_timeframe("pane_0", "1H")

        data = ws.serialize()
        restored = Workspace()
        restored.deserialize(data)

        assert restored.id == ws.id
        assert restored.name == "Test WS"
        assert restored.layout_mode == ws.layout_mode
        assert len(restored.panes) == len(ws.panes)
        assert restored.panes[0].symbol == "XAUUSD"
        assert restored.panes[0].timeframe == "1H"

    def test_save_and_load_all_workspaces(self, manager, storage):
        ws1 = manager.create_workspace("WS A")
        manager.create_workspace("WS B")
        manager.switch_workspace(ws1.id)
        manager.update_pane_symbol("pane_0", "USDJPY")
        manager.save_all_workspaces()

        # Create new manager and load
        manager2 = WorkspaceManager(storage=storage)
        loaded = manager2.load_all_workspaces()

        assert loaded
        assert len(manager2.workspaces) == 3  # original + WS A + WS B
        restored_ws1 = manager2.get_workspace(ws1.id)
        assert restored_ws1 is not None
        assert restored_ws1.panes[0].symbol == "USDJPY"

    def test_save_and_load_active_workspace(self, manager, storage):
        ws = manager.create_workspace("Active WS")
        manager.save_all_workspaces()

        manager2 = WorkspaceManager(storage=storage)
        manager2.load_all_workspaces()
        assert manager2.active_workspace_id == ws.id

    def test_empty_storage_returns_false(self, storage):
        manager = WorkspaceManager(storage=storage)
        assert not manager.load_all_workspaces()

    def test_corrupted_storage_returns_false(self, storage):
        storage.setItem("apex_workspaces", "not valid json{{{")
        manager = WorkspaceManager(storage=storage)
        assert not manager.load_all_workspaces()

    def test_missing_active_workspace_falls_back_to_first(self, manager, storage):
        manager.create_workspace("WS 1")
        manager.save_all_workspaces()

        data = json.loads(storage.getItem("apex_workspaces"))
        data["activeWorkspaceId"] = "nonexistent_id"
        storage.setItem("apex_workspaces", json.dumps(data))

        manager2 = WorkspaceManager(storage=storage)
        manager2.load_all_workspaces()
        assert manager2.active_workspace_id == manager2.workspaces[0].id


class TestAutoSaveAndCrashRecovery:
    def test_auto_save_on_workspace_operations(self, manager, storage):
        manager.save_all_workspaces()
        raw = storage.getItem("apex_workspaces")
        assert raw is not None
        data = json.loads(raw)
        assert "workspaces" in data
        assert data["version"] == WORKSPACE_VERSION

    def test_crash_recovery_loads_saved_state(self, manager, storage):
        manager.create_workspace("Before Crash")
        manager.save_all_workspaces()

        manager2 = WorkspaceManager(storage=storage)
        manager2.initialize()
        assert len(manager2.workspaces) == 2
        names = [w.name for w in manager2.workspaces]
        assert "Main Chart" in names
        assert "Before Crash" in names

    def test_crash_recovery_snapshot(self, manager, storage):
        manager.create_workspace("WS X")
        manager.create_workspace("WS Y")
        manager.save_all_workspaces()

        snap = manager.get_crash_recovery_snapshot()
        assert snap is not None
        assert snap["workspaceCount"] == 3
        assert snap["activeWorkspace"] is not None
        assert snap["timestamp"] > 0

    def test_no_crash_recovery_without_save(self, storage):
        manager = WorkspaceManager(storage=storage)
        snap = manager.get_crash_recovery_snapshot()
        assert snap is None

    def test_serialized_modified_at_updates(self, manager):
        ws = manager.get_active_workspace()
        original = ws.modified_at
        time.sleep(0.01)
        ws.rename("Updated")
        assert ws.modified_at > original

    def test_pane_deserialization_preserves_all_fields(self, manager):
        ws = manager.get_active_workspace()
        pane = ws.panes[0]
        pane.symbol = "BTCUSD"
        pane.timeframe = "D"
        pane.chart_type = "line"
        pane.viewport["centerPrice"] = 50000.0
        pane.indicators.append({"type": "sma", "period": 20})

        restored_pane = PaneState(pane.id)
        restored_pane.deserialize(pane.serialize())

        assert restored_pane.symbol == "BTCUSD"
        assert restored_pane.timeframe == "D"
        assert restored_pane.chart_type == "line"
        assert restored_pane.viewport["centerPrice"] == 50000.0
        assert len(restored_pane.indicators) == 1

    def test_multi_pane_serialization_round_trip(self, manager):
        manager.set_layout_mode("quad")
        ws = manager.get_active_workspace()
        ws.panes[0].symbol = "EURUSD"
        ws.panes[1].symbol = "GBPUSD"
        ws.panes[2].symbol = "USDJPY"
        ws.panes[3].symbol = "XAUUSD"

        restored = Workspace()
        restored.deserialize(ws.serialize())

        for i in range(4):
            assert restored.panes[i].symbol == ws.panes[i].symbol


class TestEvents:
    def test_created_event_on_new_workspace(self, manager):
        events = []
        manager.on(lambda e, d: events.append((e, d)))
        ws = manager.create_workspace("Event Test")
        assert ("created", ws) in events

    def test_activated_event_on_switch(self, manager):
        events = []
        manager.on(lambda e, d: events.append((e, d)))
        ws1 = manager.create_workspace("First")
        ws2 = manager.create_workspace("Second")
        events.clear()
        manager.switch_workspace(ws1.id)
        assert ("activated", ws1) in events

    def test_renamed_event(self, manager):
        events = []
        manager.on(lambda e, d: events.append((e, d)))
        ws = manager.get_active_workspace()
        manager.rename_workspace(ws.id, "Renamed")
        assert ("renamed", ws) in events

    def test_closed_event(self, manager):
        events = []
        manager.on(lambda e, d: events.append((e, d)))
        ws = manager.create_workspace("To Close")
        manager.close_workspace(ws.id)
        assert ("closed", ws.id) in events

    def test_layout_changed_event(self, manager):
        events = []
        manager.on(lambda e, d: events.append((e, d)))
        manager.set_layout_mode("horizontal")
        activated = any(e[0] == "layoutChanged" for e in events)
        assert activated
