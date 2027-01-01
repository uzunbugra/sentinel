# =============================================================================
# SentinelFlow - Redis Geo Client
# =============================================================================
"""
Redis client for geo-spatial operations and user location tracking.

This module provides location tracking for the "Impossible Travel" fraud
detection: storing each user's last known location and timestamp to detect
unrealistic travel speeds.

Example:
    client = RedisGeoClient()

    # Store a transaction location
    client.update_user_location("TR123...", "İstanbul", 41.0082, 28.9784)

    # Check if travel is possible
    last_loc = client.get_last_location("TR123...")
    if last_loc:
        km_distance = haversine(last_loc.lat, last_loc.lon, new_lat, new_lon)
        hours_elapsed = (now - last_loc.timestamp).total_seconds() / 3600
        speed_kmh = km_distance / hours_elapsed
        if speed_kmh > 900:
            # IMPOSSIBLE TRAVEL DETECTED!
            pass
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

try:
    import redis

    HAS_REDIS = True
except ImportError:
    redis = None
    HAS_REDIS = False

from loguru import logger

from sentinelflow.config import get_settings
from sentinelflow.geo import haversine_distance

# =============================================================================
# Data Classes
# =============================================================================


@dataclass
class UserLocation:
    """Represents a user's last known location."""

    iban: str
    city: str
    latitude: float
    longitude: float
    timestamp: datetime
    transaction_id: str | None = None
    # The one before, so that a transaction which Kafka delivers again is compared with
    # the same place as the first time and not with itself
    previous: UserLocation | None = None

    def to_dict(self) -> dict:
        """Serialize to dictionary for Redis storage."""
        return {
            "iban": self.iban,
            "city": self.city,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "timestamp": self.timestamp.isoformat(),
            "transaction_id": self.transaction_id,
            "previous": self.previous.to_dict() if self.previous else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> UserLocation:
        """Deserialize from dictionary."""
        timestamp = datetime.fromisoformat(data["timestamp"])
        if timestamp.tzinfo is None:  # stored by an older version; times are UTC
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return cls(
            iban=data["iban"],
            city=data["city"],
            latitude=float(data["latitude"]),
            longitude=float(data["longitude"]),
            timestamp=timestamp,
            transaction_id=data.get("transaction_id"),
            previous=cls.from_dict(data["previous"]) if data.get("previous") else None,
        )


# =============================================================================
# Redis Geo Client
# =============================================================================


class RedisGeoClient:
    """
    Redis client for tracking user locations.

    Stores the last known location of each user (by IBAN) for
    impossible travel detection.

    Data is stored with a TTL so old entries automatically expire.
    """

    # Redis key prefixes
    LOCATION_PREFIX = "sentinelflow:location:"
    GEO_KEY = "sentinelflow:geo:users"  # written by older versions, never read

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        db: int | None = None,
        password: str | None = None,
        ttl_hours: int = 24,
    ) -> None:
        """
        Initialize Redis connection.

        Args:
            host: Redis host (default: from config)
            port: Redis port (default: from config)
            db: Redis database number (default: from config)
            password: Redis password (optional)
            ttl_hours: TTL for location entries in hours
        """
        settings = get_settings()

        self._host = host or os.getenv("REDIS_HOST") or settings.redis.host
        self._port = port or int(os.getenv("REDIS_PORT", "0")) or settings.redis.port
        self._db = settings.redis.db if db is None else db
        self._password = password or os.getenv("REDIS_PASSWORD") or settings.redis.password
        self._ttl_seconds = ttl_hours * 3600

        self._client: redis.Redis | None = None
        self._connect()

        logger.info(f"RedisGeoClient initialized: {self._host}:{self._port}")

    def _connect(self) -> None:
        """Establish Redis connection."""
        try:
            self._client = redis.Redis(
                host=self._host,
                port=self._port,
                db=self._db,
                password=self._password,
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5,
            )
            # Verify connection
            self._client.ping()
            logger.debug("Redis connection verified")
        except redis.ConnectionError as e:
            logger.error(f"Failed to connect to Redis: {e}")
            self._client = None
            raise

    @property
    def is_connected(self) -> bool:
        """Check if Redis is available."""
        if self._client is None:
            return False
        try:
            self._client.ping()
            return True
        except redis.ConnectionError:
            return False

    def close(self) -> None:
        """Close Redis connection."""
        if self._client:
            self._client.close()
            self._client = None
            logger.debug("Redis connection closed")

    def update_user_location(
        self,
        iban: str,
        city: str,
        latitude: float,
        longitude: float,
        timestamp: datetime | None = None,
        transaction_id: str | None = None,
    ) -> None:
        """
        Update a user's last known location, unless a newer one is stored.

        Args:
            iban: User's IBAN (unique identifier)
            city: City name
            latitude: Latitude in degrees
            longitude: Longitude in degrees
            timestamp: Transaction timestamp (default: now)
            transaction_id: Associated transaction ID

        Raises:
            redis.RedisError: Redis did not answer; the detector counts it as an error.
        """
        if self._client is None:
            logger.warning("Redis not connected, skipping location update")
            return

        if timestamp is None:
            timestamp = datetime.now(timezone.utc)

        location = UserLocation(
            iban=iban,
            city=city,
            latitude=latitude,
            longitude=longitude,
            timestamp=timestamp,
            transaction_id=transaction_id,
        )

        # Kafka can deliver an old transaction late or twice. A stored time in the
        # future is wrong and must not block the following ones.
        stored = self.get_last_location(iban)
        latest = datetime.now(timezone.utc) + timedelta(minutes=5)
        if stored is not None and timestamp < stored.timestamp <= latest:
            logger.debug(f"Older location ignored: {iban[:12]}... -> {city}")
            return
        if stored is not None:
            if transaction_id and stored.transaction_id == transaction_id:
                return
            location.previous = replace(stored, previous=None)

        key = f"{self.LOCATION_PREFIX}{iban}"

        # Store as JSON with TTL
        self._client.set(
            key,
            json.dumps(location.to_dict()),
            ex=self._ttl_seconds,
        )

        logger.debug(f"Location updated: {iban[:12]}... -> {city}")

    def get_last_location(self, iban: str) -> UserLocation | None:
        """
        Get a user's last known location.

        Args:
            iban: User's IBAN

        Returns:
            UserLocation or None if not found

        Raises:
            redis.RedisError: Redis did not answer. That is not "no location".
        """
        if self._client is None:
            logger.warning("Redis not connected")
            return None

        key = f"{self.LOCATION_PREFIX}{iban}"

        data = self._client.get(key)
        if data:
            return UserLocation.from_dict(json.loads(data))
        return None

    def check_impossible_travel(
        self,
        iban: str,
        new_city: str,
        new_latitude: float,
        new_longitude: float,
        new_timestamp: datetime,
        min_distance_km: float = 150.0,
        max_speed_kmh: float = 900.0,
        transaction_id: str | None = None,
    ) -> tuple[bool, dict | None]:
        """
        Check if travel from last location is physically possible.

        Args:
            iban: User's IBAN
            new_city: New transaction city
            new_latitude: New latitude
            new_longitude: New longitude
            new_timestamp: New transaction timestamp
            min_distance_km: Closer cities are never impossible. Only the centre of a
                city is known: who crosses the border between two provinces is in both
                within minutes, although their centres are 100 km apart.
            max_speed_kmh: Maximum realistic speed (default: 900 km/h = fast jet)
            transaction_id: The new transaction, which may be here for the second time

        Returns:
            (is_impossible, details_dict)
            - is_impossible: True if travel is impossible
            - details: Dict with distance, time, speed info (or None)
        """
        last_location = self.get_last_location(iban)
        if last_location and transaction_id and last_location.transaction_id == transaction_id:
            last_location = last_location.previous

        if last_location is None:
            # First transaction for this user, no prior location
            return False, None

        # Calculate distance
        distance_km = haversine_distance(
            last_location.latitude,
            last_location.longitude,
            new_latitude,
            new_longitude,
        )

        # Calculate time difference; the transactions may arrive in any order
        time_diff = abs(new_timestamp - last_location.timestamp)
        hours_elapsed = time_diff.total_seconds() / 3600

        # Avoid division by zero
        if hours_elapsed <= 0:
            hours_elapsed = 0.001  # Assume ~3.6 seconds minimum

        # Calculate required speed
        required_speed_kmh = distance_km / hours_elapsed

        details = {
            "from_city": last_location.city,
            "to_city": new_city,
            "from_coords": (last_location.latitude, last_location.longitude),
            "to_coords": (new_latitude, new_longitude),
            "distance_km": round(distance_km, 2),
            "time_elapsed_hours": round(hours_elapsed, 4),
            "time_elapsed_minutes": round(hours_elapsed * 60, 2),
            "required_speed_kmh": round(required_speed_kmh, 2),
            "max_allowed_speed_kmh": max_speed_kmh,
            "last_transaction_id": last_location.transaction_id,
        }

        # Check if speed exceeds maximum
        is_impossible = distance_km >= min_distance_km and required_speed_kmh > max_speed_kmh

        if is_impossible:
            logger.warning(
                f"🚨 IMPOSSIBLE TRAVEL: {last_location.city} → {new_city} "
                f"({distance_km:.0f} km in {hours_elapsed * 60:.1f} min = "
                f"{required_speed_kmh:.0f} km/h)"
            )

        return is_impossible, details

    def clear_all(self) -> None:
        """Clear all location data. USE WITH CAUTION!"""
        if self._client:
            # Delete all location keys
            cursor = 0
            while True:
                cursor, keys = self._client.scan(
                    cursor,
                    match=f"{self.LOCATION_PREFIX}*",
                    count=100,
                )
                if keys:
                    self._client.delete(*keys)
                if cursor == 0:
                    break

            # Delete geo set
            self._client.delete(self.GEO_KEY)

            logger.warning("All location data cleared!")
