import os
import json
import logging
import tempfile
import pytest
from core.engine import BaseEngine, EngineState
from core.event_bus import EventBus, Event, EventPriority
from core.registry import ServiceRegistry, DependencyError
from core.config import ConfigurationManager
from core.logger import setup_logging, get_category_logger, VALID_CATEGORIES
from core.lifecycle import LifecycleManager

# Define typed event subclasses for testing
class NewCandleEvent(Event):
    pass

class OrderFilledEvent(Event):
    pass


# 1. BaseEngine Lifecycle Tests
def test_engine_lifecycle():
    engine = BaseEngine("TestEngine")
    assert engine.state == EngineState.UNINITIALIZED

    engine.initialize()
    assert engine.state == EngineState.INITIALIZED

    engine.load()
    assert engine.state == EngineState.LOADED

    engine.start()
    assert engine.state == EngineState.RUNNING

    engine.pause()
    assert engine.state == EngineState.PAUSED

    engine.resume()
    assert engine.state == EngineState.RUNNING

    engine.stop()
    assert engine.state == EngineState.STOPPED

    engine.dispose()
    assert engine.state == EngineState.DISPOSED


def test_engine_invalid_lifecycle_transitions():
    engine = BaseEngine("TestEngine")
    
    # Can't start before initialize/load
    with pytest.raises(RuntimeError):
        engine.start()

    engine.initialize()
    # Can't start before load
    with pytest.raises(RuntimeError):
        engine.start()


# 2. Event Bus Tests
def test_event_bus_pub_sub():
    bus = EventBus()
    received_events = []

    def callback(event):
        received_events.append(event)

    bus.subscribe(NewCandleEvent, callback)
    
    # Sync publish
    event1 = NewCandleEvent(payload="Sync Bar")
    bus.publish(event1)
    assert len(received_events) == 1
    assert received_events[0] == event1

    # Unsubscribe
    bus.unsubscribe(NewCandleEvent, callback)
    bus.publish(NewCandleEvent(payload="Ignore me"))
    assert len(received_events) == 1


def test_event_bus_priorities_and_queue():
    bus = EventBus()
    received_events = []

    def callback(event):
        received_events.append(event.payload)

    bus.subscribe(OrderFilledEvent, callback)

    # Enqueue in jumbled order
    bus.enqueue(OrderFilledEvent(priority=EventPriority.LOW, payload="Low"))
    bus.enqueue(OrderFilledEvent(priority=EventPriority.HIGH, payload="High"))
    bus.enqueue(OrderFilledEvent(priority=EventPriority.NORMAL, payload="Normal"))

    # Dispatch queued events
    count = bus.dispatch_queue()
    assert count == 3
    # Check that priorities are processed correctly (HIGH -> NORMAL -> LOW)
    assert received_events == ["High", "Normal", "Low"]


def test_subscriber_exception_isolation():
    bus = EventBus()
    received_events = []

    def broken_callback(event):
        raise ValueError("Broken")

    def normal_callback(event):
        received_events.append(event.payload)

    bus.subscribe(NewCandleEvent, broken_callback)
    bus.subscribe(NewCandleEvent, normal_callback)

    # Broken callback shouldn't stop normal callback or raise exception
    bus.publish(NewCandleEvent(payload="Safe"))
    assert received_events == ["Safe"]


def test_event_bus_performance_stress():
    bus = EventBus()
    counter = 0

    def callback(event):
        nonlocal counter
        counter += 1

    bus.subscribe(NewCandleEvent, callback)

    # Publish 10,000 events
    for i in range(10000):
        bus.publish(NewCandleEvent(payload=i))

    assert counter == 10000


# 3. Service Registry Dependency Tests
def test_registry_registration_and_dependencies():
    registry = ServiceRegistry()
    
    engine_a = BaseEngine("EngineA")
    engine_b = BaseEngine("EngineB")
    
    registry.register("engine_a", engine_a)
    # engine_b depends on engine_a
    registry.register("engine_b", engine_b, dependencies=["engine_a"])

    assert registry.get("engine_a") == engine_a
    assert registry.get("engine_b") == engine_b

    order = registry.get_topological_order()
    assert order == ["engine_a", "engine_b"]


def test_registry_circular_dependency():
    registry = ServiceRegistry()
    engine_a = BaseEngine("EngineA")
    engine_b = BaseEngine("EngineB")

    registry.register("engine_a", engine_a, dependencies=["engine_b"])
    registry.register("engine_b", engine_b, dependencies=["engine_a"])

    with pytest.raises(DependencyError) as excinfo:
        registry.get_topological_order()
    assert "Circular dependency" in str(excinfo.value)


def test_registry_missing_dependency():
    registry = ServiceRegistry()
    engine_a = BaseEngine("EngineA")
    registry.register("engine_a", engine_a, dependencies=["engine_nonexistent"])

    with pytest.raises(DependencyError) as excinfo:
        registry.get_topological_order()
    assert "unregistered service" in str(excinfo.value)


# 4. Configuration Manager Tiers Tests
def test_config_manager_hierarchy():
    defaults = {
        "PORT": 8000,
        "DEBUG": False,
        "SECRET_KEY": "default_key"
    }

    # Prepare temp files
    with tempfile.NamedTemporaryFile("w", delete=False) as f_config, \
         tempfile.NamedTemporaryFile("w", delete=False) as f_workspace:
        
        json.dump({"PORT": 9000, "SECRET_KEY": "file_key"}, f_config)
        json.dump({"SECRET_KEY": "workspace_key"}, f_workspace)
        
        config_path = f_config.name
        workspace_path = f_workspace.name

    try:
        # Load Manager
        cfg = ConfigurationManager(defaults=defaults)
        
        # Test environment overrides
        os.environ["DEBUG"] = "true"
        os.environ["PORT"] = "8500"

        cfg.load(config_filepath=config_path, workspace_filepath=workspace_path)

        # Check default fallback
        assert cfg.get("PORT") == 9000  # config file overrides environment var and defaults

        # Check environment override
        assert cfg.get("DEBUG") is True

        # Check workspace override (workspace overrides config file and env)
        assert cfg.get("SECRET_KEY") == "workspace_key"

        # Check runtime override
        cfg.set_runtime_override("SECRET_KEY", "runtime_key")
        assert cfg.get("SECRET_KEY") == "runtime_key"

    finally:
        # Cleanup
        os.remove(config_path)
        os.remove(workspace_path)
        if "DEBUG" in os.environ:
            del os.environ["DEBUG"]
        if "PORT" in os.environ:
            del os.environ["PORT"]


# 5. Logging Categories Tests
def test_logging_categories():
    setup_logging()
    
    # Try all valid categories
    for cat in VALID_CATEGORIES:
        logger = get_category_logger(cat)
        assert logger.name == cat
        logger.info(f"Test message for category {cat}")

    # Invalid category should raise ValueError
    with pytest.raises(ValueError):
        get_category_logger("INVALID_CATEGORY_NAME")


# 6. Lifecycle Manager Orchestration Tests
def test_lifecycle_manager_orchestration():
    registry = ServiceRegistry()
    engine_a = BaseEngine("EngineA")
    engine_b = BaseEngine("EngineB")

    registry.register("engine_a", engine_a)
    registry.register("engine_b", engine_b, dependencies=["engine_a"])

    lifecycle = LifecycleManager(registry)
    
    # Startup sequence should initialize, load, and start in topological order (A -> B)
    lifecycle.startup()
    assert engine_a.state == EngineState.RUNNING
    assert engine_b.state == EngineState.RUNNING

    # Pause sequence
    lifecycle.pause()
    assert engine_a.state == EngineState.PAUSED
    assert engine_b.state == EngineState.PAUSED

    # Resume sequence
    lifecycle.resume()
    assert engine_a.state == EngineState.RUNNING
    assert engine_b.state == EngineState.RUNNING

    # Shutdown sequence should stop and dispose in reverse topological order (B -> A)
    lifecycle.shutdown()
    assert engine_a.state == EngineState.DISPOSED
    assert engine_b.state == EngineState.DISPOSED
