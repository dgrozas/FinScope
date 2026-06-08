"""
Abstract base connector that all cloud providers implement.
Defines the normalized data contract: every connector returns CostDataPoint objects
regardless of the source cloud, hiding provider-specific quirks behind a clean interface.
"""
import abc
import logging
from dataclasses import dataclass, field
from datetime import date

logger = logging.getLogger(__name__)


@dataclass
class CostDataPoint:
    """
    Unified cost record — the normalized output of every cloud connector.
    All amounts are in USD. Tags are normalized to lowercase keys.
    """
    date: date
    provider: str          # "aws" | "azure" | "gcp"
    service: str           # normalized service name
    region: str            # normalized region identifier
    amount_usd: float
    currency: str = "USD"
    amount_original: float | None = None
    resource_id: str | None = None
    usage_quantity: float | None = None
    usage_unit: str | None = None
    tags: dict = field(default_factory=dict)


class BaseCloudConnector(abc.ABC):
    """
    Contract every cloud connector must satisfy.
    Subclasses implement _fetch_raw and normalize() to handle provider specifics.
    """

    def __init__(self, credentials: dict, account_name: str = ""):
        self.credentials = credentials
        self.account_name = account_name
        self.logger = logging.getLogger(self.__class__.__name__)

    @abc.abstractmethod
    async def fetch_costs(
        self, start_date: date, end_date: date
    ) -> list[CostDataPoint]:
        """
        Fetch and normalize daily cost records for the given date range.
        Must be idempotent — calling twice returns the same data.
        """
        ...

    @abc.abstractmethod
    async def validate_credentials(self) -> bool:
        """Check that credentials are valid and the account is accessible."""
        ...

    def _normalize_tags(self, raw_tags: dict) -> dict:
        """Lowercase all tag keys for consistent querying."""
        return {k.lower(): v for k, v in (raw_tags or {}).items()}

    def _safe_float(self, value) -> float:
        """Parse float safely, returning 0.0 on failure."""
        try:
            return float(value or 0)
        except (ValueError, TypeError):
            return 0.0
