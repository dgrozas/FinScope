"""
Unit tests for the anomaly detection algorithm.
"""
import pytest
import numpy as np
from datetime import date, timedelta


def make_cost_series(base=100.0, noise=5.0, spike_day=None, spike_mult=5.0, days=30):
    """Helper to generate synthetic cost series."""
    series = []
    for i in range(days):
        d = date(2024, 1, 1) + timedelta(days=i)
        cost = base + np.random.RandomState(i).normal(0, noise)
        if spike_day is not None and i == spike_day:
            cost *= spike_mult
        series.append((d, max(cost, 0)))
    return series


def zscore_detect(series, window=14, threshold=2.5):
    """Simplified version of the anomaly detection algorithm for testing."""
    detected = []
    for i, (d, cost) in enumerate(series):
        if i < window:
            continue
        history = [s[1] for s in series[i-window:i]]
        mean = np.mean(history)
        std = np.std(history)
        if std == 0:
            continue
        z = (cost - mean) / std
        q75, q25 = np.percentile(history, [75, 25])
        iqr_upper = q75 + 1.5 * (q75 - q25)
        if z > threshold and cost > iqr_upper:
            detected.append((d, cost, z))
    return detected


def test_anomaly_detection_finds_spike():
    """A 5x spike should be detected."""
    series = make_cost_series(base=100, noise=5, spike_day=20, spike_mult=5.0)
    anomalies = zscore_detect(series)
    assert len(anomalies) >= 1, "Should detect the spike"
    spike_date = date(2024, 1, 1) + timedelta(days=20)
    detected_dates = [a[0] for a in anomalies]
    assert spike_date in detected_dates, f"Spike at day 20 not detected. Found: {detected_dates}"


def test_no_false_positives_normal_data():
    """Normal data with low noise should produce no anomalies."""
    series = make_cost_series(base=100, noise=3, spike_day=None)
    anomalies = zscore_detect(series)
    assert len(anomalies) == 0, f"False positives detected: {anomalies}"


def test_anomaly_detection_threshold_sensitivity():
    """Higher threshold = fewer alerts."""
    series = make_cost_series(base=100, noise=5, spike_day=20, spike_mult=3.5)
    low_threshold = zscore_detect(series, threshold=2.0)
    high_threshold = zscore_detect(series, threshold=4.0)
    assert len(low_threshold) >= len(high_threshold), "Lower threshold should detect more or equal anomalies"


def test_insufficient_history_skipped():
    """Less than window days of data should not produce alerts."""
    series = make_cost_series(base=100, noise=5, spike_day=5, spike_mult=10.0, days=10)
    anomalies = zscore_detect(series, window=14)
    assert len(anomalies) == 0, "Should not detect with insufficient history"
