import os
import json
from typing import Dict, Any, Optional

class ConfigurationManager:
    """
    Manages a multi-tier configuration hierarchy:
    1. Runtime Overrides (Highest priority)
    2. Workspace Overrides
    3. Configuration Files
    4. Environment Variables
    5. Default Settings (Lowest priority)
    """
    def __init__(self, defaults: Optional[Dict[str, Any]] = None) -> None:
        self.defaults = defaults or {}
        self.env_overrides: Dict[str, Any] = {}
        self.file_overrides: Dict[str, Any] = {}
        self.workspace_overrides: Dict[str, Any] = {}
        self.runtime_overrides: Dict[str, Any] = {}

    def load(self, config_filepath: Optional[str] = None, workspace_filepath: Optional[str] = None) -> None:
        """
        Loads configuration tiers from environment variables, settings files,
        and workspace files.
        """
        # 1. Load from environment variables (overriding keys present in defaults)
        for key in self.defaults.keys():
            env_val = os.getenv(key)
            if env_val is not None:
                self.env_overrides[key] = self._parse_val(env_val, type(self.defaults[key]))

        # 2. Load from Configuration File
        if config_filepath and os.path.exists(config_filepath):
            try:
                with open(config_filepath, "r") as f:
                    self.file_overrides = json.load(f)
            except Exception as e:
                import logging
                logging.getLogger("CORE.CONFIG").warning(f"Failed to load config file: {e}")

        # 3. Load from Workspace Overrides
        if workspace_filepath and os.path.exists(workspace_filepath):
            try:
                with open(workspace_filepath, "r") as f:
                    self.workspace_overrides = json.load(f)
            except Exception as e:
                import logging
                logging.getLogger("CORE.CONFIG").warning(f"Failed to load workspace overrides: {e}")

    def set_runtime_override(self, key: str, value: Any) -> None:
        """Set a dynamic runtime configuration override."""
        self.runtime_overrides[key] = value

    def get(self, key: str) -> Any:
        """Retrieve config value based on the priority hierarchy."""
        if key in self.runtime_overrides:
            return self.runtime_overrides[key]
        if key in self.workspace_overrides:
            return self.workspace_overrides[key]
        if key in self.file_overrides:
            return self.file_overrides[key]
        if key in self.env_overrides:
            return self.env_overrides[key]
        if key in self.defaults:
            return self.defaults[key]
        raise KeyError(f"Configuration key '{key}' is not defined.")

    def _parse_val(self, val: str, target_type: type) -> Any:
        """Helper to cast environment variables strings into target default types."""
        if target_type is bool:
            return val.lower() in ("true", "1", "yes")
        try:
            return target_type(val)
        except Exception:
            return val
