"""The cities that the travel check knows."""

from __future__ import annotations

import random

import pytest

from sentinelflow.generator.patterns import ImpossibleTravelGenerator
from sentinelflow.geo import ALIASES, PROVINCES, get_city_coordinates, haversine_distance


def _km(a: str, b: str) -> float:
    return haversine_distance(*get_city_coordinates(a), *get_city_coordinates(b))


def test_every_province_is_known_and_in_turkey() -> None:
    assert len(PROVINCES) == 81
    for name, (latitude, longitude) in PROVINCES.items():
        assert 35.9 < latitude < 42.2 and 25.6 < longitude < 44.9, name
    assert len(set(PROVINCES.values())) == 81


@pytest.mark.parametrize("name", ["Şanlıurfa", "SANLIURFA", " şanlıurfa ", "Urfa"])
def test_a_city_is_found_in_every_spelling(name: str) -> None:
    assert get_city_coordinates(name) == PROVINCES["Şanlıurfa"]


def test_every_other_name_leads_to_a_city() -> None:
    for alias, city in ALIASES.items():
        assert get_city_coordinates(alias) == get_city_coordinates(city) is not None


@pytest.mark.parametrize(
    "a, b, km",
    [
        ("İstanbul", "Ankara", 350),
        ("İstanbul", "Van", 1230),
        ("Edirne", "Iğdır", 1480),
        ("Hatay", "Sinop", 650),
        ("İzmit", "İstanbul", 85),
        ("Londra", "Atina", 2390),
    ],
)
def test_distances(a: str, b: str, km: float) -> None:
    assert _km(a, b) == pytest.approx(km, rel=0.03)


def test_generated_impossible_travel_is_far(monkeypatch) -> None:
    monkeypatch.setattr(random, "random", lambda: 0.9)  # two Turkish cities
    for _ in range(50):
        first, second = ImpossibleTravelGenerator().generate()
        assert _km(first.sender_city, second.sender_city) >= 300
