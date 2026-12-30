"""Read-only CRM and sample-data connectors."""

from .base import ConnectorHealth, CRMConnector
from .csv_loader import CSVConnector
from .hubspot import HubSpotReadOnlyConnector
from .salesforce import SalesforceReadOnlyConnector

__all__ = [
    "CRMConnector",
    "CSVConnector",
    "ConnectorHealth",
    "HubSpotReadOnlyConnector",
    "SalesforceReadOnlyConnector",
]
