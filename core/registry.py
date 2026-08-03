from typing import Dict, Any, List

class DependencyError(Exception):
    """Raised when service dependency resolution fails or circular references exist."""
    pass

class ServiceRegistry:
    """
    Registry for service and engine instances with dependency graph verification
    and cycle detection.
    """
    def __init__(self) -> None:
        self._services: Dict[str, Any] = {}
        self._dependencies: Dict[str, List[str]] = {}

    def register(self, name: str, instance: Any, dependencies: List[str] = None) -> None:
        """Register a service instance with an optional list of dependency names."""
        self._services[name] = instance
        self._dependencies[name] = dependencies or []

    def get(self, name: str) -> Any:
        """Retrieve a registered service instance."""
        if name not in self._services:
            raise DependencyError(f"Service '{name}' is not registered.")
        return self._services[name]

    def verify_dependencies(self) -> None:
        """
        Validates the dependency graph.
        Raises DependencyError if any dependencies are missing or circular.
        """
        # 1. Check for missing dependencies
        for name, deps in self._dependencies.items():
            for dep in deps:
                if dep not in self._services:
                    raise DependencyError(f"Service '{name}' depends on unregistered service '{dep}'.")

        # 2. Cycle detection using 3-color Depth First Search (DFS)
        # States: 0 = unvisited, 1 = visiting, 2 = visited
        visited: Dict[str, int] = {name: 0 for name in self._services}

        def dfs(node: str) -> None:
            visited[node] = 1  # Mark as visiting
            for dep in self._dependencies[node]:
                if visited[dep] == 1:
                    raise DependencyError(f"Circular dependency detected: '{node}' <-> '{dep}'.")
                elif visited[dep] == 0:
                    dfs(dep)
            visited[node] = 2  # Mark as fully visited

        for name in self._services:
            if visited[name] == 0:
                dfs(name)

    def get_topological_order(self) -> List[str]:
        """
        Returns registered services sorted topologically (dependencies before dependents).
        """
        self.verify_dependencies()
        visited: Dict[str, int] = {name: 0 for name in self._services}
        order: List[str] = []

        def dfs(node: str) -> None:
            visited[node] = 1
            for dep in self._dependencies[node]:
                if visited[dep] == 0:
                    dfs(dep)
            visited[node] = 2
            order.append(node)

        for name in self._services:
            if visited[name] == 0:
                dfs(name)

        return order
