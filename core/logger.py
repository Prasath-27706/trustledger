import logging
import sys
from typing import Set

# Approved logging categories
VALID_CATEGORIES: Set[str] = {
    "CORE",
    "MARKET_DATA",
    "CHART",
    "TRADING",
    "REPLAY",
    "AI",
    "PLUGIN",
    "NETWORK"
}

def setup_logging(level: int = logging.INFO) -> None:
    """Configures the root logging settings with standard formatting."""
    root = logging.getLogger()
    root.setLevel(level)

    # Avoid duplicate handlers if setup is called multiple times
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            '%(asctime)s [%(levelname)s] [%(name)s] %(message)s'
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)

def get_category_logger(category: str) -> logging.Logger:
    """
    Returns a configured Logger instance for the specified structured category.
    Raises ValueError if the category is not approved.
    """
    if category not in VALID_CATEGORIES:
        raise ValueError(f"Logging category '{category}' is invalid. Must be one of: {list(VALID_CATEGORIES)}")
    return logging.getLogger(category)
