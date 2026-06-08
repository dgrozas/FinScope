"""
Realistic mock data generator for demo/development mode.
Generates 6 months of cloud spend data that mimics real-world patterns:
  - Weekly seasonality (lower on weekends)
  - Monthly growth trend (~8% MoM)
  - Random anomaly spikes (2-3 per month)
  - Service-specific cost profiles
  - Realistic tagging with some untagged resources

This is the connector used when USE_MOCK_DATA=true in .env
"""
import logging
import random
from datetime import date, timedelta

import numpy as np

from app.connectors.base import BaseCloudConnector, CostDataPoint
from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Realistic service cost profiles per provider (base daily USD)
AWS_SERVICES = [
    ("EC2", "us-east-1", 420.0),
    ("EC2", "eu-west-1", 280.0),
    ("RDS", "us-east-1", 180.0),
    ("S3", "us-east-1", 45.0),
    ("Lambda", "us-east-1", 22.0),
    ("CloudFront", "global", 35.0),
    ("EKS", "us-east-1", 95.0),
    ("ElastiCache", "us-east-1", 60.0),
    ("Data Transfer", "global", 28.0),
    ("CloudWatch", "us-east-1", 15.0),
    ("Glue", "us-east-1", 40.0),
    ("Athena", "us-east-1", 18.0),
    ("SageMaker", "us-east-1", 120.0),
    ("Redshift", "us-east-1", 85.0),
]

AZURE_SERVICES = [
    ("Virtual Machines", "westeurope", 310.0),
    ("Virtual Machines", "northeurope", 180.0),
    ("SQL Database", "westeurope", 145.0),
    ("Blob Storage", "westeurope", 38.0),
    ("AKS", "westeurope", 75.0),
    ("Functions", "westeurope", 12.0),
    ("App Service", "westeurope", 55.0),
    ("Cosmos DB", "westeurope", 70.0),
    ("Data Transfer", "global", 22.0),
    ("Monitor", "westeurope", 18.0),
    ("Synapse Analytics", "westeurope", 95.0),
    ("Databricks", "westeurope", 110.0),
]

GCP_SERVICES = [
    ("Compute Engine", "europe-west1", 265.0),
    ("Compute Engine", "us-central1", 140.0),
    ("Cloud Storage", "europe-west1", 32.0),
    ("BigQuery", "us", 88.0),
    ("Cloud SQL", "europe-west1", 95.0),
    ("GKE", "europe-west1", 65.0),
    ("Cloud Run", "europe-west1", 18.0),
    ("Vertex AI", "us-central1", 145.0),
    ("Dataflow", "europe-west1", 55.0),
    ("Pub/Sub", "global", 12.0),
    ("Networking", "global", 25.0),
]

# Tag templates — realistic enterprise tagging with ~25% untagged
TAG_TEMPLATES = [
    {"team": "platform", "environment": "production", "cost-center": "CC-001"},
    {"team": "platform", "environment": "staging", "cost-center": "CC-001"},
    {"team": "data", "environment": "production", "cost-center": "CC-002"},
    {"team": "data", "environment": "dev", "cost-center": "CC-002"},
    {"team": "backend", "environment": "production", "cost-center": "CC-003"},
    {"team": "backend", "environment": "staging", "cost-center": "CC-003"},
    {"team": "ml", "environment": "production", "cost-center": "CC-004"},
    {"team": "ml", "environment": "dev", "cost-center": "CC-004"},
    {},  # untagged (25% probability)
    {},  # untagged
]


class MockConnector(BaseCloudConnector):
    """
    Generates realistic synthetic cost data for development and demos.
    Implements the same interface as real connectors — swap with a real
    connector by changing USE_MOCK_DATA=false in .env and providing credentials.
    """

    def __init__(self, provider: str, credentials: dict = None, account_name: str = "demo"):
        super().__init__(credentials or {}, account_name)
        self.provider = provider
        self._rng = random.Random(42)  # fixed seed for reproducibility
        self._np_rng = np.random.default_rng(42)

    async def fetch_costs(self, start_date: date, end_date: date) -> list[CostDataPoint]:
        """Generate realistic daily cost data for the given date range."""
        services = self._get_services()
        results: list[CostDataPoint] = []
        current = start_date
        day_index = 0

        while current <= end_date:
            month_growth = 1 + (0.08 * (day_index / 30))    # ~8% monthly growth
            weekend_factor = 0.65 if current.weekday() >= 5 else 1.0
            anomaly_factor = self._anomaly_factor(current)

            for service, region, base_cost in services:
                # Add noise, growth, weekend dip, and occasional anomaly
                noise = self._np_rng.normal(1.0, 0.12)
                daily_cost = (
                    base_cost
                    * max(noise, 0.1)
                    * month_growth
                    * weekend_factor
                    * anomaly_factor.get((service, region), 1.0)
                )

                if daily_cost < 0.01:
                    continue

                results.append(CostDataPoint(
                    date=current,
                    provider=self.provider,
                    service=service,
                    region=region,
                    amount_usd=round(daily_cost, 4),
                    currency="USD",
                    usage_quantity=round(daily_cost / self._unit_price(service), 2),
                    usage_unit=self._usage_unit(service),
                    tags=self._rng.choice(TAG_TEMPLATES).copy(),
                ))

            current += timedelta(days=1)
            day_index += 1

        self.logger.info(
            "Mock[%s]: generated %d records (%s to %s)",
            self.provider, len(results), start_date, end_date
        )
        return results

    async def validate_credentials(self) -> bool:
        return True  # Mock always validates

    # ── Private helpers ───────────────────────────────────────────────────────

    def _get_services(self):
        return {
            "aws": AWS_SERVICES,
            "azure": AZURE_SERVICES,
            "gcp": GCP_SERVICES,
        }.get(self.provider, AWS_SERVICES)

    def _anomaly_factor(self, d: date) -> dict:
        """
        Inject anomaly spikes: ~2 per month per random service.
        Returns a dict of (service, region) -> multiplier for this day.
        """
        # Use date as seed so the same date always gets the same anomalies
        day_rng = random.Random(d.year * 10000 + d.month * 100 + d.day)
        factors = {}

        # ~8% chance of an anomaly on any given day
        if day_rng.random() < 0.08:
            services = self._get_services()
            target = day_rng.choice(services)
            spike = day_rng.uniform(3.0, 8.0)  # 3x to 8x normal cost
            factors[(target[0], target[1])] = spike

        return factors

    def _unit_price(self, service: str) -> float:
        prices = {
            "EC2": 0.096, "Virtual Machines": 0.085, "Compute Engine": 0.078,
            "RDS": 0.115, "SQL Database": 0.125, "Cloud SQL": 0.105,
            "S3": 0.023, "Blob Storage": 0.018, "Cloud Storage": 0.020,
            "Lambda": 0.0000002, "Functions": 0.0000002, "Cloud Run": 0.00002,
        }
        return prices.get(service, 0.10)

    def _usage_unit(self, service: str) -> str:
        units = {
            "EC2": "Hrs", "Virtual Machines": "Hrs", "Compute Engine": "Hrs",
            "RDS": "Hrs", "SQL Database": "Hrs", "Cloud SQL": "Hrs",
            "S3": "GB-Mo", "Blob Storage": "GB-Mo", "Cloud Storage": "GB-Mo",
            "Lambda": "Requests", "Functions": "Executions",
            "BigQuery": "TB", "Athena": "TB",
        }
        return units.get(service, "Units")


def get_connector(provider: str, credentials: dict = None) -> BaseCloudConnector:
    """
    Factory function — returns mock or real connector based on settings.
    Swap USE_MOCK_DATA=false to use real cloud APIs.
    """
    if settings.use_mock_data:
        return MockConnector(provider=provider, credentials=credentials or {})

    from app.connectors.aws import AWSConnector
    from app.connectors.azure import AzureConnector
    from app.connectors.gcp import GCPConnector

    connectors = {
        "aws": AWSConnector,
        "azure": AzureConnector,
        "gcp": GCPConnector,
    }
    cls = connectors.get(provider)
    if cls is None:
        raise ValueError(f"Unknown provider: {provider}")
    return cls(credentials=credentials or {})
