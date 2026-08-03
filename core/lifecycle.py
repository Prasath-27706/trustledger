from .engine import BaseEngine
from .registry import ServiceRegistry

class LifecycleManager:
    """
    Manages the lifecycle execution of registered BaseEngine instances
    in topological dependency order.
    """
    def __init__(self, registry: ServiceRegistry) -> None:
        self.registry = registry

    def startup(self) -> None:
        """
        Orchestrates startup of all registered engines in topological order
        (dependencies before dependents).
        """
        order = self.registry.get_topological_order()
        for name in order:
            service = self.registry.get(name)
            if isinstance(service, BaseEngine):
                service.initialize()
                service.load()
                service.start()

    def shutdown(self) -> None:
        """
        Orchestrates shutdown of all registered engines in reverse topological order
        (dependents before dependencies).
        """
        order = self.registry.get_topological_order()
        for name in reversed(order):
            service = self.registry.get(name)
            if isinstance(service, BaseEngine):
                service.stop()
                service.dispose()

    def pause(self) -> None:
        """Pauses all currently running engines in topological order."""
        order = self.registry.get_topological_order()
        for name in order:
            service = self.registry.get(name)
            if isinstance(service, BaseEngine):
                service.pause()

    def resume(self) -> None:
        """Resumes all paused engines in topological order."""
        order = self.registry.get_topological_order()
        for name in order:
            service = self.registry.get(name)
            if isinstance(service, BaseEngine):
                service.resume()
