# =============================================================================
# SentinelFlow - AI Chat API Routes
# =============================================================================
"""
Help assistant: fixed answers about the alert types, chosen by keywords.

It uses no language model and does not look at transactions or alerts.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel, Field

from sentinelflow.auth.dependencies import require_viewer
from sentinelflow.contracts import User
from sentinelflow.text import fold_text

router = APIRouter(prefix="/chat", tags=["Chat"])


# =============================================================================
# Schemas
# =============================================================================


class ChatMessage(BaseModel):
    """User chat message."""

    message: str = Field(..., min_length=1, max_length=1000)
    context: dict[str, Any] | None = Field(default_factory=dict)
    session_id: str | None = None


class ChatResponse(BaseModel):
    """AI chat response."""

    response: str
    suggestions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    confidence: float = 0.9
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# =============================================================================
# Knowledge Base (Rule-based responses)
# =============================================================================

# What the code of this project does; change it together with the detectors.
FRAUD_KNOWLEDGE: dict[str, dict[str, Any]] = {
    "circular_ring": {
        "title": "Döngüsel transfer (para halkası)",
        "description": (
            "Paranın A → B → C → A gibi bir yoldan ilk hesaba geri dönmesidir. "
            "Paranın kaynağını gizlemek için kullanılabilir."
        ),
        "indicators": [
            "Neo4j grafiğinde en az 3 transferlik kapalı bir yol aranır",
            "Tutarların azalması veya işlemlerin arasındaki süre kontrol edilmez",
        ],
        "action": "Halkadaki hesapları Ağ grafiği sayfasında inceleyin ve alarmdan vaka açın.",
    },
    "impossible_travel": {
        "title": "İmkansız seyahat",
        "description": (
            "Aynı hesabın iki işlemi, aradaki sürede gidilemeyecek kadar uzak iki şehirden "
            "gelmiştir. Örnek: Ankara'dan 10 dakika sonra Berlin."
        ),
        "indicators": [
            "İki şehir arasındaki hız varsayılan olarak 900 km/saati aşarsa alarm oluşur",
            "Yalnız sistemin tanıdığı şehirler karşılaştırılır",
            "Cihaz ve IP adresi kontrol edilmez",
        ],
        "action": "Hesap ele geçirilmiş olabilir; müşteriyle iletişime geçin.",
    },
    "blacklist_keyword": {
        "title": "Riskli kelime",
        "description": "İşlem açıklamasında riskli sayılan bir kelime geçmektedir.",
        "indicators": [
            "Bahis ve kumar: bahis, casino, kumar",
            "Kripto: kripto, bitcoin, usdt",
            "Gizlilik ve acele: offshore, gizli, acil",
        ],
        "action": "Kelime masum bir cümlede de geçebilir; açıklamanın tamamını okuyun.",
    },
    "ml_model": {
        "title": "Fraud modeli",
        "description": (
            "Tek bir LightGBM modeli her işleme 0 ile 1 arasında bir skor verir. Model, kara "
            "para aklama için hazırlanmış yapay SAML-D veri setiyle eğitildi."
        ),
        "indicators": [
            "Tutar, saat, ödeme tipi, ülke ve para birimi",
            "Hesapların son 24 saat ve 7 gündeki işlemleri",
            "Skor modelin eşiğine ulaşırsa alarm oluşur",
        ],
        "action": (
            "Alarm detayındaki 5 özellik, skoru en çok neyin etkilediğini gösterir. Skor tek "
            "başına kanıt değildir."
        ),
    },
    "structuring": {
        "title": "Yapılandırma (smurfing)",
        "description": (
            "Büyük bir tutarın, bildirim veya kimlik tespiti sınırına takılmamak için küçük "
            "işlemlere bölünmesidir."
        ),
        "indicators": [
            "SentinelFlow'da buna özel bir kural yoktur",
            "Fraud modeli hesabın son işlem sayısını ve toplam tutarını dikkate alır",
        ],
        "action": "Aynı hesabın yakın tarihli işlemlerini birlikte değerlendirin.",
    },
    "ml_ensemble": {
        "title": "ML Ensemble (eski alarmlar)",
        "description": (
            "Eski bir sürümün alarm tipidir. Yeni alarm üretmez; yerini tek LightGBM modeli aldı."
        ),
        "indicators": ["Yalnız eski alarm kayıtlarında görülür"],
        "action": "Yeni alarmlar için fraud modelini sorun.",
    },
}

GREETING = (
    "Merhaba! SentinelFlow yardım asistanıyım. Alarm tipleri ve tespit kuralları hakkındaki "
    "sorulara hazır yanıtlar veririm."
)
HELP = (
    "Şunları sorabilirsiniz:\n"
    "• Alarm tipleri: döngüsel transfer, imkansız seyahat, riskli kelime, fraud modeli\n"
    "• Yapılandırma (smurfing) nedir?\n"
    "• MASAK'a bildirim\n\n"
    "İşlemlere ve alarmlara bakamam; onlar için Alarmlar sayfasını kullanın."
)
# No amounts: the limits change, and a fixed answer would go out of date.
MASAK = (
    "MASAK (Mali Suçları Araştırma Kurulu), Türkiye'nin mali istihbarat birimidir.\n\n"
    "• Şüpheli işlem, tutarı ne olursa olsun bildirilir\n"
    "• Bildirim süresi, şüphenin oluşmasından itibaren en geç 10 iş günüdür\n"
    "• Kimlik tespiti sınırları zaman zaman değişir; güncel tutar için masak.hmb.gov.tr "
    "adresine bakın\n\n"
    "SentinelFlow MASAK'a bildirim göndermez; bildirimi yetkili kişi yapar."
)
STATS = (
    "Sayılara ben bakamam. İşlem ve alarm sayıları panonun üstündeki kartlarda, vaka sayıları "
    "Vakalar sayfasında; alarmları tipe göre Alarmlar sayfasında süzebilirsiniz."
)
UNKNOWN = "Bu soruya hazır bir yanıtım yok. 'Yardım' yazarak neler sorabileceğinizi görebilirsiniz."
TYPES_QUESTION = "Hangi alarm tipleri var?"


# =============================================================================
# Intent Detection
# =============================================================================

# Beginnings of words, without Turkish letters, so that suffixes do not matter.
_TOPICS: dict[str, tuple[str, ...]] = {
    "circular_ring": ("dongu", "circular", "halka"),
    "impossible_travel": ("imkansiz", "seyahat", "travel", "impossible"),
    "blacklist_keyword": ("kelime", "keyword", "blacklist", "karaliste"),
    "structuring": ("yapilandirma", "smurf", "structuring", "parcala"),
    "ml_ensemble": ("ensemble",),
    "ml_model": ("model", "makine", "yapay", "lightgbm", "skor"),
}


def detect_intent(message: str) -> tuple[str, dict[str, Any]]:
    """Detect user intent from message."""
    text = fold_text(message)
    words = re.findall(r"[a-z0-9]+", text)

    def starts(*stems: str) -> bool:
        return any(word.startswith(stems) for word in words)

    for fraud_type in FRAUD_KNOWLEDGE:
        if fraud_type in text or fraud_type.replace("_", " ") in text:
            return "fraud_explain", {"fraud_type": fraud_type}
    for fraud_type, stems in _TOPICS.items():
        if starts(*stems):
            return "fraud_explain", {"fraud_type": fraud_type}
    # Too short to be the beginning of a word: "ai" and "hi" are in many others.
    if {"ml", "ai", "ring"} & set(words):
        return "fraud_explain", {"fraud_type": "circular_ring" if "ring" in words else "ml_model"}

    if starts("masak", "bddk", "bildir", "esik", "esig"):
        return "masak", {}
    if "neden" in words or "why" in words:
        return "explain_alert", {}
    if starts("istatistik", "kac", "toplam", "stat", "oran", "yaygin"):
        return "stats", {}
    if {"tip", "tur"} & set(words) or starts("tipi", "tipl", "turu", "turl"):
        return "types", {}
    if starts("yardim", "help", "neler", "sorabil"):
        return "help", {}
    if starts("merhaba", "selam", "hello") or "hi" in words:
        return "greeting", {}
    return "unknown", {}


def _explain(fraud_type: str) -> str:
    knowledge = FRAUD_KNOWLEDGE[fraud_type]
    indicators = "\n".join(f"• {item}" for item in knowledge["indicators"])
    return (
        f"**{knowledge['title']}**\n\n{knowledge['description']}\n\n"
        f"**Nasıl tespit edilir:**\n{indicators}\n\n"
        f"**Öneri:**\n{knowledge['action']}"
    )


def generate_response(intent: str, params: dict[str, Any], context: dict[str, Any]) -> ChatResponse:
    """Generate response based on intent."""
    if intent == "greeting":
        return ChatResponse(response=GREETING, suggestions=[TYPES_QUESTION, "Yardım"])

    if intent == "help":
        return ChatResponse(
            response=HELP,
            suggestions=["Döngüsel transfer nedir?", "İmkansız seyahat nedir?", "MASAK bildirimi"],
        )

    if intent == "masak":
        return ChatResponse(
            response=MASAK, suggestions=["Yapılandırma (smurfing) nedir?", TYPES_QUESTION]
        )

    if intent == "types":
        names = [
            f"• {knowledge['title']}"
            for fraud_type, knowledge in FRAUD_KNOWLEDGE.items()
            if fraud_type not in ("structuring", "ml_ensemble")
        ]
        return ChatResponse(
            response="SentinelFlow'un ürettiği alarm tipleri:\n" + "\n".join(names),
            suggestions=["Riskli kelime nedir?", "Fraud modeli nasıl çalışır?"],
        )

    if intent == "explain_alert":
        alert = context.get("alert") or context
        params = {"fraud_type": str(alert.get("fraud_type")) if isinstance(alert, dict) else ""}

    if params.get("fraud_type") in FRAUD_KNOWLEDGE:
        return ChatResponse(
            response=_explain(params["fraud_type"]),
            suggestions=[TYPES_QUESTION, "MASAK bildirimi"],
            sources=["SentinelFlow Fraud Knowledge Base"],
            confidence=0.95,
        )

    if intent == "explain_alert":
        return ChatResponse(
            response=(
                "Tek tek alarmlara bakamam. Alarmın nedeni Alarmlar sayfasındaki detayında yazar. "
                "Alarmın tipini sorarsanız nasıl tespit edildiğini anlatırım."
            ),
            suggestions=[TYPES_QUESTION, "Fraud modeli nasıl çalışır?"],
        )

    if intent == "stats":
        return ChatResponse(response=STATS, suggestions=[TYPES_QUESTION, "Yardım"])

    return ChatResponse(response=UNKNOWN, suggestions=["Yardım", TYPES_QUESTION], confidence=0.5)


# =============================================================================
# Endpoints
# =============================================================================


@router.post("", response_model=ChatResponse)
@router.post("/", response_model=ChatResponse)
async def chat(message: ChatMessage, _user: User = Depends(require_viewer)) -> ChatResponse:
    """
    Process a chat message and return AI response.

    The answers are fixed texts, chosen by keywords.
    """
    try:
        intent, params = detect_intent(message.message)

        logger.debug(f"Chat intent: {intent}, params: {params}")

        response = generate_response(intent, params, message.context or {})

        return response

    except Exception as e:
        logger.error(f"Chat error: {e}")
        return ChatResponse(
            response="Bir hata oluştu. Lütfen tekrar deneyin.",
            suggestions=["Yardım"],
            confidence=0.0,
        )


@router.get("/suggestions")
async def get_suggestions(_user: User = Depends(require_viewer)) -> list[str]:
    """Get suggested questions for the chat interface."""
    return [
        "Döngüsel transfer nedir?",
        "İmkansız seyahat tespiti nasıl çalışır?",
        "Fraud modeli nasıl çalışır?",
        "MASAK bildirimi ne zaman yapılmalı?",
        "Yapılandırma (smurfing) nedir?",
    ]


@router.get("/knowledge/{fraud_type}")
async def get_fraud_knowledge(
    fraud_type: str, _user: User = Depends(require_viewer)
) -> dict[str, Any]:
    """Get detailed knowledge about a specific fraud type."""
    if fraud_type not in FRAUD_KNOWLEDGE:
        raise HTTPException(status_code=404, detail=f"Unknown fraud type: {fraud_type}")

    return {"fraud_type": fraud_type, **FRAUD_KNOWLEDGE[fraud_type]}
