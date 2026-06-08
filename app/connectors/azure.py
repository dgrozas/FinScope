"""
Azure Cost Management connector.
Uses azure-mgmt-consumption to fetch usage details at daily granularity.
Azure billing is subscription-scoped; we aggregate across all resource groups.

Azure Cost Management API docs:
https://learn.microsoft.com/en-us/rest/api/cost-management/
"""
import logging
from datetime import date

from tenacity import retry, stop_after_attempt, wait_exponential

from app.connectors.base import BaseCloudConnector, CostDataPoint

logger = logging.getLogger(__name__)

# Azure meter category → normalized service name
AZURE_SERVICE_MAP = {
    "Virtual Machines": "Virtual Machines",
    "Storage": "Blob Storage",
    "SQL Database": "SQL Database",
    "Azure Kubernetes Service": "AKS",
    "App Service": "App Service",
    "Azure Functions": "Functions",
    "Azure Cosmos DB": "Cosmos DB",
    "Azure Cache for Redis": "Redis Cache",
    "Azure Container Registry": "Container Registry",
    "Bandwidth": "Data Transfer",
    "Azure Monitor": "Monitor",
    "Azure Active Directory": "Azure AD",
    "Azure Databricks": "Databricks",
    "Azure Synapse Analytics": "Synapse Analytics",
    "HDInsight": "HDInsight",
}

# Azure region codes → readable names
AZURE_REGION_MAP = {
    "westeurope": "westeurope",
    "northeurope": "northeurope",
    "eastus": "eastus",
    "eastus2": "eastus2",
    "westus": "westus",
    "westus2": "westus2",
    "global": "global",
}


class AzureConnector(BaseCloudConnector):
    """
    Connects to Azure Cost Management API via azure-mgmt-consumption.
    Requires a Service Principal with Cost Management Reader role on the subscription.
    """

    PROVIDER = "azure"

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def fetch_costs(self, start_date: date, end_date: date) -> list[CostDataPoint]:
        """
        Fetch daily usage details from Azure Cost Management.
        Groups by service, resource group, and location.
        """
        try:
            from azure.identity import ClientSecretCredential
            from azure.mgmt.consumption import ConsumptionManagementClient

            credential = ClientSecretCredential(
                tenant_id=self.credentials["tenant_id"],
                client_id=self.credentials["client_id"],
                client_secret=self.credentials["client_secret"],
            )
            subscription_id = self.credentials["subscription_id"]
            client = ConsumptionManagementClient(credential, subscription_id)

            results: list[CostDataPoint] = []
            scope = f"/subscriptions/{subscription_id}"

            # UsageDetails provides line-item billing records
            usage_items = client.usage_details.list(
                scope=scope,
                filter=(
                    f"properties/usageStart ge '{start_date.isoformat()}' "
                    f"and properties/usageEnd le '{end_date.isoformat()}'"
                ),
            )

            for item in usage_items:
                props = item.properties
                amount = self._safe_float(getattr(props, "pretax_cost", 0))
                if amount <= 0:
                    continue

                service_raw = getattr(props, "meter_category", "") or "Other"
                region_raw = getattr(props, "resource_location", "") or "global"

                tags_raw = getattr(props, "tags", {}) or {}
                record_date = getattr(props, "usage_start", None)
                if record_date:
                    record_date = record_date.date()
                else:
                    record_date = start_date

                results.append(CostDataPoint(
                    date=record_date,
                    provider=self.PROVIDER,
                    service=self._normalize_service(service_raw),
                    region=region_raw.lower().replace(" ", ""),
                    amount_usd=amount,
                    currency=getattr(props, "billing_currency", "USD"),
                    resource_id=getattr(props, "resource_id", None),
                    usage_quantity=self._safe_float(getattr(props, "quantity", None)),
                    usage_unit=getattr(props, "unit_of_measure", None),
                    tags=self._normalize_tags(tags_raw),
                ))

            self.logger.info(
                "Azure: fetched %d cost records (%s to %s)",
                len(results), start_date, end_date
            )
            return results

        except ImportError:
            raise RuntimeError(
                "azure-mgmt-consumption not installed. "
                "Run: pip install azure-mgmt-consumption azure-identity"
            )
        except Exception as exc:
            self.logger.error("Azure Cost Management fetch failed: %s", exc)
            raise

    async def validate_credentials(self) -> bool:
        try:
            from azure.identity import ClientSecretCredential
            credential = ClientSecretCredential(
                tenant_id=self.credentials["tenant_id"],
                client_id=self.credentials["client_id"],
                client_secret=self.credentials["client_secret"],
            )
            token = credential.get_token("https://management.azure.com/.default")
            return bool(token)
        except Exception as exc:
            self.logger.warning("Azure credential validation failed: %s", exc)
            return False

    def _normalize_service(self, raw: str) -> str:
        return AZURE_SERVICE_MAP.get(raw, raw)
