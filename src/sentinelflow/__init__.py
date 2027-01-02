# =============================================================================
# SentinelFlow - Real-Time Financial Fraud Detection System
# =============================================================================
"""
SentinelFlow: Enterprise-Grade Real-Time Financial Fraud Detection System.

This package provides a complete solution for detecting complex fraud patterns
including Money Laundering Rings, Mule Accounts, and Impossible Travel anomalies.

Modules:
    - config: Configuration management
    - generator: Synthetic data generation
    - ingestor: Optional bridge from Kafka to the API
    - processor: The Kafka detector with its rules and the graph engine
    - ml: Dataset, features, training and serving of the fraud model
    - api, auth, services, repository: The web API and its rules
    - database: PostgreSQL connection, models and migrations
    - kyc: Name screening against sample lists
    - dashboard: Streamlit panel
"""

__version__ = "2.4.1"
__author__ = "Buğra Uzun, Yusuf Eren Bozkurt"

from typing import Final

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# Package constants
PACKAGE_NAME: Final[str] = "sentinelflow"
