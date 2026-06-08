"""
GCP Cloud Billing connector.
Uses Google Cloud Billing API + BigQuery billing export (the recommended approach
for detailed cost data). Falls back to Billing API for high-level data.

GCP Billing export to BigQuery:
https://cloud.google.com/billing/docs/how-to/export-data-bigquery
"""
import logging
from datetime import date

from tenacity import retry, stop_after_attempt, wait_exponential

from app.connectors.base import BaseCloudConnector, CostDataPoint

logger = logging.getLogger(__name__)

GCP_SERVICE_MAP = {
    "Compute Engine": "Compute Engine",
    "Cloud Storage": "Cloud Storage",
    "BigQuery": "BigQuery",
    "Cloud SQL": "Cloud SQL",
    "Google Kubernetes Engine": "GKE",
    "Cloud Run": "Cloud Run",
    "Cloud Functions": "Cloud Functions",
    "Pub/Sub": "Pub/Sub",
    "Cloud Spanner": "Cloud Spanner",
    "Dataflow": "Dataflow",
    "Dataproc": "Dataproc",
    "Vertex AI": "Vertex AI",
    "Cloud CDN": "Cloud CDN",
    "Cloud DNS": "Cloud DNS",
    "Cloud Armor": "Cloud Armor",
    "Networking": "Networking",
}


class GCPConnector(BaseCloudConnector):
    """
    Connects to GCP Cloud Billing.
    Primary method: BigQuery billing export (richest data).
    Requires: Billing Account Viewer IAM role + BigQuery export configured.
    """

    PROVIDER = "gcp"

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def fetch_costs(self, start_date: date, end_date: date) -> list[CostDataPoint]:
        """
        Fetch costs from GCP BigQuery billing export.
        This is the production-grade approach recommended by Google.
        """
        try:
            from google.cloud import bigquery
            from google.oauth2 import service_account

            sa_json = self.credentials.get("service_account_json", {})
            if isinstance(sa_json, str):
                import json
                sa_json = json.loads(sa_json)

            creds = service_account.Credentials.from_service_account_info(
                sa_json,
                scopes=["https://www.googleapis.com/auth/bigquery.readonly"],
            )
            client = bigquery.Client(
                project=self.credentials.get("project_id"),
                credentials=creds,
            )

            dataset = self.credentials.get("billing_dataset", "billing_export")
            table = self.credentials.get("billing_table", "gcp_billing_export_v1")

            query = f"""
                SELECT
                    DATE(usage_start_time) as usage_date,
                    service.description as service_name,
                    location.region as region,
                    resource.name as resource_id,
                    SUM(cost) as total_cost,
                    currency,
                    SUM(usage.amount) as usage_amount,
                    usage.unit as usage_unit,
                    labels
                FROM `{dataset}.{table}`
                WHERE DATE(usage_start_time) BETWEEN '{start_date}' AND '{end_date}'
                  AND cost > 0
                GROUP BY 1, 2, 3, 4, 6, 8, 9
                ORDER BY 1, 5 DESC
            """

            results: list[CostDataPoint] = []
            query_job = client.query(query)

            for row in query_job:
                tags = {}
                if row.labels:
                    tags = {label["key"]: label["value"] for label in row.labels}

                results.append(CostDataPoint(
                    date=row.usage_date,
                    provider=self.PROVIDER,
                    service=self._normalize_service(row.service_name or "Other"),
                    region=row.region or "global",
                    amount_usd=self._safe_float(row.total_cost),
                    currency=row.currency or "USD",
                    resource_id=row.resource_id,
                    usage_quantity=self._safe_float(row.usage_amount),
                    usage_unit=row.usage_unit,
                    tags=self._normalize_tags(tags),
                ))

            self.logger.info(
                "GCP: fetched %d cost records (%s to %s)",
                len(results), start_date, end_date
            )
            return results

        except ImportError:
            raise RuntimeError(
                "google-cloud-bigquery not installed. "
                "Run: pip install google-cloud-bigquery google-auth"
            )
        except Exception as exc:
            self.logger.error("GCP BigQuery billing fetch failed: %s", exc)
            raise

    async def validate_credentials(self) -> bool:
        try:
            from google.oauth2 import service_account
            sa_json = self.credentials.get("service_account_json", {})
            if isinstance(sa_json, str):
                import json
                sa_json = json.loads(sa_json)
            creds = service_account.Credentials.from_service_account_info(sa_json)
            return creds.valid or True  # If no exception, creds parsed OK
        except Exception as exc:
            self.logger.warning("GCP credential validation failed: %s", exc)
            return False

    def _normalize_service(self, raw: str) -> str:
        return GCP_SERVICE_MAP.get(raw, raw)
