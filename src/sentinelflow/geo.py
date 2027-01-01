"""Cities whose position is known, and the distance between two places."""

from __future__ import annotations

from math import atan2, cos, radians, sin, sqrt

from sentinelflow.text import fold_text

# Latitude and longitude of the capital of every province. Source: GeoNames (CC BY 4.0).
PROVINCES: dict[str, tuple[float, float]] = {
    "Adana": (37.0000, 35.3213),
    "Adıyaman": (37.7644, 38.2763),
    "Afyonkarahisar": (38.7567, 30.5433),
    "Ağrı": (39.7147, 43.0401),
    "Aksaray": (38.3725, 34.0254),
    "Amasya": (40.6533, 35.8331),
    "Ankara": (39.9334, 32.8597),
    "Antalya": (36.8969, 30.7133),
    "Ardahan": (41.1087, 42.7022),
    "Artvin": (41.1816, 41.8217),
    "Aydın": (37.8450, 27.8396),
    "Balıkesir": (39.6492, 27.8861),
    "Bartın": (41.6358, 32.3375),
    "Batman": (37.8874, 41.1322),
    "Bayburt": (40.2563, 40.2229),
    "Bilecik": (40.1419, 29.9793),
    "Bingöl": (38.8847, 40.4939),
    "Bitlis": (38.4012, 42.1078),
    "Bolu": (40.7358, 31.6061),
    "Burdur": (37.7203, 30.2908),
    "Bursa": (40.1885, 29.0610),
    "Çanakkale": (40.1555, 26.4127),
    "Çankırı": (40.5999, 33.6153),
    "Çorum": (40.5489, 34.9533),
    "Denizli": (37.7765, 29.0864),
    "Diyarbakır": (37.9144, 40.2306),
    "Düzce": (40.8389, 31.1639),
    "Edirne": (41.6772, 26.5560),
    "Elazığ": (38.6743, 39.2232),
    "Erzincan": (39.7392, 39.4901),
    "Erzurum": (39.9086, 41.2769),
    "Eskişehir": (39.7767, 30.5206),
    "Gaziantep": (37.0662, 37.3833),
    "Giresun": (40.9170, 38.3874),
    "Gümüşhane": (40.4600, 39.4718),
    "Hakkâri": (37.5744, 43.7408),
    "Hatay": (36.2066, 36.1572),
    "Iğdır": (39.9237, 44.0450),
    "Isparta": (37.7644, 30.5522),
    "İstanbul": (41.0082, 28.9784),
    "İzmir": (38.4192, 27.1287),
    "Kahramanmaraş": (37.5847, 36.9264),
    "Karabük": (41.2049, 32.6277),
    "Karaman": (37.1811, 33.2150),
    "Kars": (40.5983, 43.0855),
    "Kastamonu": (41.3781, 33.7753),
    "Kayseri": (38.7312, 35.4787),
    "Kırıkkale": (39.8453, 33.5064),
    "Kırklareli": (41.7351, 27.2252),
    "Kırşehir": (39.1458, 34.1639),
    "Kilis": (36.7161, 37.1150),
    "Kocaeli": (40.7650, 29.9293),
    "Konya": (37.8746, 32.4932),
    "Kütahya": (39.4242, 29.9833),
    "Malatya": (38.3502, 38.3167),
    "Manisa": (38.6120, 27.4265),
    "Mardin": (37.3131, 40.7436),
    "Mersin": (36.8121, 34.6415),
    "Muğla": (37.2181, 28.3665),
    "Muş": (38.7316, 41.4848),
    "Nevşehir": (38.6250, 34.7122),
    "Niğde": (37.9658, 34.6793),
    "Ordu": (40.9778, 37.8905),
    "Osmaniye": (37.0742, 36.2478),
    "Rize": (41.0208, 40.5219),
    "Sakarya": (40.7806, 30.4033),
    "Samsun": (41.2867, 36.3300),
    "Siirt": (37.9293, 41.9413),
    "Sinop": (42.0268, 35.1625),
    "Sivas": (39.7483, 37.0161),
    "Şanlıurfa": (37.1671, 38.7939),
    "Şırnak": (37.5139, 42.4543),
    "Tekirdağ": (40.9781, 27.5110),
    "Tokat": (40.3139, 36.5544),
    "Trabzon": (41.0027, 39.7168),
    "Tunceli": (39.0992, 39.5435),
    "Uşak": (38.6735, 29.4058),
    "Van": (38.4946, 43.3832),
    "Yalova": (40.6550, 29.2769),
    "Yozgat": (39.8200, 34.8044),
    "Zonguldak": (41.4514, 31.7931),
}

FOREIGN_CITIES: dict[str, tuple[float, float]] = {
    "Amsterdam": (52.3740, 4.8897),
    "Athens": (37.9838, 23.7278),
    "Baku": (40.3777, 49.8920),
    "Berlin": (52.5200, 13.4050),
    "Brussels": (50.8505, 4.3488),
    "Cologne": (50.9333, 6.9500),
    "Dubai": (25.2048, 55.2708),
    "Frankfurt": (50.1155, 8.6842),
    "London": (51.5074, -0.1278),
    "Madrid": (40.4165, -3.7026),
    "Moscow": (55.7558, 37.6173),
    "Munich": (48.1374, 11.5755),
    "New York": (40.7128, -74.0060),
    "Nicosia": (35.1728, 33.3540),
    "Paris": (48.8566, 2.3522),
    "Rome": (41.8919, 12.5113),
    "Sofia": (42.6975, 23.3242),
    "Tbilisi": (41.6914, 44.8341),
    "Tokyo": (35.6762, 139.6503),
    "Vienna": (48.2085, 16.3721),
    "Zurich": (47.3667, 8.5500),
}

# Other names of the cities above
ALIASES: dict[str, str] = {
    # Capitals that are not named like their province
    "Adapazarı": "Sakarya",
    "Antakya": "Hatay",
    "İzmit": "Kocaeli",
    # Short and old names
    "Afyon": "Afyonkarahisar",
    "Antep": "Gaziantep",
    "İçel": "Mersin",
    "Maraş": "Kahramanmaraş",
    "Urfa": "Şanlıurfa",
    # Foreign cities in Turkish
    "Atina": "Athens",
    "Bakü": "Baku",
    "Brüksel": "Brussels",
    "Köln": "Cologne",
    "Lefkoşa": "Nicosia",
    "Londra": "London",
    "Moskova": "Moscow",
    "Münih": "Munich",
    "Roma": "Rome",
    "Sofya": "Sofia",
    "Tiflis": "Tbilisi",
    "Viyana": "Vienna",
    "Zürih": "Zurich",
}

_CITIES = {**PROVINCES, **FOREIGN_CITIES}
_BY_FOLDED_NAME = {fold_text(name): place for name, place in _CITIES.items()}
_BY_FOLDED_NAME |= {fold_text(name): _CITIES[city] for name, city in ALIASES.items()}


def get_city_coordinates(city_name: str) -> tuple[float, float] | None:
    """(latitude, longitude) of a city, with or without Turkish letters; None if unknown."""
    return _BY_FOLDED_NAME.get(fold_text(city_name.strip()))


def haversine_distance(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """
    Calculate the great-circle distance between two points on Earth.

    Uses the Haversine formula to compute distance in kilometers.

    Args:
        lat1, lon1: First point coordinates (degrees)
        lat2, lon2: Second point coordinates (degrees)

    Returns:
        Distance in kilometers
    """
    # Earth's radius in kilometers
    R = 6371.0

    # Convert to radians
    lat1_rad = radians(lat1)
    lat2_rad = radians(lat2)
    delta_lat = radians(lat2 - lat1)
    delta_lon = radians(lon2 - lon1)

    # Haversine formula
    a = sin(delta_lat / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(delta_lon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))

    return R * c
