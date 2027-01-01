"""Text rules must work for Turkish capitals and for text without Turkish letters."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from sentinelflow.api.routes.chat import detect_intent
from sentinelflow.kyc.risk_scorer import CustomerProfile, CustomerRiskScorer
from sentinelflow.kyc.screening import CombinedScreener, PEPScreener, SanctionsChecker
from sentinelflow.processor.detector import FraudDetectorService
from sentinelflow.processor.redis_geo import get_city_coordinates
from sentinelflow.text import fold_case, fold_text


@pytest.mark.parametrize("text", ["ıiIİ", "IİIİ", "i̇i̇ıI"])
def test_every_i_is_the_same(text: str) -> None:
    assert fold_text(text) == "iiii"


def test_other_letters() -> None:
    assert fold_text("ŞÜKRÜ Çağöz") == "sukru cagoz"


def test_fold_case_keeps_other_letters() -> None:
    assert fold_case("AÇILIŞ Gİzlİ") == "açiliş gizli"


@pytest.fixture()
def detector(tmp_path, monkeypatch) -> FraudDetectorService:
    from sentinelflow.ml.serving import build_scorer

    return FraudDetectorService(scorer=build_scorer(tmp_path))


@pytest.mark.parametrize(
    ("description", "keyword"),
    [
        ("KRİPTO alım", "kripto"),
        ("GİZLİ ödeme", "gizli"),
        ("BAHİS", "bahis"),
        ("ACİL", "acil"),
        ("KRIPTO", "kripto"),
        ("kripto", "kripto"),
        ("ACIL", "acil"),
        ("acilen gönder", "acil"),
        ("canlıbahis", "bahis"),
        ("Anonim hesap, ABC Anonim Şirketi", "anonim"),
    ],
)
def test_blacklist_finds_capitals(detector, description: str, keyword: str) -> None:
    alert = detector._check_blacklist_keywords({"description": description})
    assert alert is not None and alert.evidence["keywords_found"] == [keyword]
    assert alert.evidence["original_description"] == description


@pytest.mark.parametrize(
    "description",
    [
        "Hesap açılış ücreti",
        "AÇILIŞ",
        "Dükkan açıldı",
        "Hacılar belediyesi",
        "HACILAR",
        "Acılı lahmacun",
        "ABC Anonim Şirketi",
        "ABC ANONİM ŞİRKETİ",
        "ABC Anonim Sirketi",
        "Türk Hava Yolları Anonim Ortaklığı",
        "Gizlilik sözleşmesi",
    ],
)
def test_blacklist_does_not_confuse_similar_words(detector, description: str) -> None:
    assert detector._check_blacklist_keywords({"description": description}) is None


def test_missing_description_does_not_stop_the_other_engines(detector) -> None:
    published = []
    detector._publish_alert = published.append
    detector._print_alert = lambda alert: None
    detector._check_circular_ring = lambda tx: "ring alert"
    detector._process_transaction({"transaction_id": "T1", "description": None})
    assert published == ["ring alert"]


@pytest.mark.parametrize("city", ["İSTANBUL", "ISTANBUL", "istanbul", " İstanbul "])
def test_city_is_found_in_any_case(city: str) -> None:
    assert get_city_coordinates(city) == get_city_coordinates("İstanbul") is not None


def test_unknown_city() -> None:
    assert get_city_coordinates("Atlantis") is None


@pytest.mark.parametrize("name", ["Ahmet Politikacı", "AHMET POLİTİKACI", "Ahmet Politikaci"])
def test_pep_screening_finds_the_name(name: str) -> None:
    (match,) = PEPScreener().screen(name).matches
    assert match.matched_name == "Ahmet Politikacı" and match.match_score == 100


@pytest.mark.parametrize("name", ["YASAK KİŞİ", "yasak kisi", "BANNED PERSON"])
def test_sanctions_screening_finds_the_name(name: str) -> None:
    assert any(m.match_score == 100 for m in SanctionsChecker().check(name).matches)


@pytest.mark.parametrize("name", ["Lütfi Yılmaz", "Mehmet Valioğlu", "Ali Veli", "Kişi", "!!!"])
def test_screening_compares_whole_words(name: str) -> None:
    """ "Lütfi" holds the letters of the alias "TF", and "Valioğlu" those of "Vali"."""
    people = [m.matched_name for m in CombinedScreener().screen_full(name).matches]
    assert people == (["Yasak Kişi"] if name == "Kişi" else [])


@pytest.mark.parametrize(
    ("name", "person"),
    [
        ("Ahmet Politika", "Ahmet Politikacı"),
        ("Sayın Ahmet Politikacı", "Ahmet Politikacı"),
        ("Ahmet-Politikacı", "Ahmet Politikacı"),
        ("Ali", "Ali Akraba"),
        ("T.F.", "Terror Financer"),
        ("TF Ltd", "Terror Financer"),
    ],
)
def test_screening_still_finds_a_part_of_a_name(name: str, person: str) -> None:
    (match,) = CombinedScreener().screen_full(name).matches
    assert match.matched_name == person


@pytest.mark.parametrize(
    "name",
    [
        "Yas-ak Kişi",
        "Yasak Ki.şi",
        "Yas\u200bak Kişi",  # zero width space
        "Yas\u00adak Kişi",  # soft hyphen
        "Yas\u034fak Kişi",  # combining grapheme joiner
        "Yas_ak Kişi",
        "Y.a.s.a.k K.i.ş.i",
        "Yas-ak-Kişi",
        "Yasak\u200bKişi",
        "Ya sak Ki şi",
    ],
)
def test_screening_sees_through_characters_inside_a_name(name: str) -> None:
    (match,) = CombinedScreener().screen_full(name).matches
    assert (match.matched_name, match.match_score) == ("Yasak Kişi", 100)
    (match,) = CombinedScreener().screen_full(f"Sayın {name} Ltd").matches
    assert (match.matched_name, match.match_score) == ("Yasak Kişi", 90)


def test_match_id_is_the_same_in_every_process() -> None:
    code = (
        "from sentinelflow.kyc.screening import PEPScreener;"
        "print(PEPScreener().screen('Mehmet Vali').matches[0].match_id)"
    )
    ids = {
        subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for seed in ("1", "2")
    }
    assert ids == {PEPScreener().screen("Mehmet Vali").matches[0].match_id}


@pytest.mark.parametrize(("source", "score"), [("MAAŞ", 1.0), ("Maas", 1.0), ("BAĞIŞ", 6.0)])
def test_source_of_funds(source: str, score: float) -> None:
    profile = CustomerProfile(source_of_funds=source)
    assert CustomerRiskScorer()._assess_source_of_funds_risk(profile)[0] == score


def test_occupation_in_capitals() -> None:
    risk, _ = CustomerRiskScorer()._assess_occupation_risk(
        CustomerProfile(occupation="SİLAH TÜCCARI")
    )
    assert risk == pytest.approx(9 * 0.8)


@pytest.mark.parametrize(
    ("message", "intent"),
    [("YARDIM", "help"), ("İMKANSIZ seyahat", "fraud_explain"), ("kac alarm var", "stats")],
)
def test_chat_understands_capitals(message: str, intent: str) -> None:
    assert detect_intent(message)[0] == intent
