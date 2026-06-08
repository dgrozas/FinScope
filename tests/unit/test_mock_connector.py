"""
Unit tests for the mock connector — validates data generation quality.
"""
import pytest
from datetime import date, timedelta

from app.connectors.mock import MockConnector


@pytest.mark.asyncio
async def test_mock_connector_generates_data():
    """Mock connector should generate records for all 3 providers."""
    for provider in ["aws", "azure", "gcp"]:
        connector = MockConnector(provider=provider)
        end = date.today() - timedelta(days=1)
        start = end - timedelta(days=6)  # 7 days

        points = await connector.fetch_costs(start, end)

        assert len(points) > 0, f"No data generated for {provider}"
        assert all(p.provider == provider for p in points)
        assert all(p.amount_usd > 0 for p in points)
        assert all(p.date >= start and p.date <= end for p in points)


@pytest.mark.asyncio
async def test_mock_connector_reproducible():
    """Same date range should produce identical data (fixed seed)."""
    connector = MockConnector(provider="aws")
    end = date(2024, 6, 15)
    start = date(2024, 6, 10)

    run1 = await connector.fetch_costs(start, end)
    run2 = await connector.fetch_costs(start, end)

    totals1 = sum(p.amount_usd for p in run1)
    totals2 = sum(p.amount_usd for p in run2)
    assert abs(totals1 - totals2) < 0.001, "Mock data is not reproducible"


@pytest.mark.asyncio
async def test_mock_connector_includes_anomalies():
    """
    Running 90 days should include at least 1 anomaly spike.
    Anomalies are injected with ~8% probability per day.
    """
    connector = MockConnector(provider="aws")
    end = date(2024, 9, 30)
    start = date(2024, 7, 1)  # 91 days

    points = await connector.fetch_costs(start, end)

    # Group by (date, service, region) and find outliers
    from collections import defaultdict
    daily_totals = defaultdict(float)
    for p in points:
        daily_totals[p.date] += p.amount_usd

    values = list(daily_totals.values())
    mean = sum(values) / len(values)
    std = (sum((v - mean)**2 for v in values) / len(values))**0.5
    outliers = [v for v in values if v > mean + 2*std]

    assert len(outliers) > 0, "Expected at least one anomaly spike in 91 days"


@pytest.mark.asyncio
async def test_mock_includes_tags():
    """About 75% of records should have tags."""
    connector = MockConnector(provider="azure")
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=13)

    points = await connector.fetch_costs(start, end)
    tagged = sum(1 for p in points if p.tags)
    pct_tagged = tagged / len(points) * 100

    assert 60 <= pct_tagged <= 90, f"Expected ~75% tagged, got {pct_tagged:.1f}%"
