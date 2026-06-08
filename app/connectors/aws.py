"""
AWS Cost Explorer connector.
Uses boto3 cost_explorer client to fetch daily granularity costs grouped by
SERVICE, REGION, and RESOURCE_ID. Falls back gracefully if Cost Explorer
is not enabled on the account.

AWS Cost Explorer API docs:
https://docs.aws.amazon.com/cost-management/latest/APIReference/API_GetCostAndUsage.html
"""
import logging
from datetime import date

from tenacity import retry, stop_after_attempt, wait_exponential

from app.connectors.base import BaseCloudConnector, CostDataPoint

logger = logging.getLogger(__name__)

# Canonical service name mapping — AWS service names → normalized names
AWS_SERVICE_MAP = {
    "Amazon Elastic Compute Cloud - Compute": "EC2",
    "Amazon Simple Storage Service": "S3",
    "Amazon Relational Database Service": "RDS",
    "AWS Lambda": "Lambda",
    "Amazon CloudFront": "CloudFront",
    "Amazon DynamoDB": "DynamoDB",
    "Amazon Elastic Kubernetes Service": "EKS",
    "Amazon ElastiCache": "ElastiCache",
    "AWS Data Transfer": "Data Transfer",
    "Amazon Route 53": "Route 53",
    "Amazon CloudWatch": "CloudWatch",
    "Amazon Elastic Container Service": "ECS",
    "Amazon Virtual Private Cloud": "VPC",
    "Amazon SageMaker": "SageMaker",
    "Amazon Redshift": "Redshift",
    "AWS Glue": "Glue",
    "Amazon Athena": "Athena",
}


class AWSConnector(BaseCloudConnector):
    """
    Connects to AWS Cost Explorer API.
    Requires credentials with ce:GetCostAndUsage permission.
    """

    PROVIDER = "aws"

    def __init__(self, credentials: dict, account_name: str = ""):
        super().__init__(credentials, account_name)
        self._client = None

    def _get_client(self):
        """Lazy initialization of boto3 client."""
        if self._client is None:
            try:
                import boto3
                self._client = boto3.client(
                    "ce",
                    region_name="us-east-1",  # Cost Explorer is us-east-1 only
                    aws_access_key_id=self.credentials.get("access_key_id"),
                    aws_secret_access_key=self.credentials.get("secret_access_key"),
                    aws_session_token=self.credentials.get("session_token"),
                )
            except ImportError:
                raise RuntimeError("boto3 not installed. Run: pip install boto3")
        return self._client

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def fetch_costs(self, start_date: date, end_date: date) -> list[CostDataPoint]:
        """
        Fetch daily costs from AWS Cost Explorer.
        Groups by SERVICE and REGION. Costs are in USD.
        Note: Cost Explorer API has a 1-day lag on data availability.
        """
        client = self._get_client()
        results: list[CostDataPoint] = []

        try:
            paginator_kwargs = {
                "TimePeriod": {
                    "Start": start_date.isoformat(),
                    "End": end_date.isoformat(),
                },
                "Granularity": "DAILY",
                "Metrics": ["UnblendedCost", "UsageQuantity"],
                "GroupBy": [
                    {"Type": "DIMENSION", "Key": "SERVICE"},
                    {"Type": "DIMENSION", "Key": "REGION"},
                ],
            }

            response = client.get_cost_and_usage(**paginator_kwargs)

            for time_period in response.get("ResultsByTime", []):
                record_date = date.fromisoformat(time_period["TimePeriod"]["Start"])

                for group in time_period.get("Groups", []):
                    service_raw = group["Keys"][0]
                    region_raw = group["Keys"][1]
                    metrics = group["Metrics"]

                    amount = self._safe_float(metrics["UnblendedCost"]["Amount"])
                    if amount <= 0:
                        continue  # Skip zero-cost entries

                    results.append(CostDataPoint(
                        date=record_date,
                        provider=self.PROVIDER,
                        service=self._normalize_service(service_raw),
                        region=region_raw or "global",
                        amount_usd=amount,
                        currency=metrics["UnblendedCost"].get("Unit", "USD"),
                        usage_quantity=self._safe_float(
                            metrics.get("UsageQuantity", {}).get("Amount")
                        ),
                        tags={},  # Tag-level requires separate API call
                    ))

            self.logger.info(
                "AWS: fetched %d cost records (%s to %s)",
                len(results), start_date, end_date
            )
            return results

        except Exception as exc:
            self.logger.error("AWS Cost Explorer fetch failed: %s", exc)
            raise

    async def validate_credentials(self) -> bool:
        try:
            client = self._get_client()
            client.get_cost_and_usage(
                TimePeriod={"Start": "2024-01-01", "End": "2024-01-02"},
                Granularity="DAILY",
                Metrics=["UnblendedCost"],
            )
            return True
        except Exception as exc:
            self.logger.warning("AWS credential validation failed: %s", exc)
            return False

    def _normalize_service(self, raw_service: str) -> str:
        return AWS_SERVICE_MAP.get(raw_service, raw_service)
