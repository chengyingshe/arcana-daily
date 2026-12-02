"""Shared language validation and localized backend copy."""

SUPPORTED_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de")
LANGUAGE_NAMES = {
    "zh": "Simplified Chinese", "en": "English", "ja": "Japanese",
    "ko": "Korean", "es": "Spanish", "fr": "French", "de": "German",
}
HTML_LANGS = {"zh": "zh-CN", **{x: x for x in SUPPORTED_LANGS if x != "zh"}}


def normalize_lang(lang: str | None, default: str = "zh") -> str:
    value = (lang or "").lower().split("-", 1)[0]
    return value if value in SUPPORTED_LANGS else default


READING_HEADINGS = {
    "zh": ("牌面讯息", "与你的问题", "今日小行动", "反思问题"),
    "en": ("Card message", "Your question", "Small action today", "Reflection question"),
    "ja": ("カードからのメッセージ", "あなたの問いについて", "今日の小さな一歩", "振り返りの問い"),
    "ko": ("카드의 메시지", "당신의 질문", "오늘의 작은 실천", "성찰 질문"),
    "es": ("Mensaje de las cartas", "Tu pregunta", "Una pequeña acción para hoy", "Pregunta para reflexionar"),
    "fr": ("Message des cartes", "Votre question", "Un petit pas aujourd’hui", "Question de réflexion"),
    "de": ("Botschaft der Karten", "Deine Frage", "Ein kleiner Schritt heute", "Reflexionsfrage"),
}
DAY_HEADINGS = {
    "zh": ("牌面讯息", "今天的映照", "一句提醒"),
    "en": ("Card message", "Today's reflection", "A gentle reminder"),
    "ja": ("カードからのメッセージ", "今日の映し鏡", "ひとことの気づき"),
    "ko": ("카드의 메시지", "오늘의 비춤", "한마디 알림"),
    "es": ("Mensaje de la carta", "El reflejo de hoy", "Un recordatorio amable"),
    "fr": ("Message de la carte", "Le reflet du jour", "Un doux rappel"),
    "de": ("Botschaft der Karte", "Der heutige Spiegel", "Eine sanfte Erinnerung"),
}
CRISIS_TEXT = {
    "zh": "你不必独自承受这些感受。请立即联系信任的人或专业支持；如有紧迫危险，请联系当地急救服务。你也可以联系希望24热线 400-161-9995。",
    "en": "You do not have to face this alone. Please contact someone you trust or a qualified professional now. In the US or Canada, call or text 988; if you are in immediate danger, call local emergency services.",
    "ja": "ひとりで抱え込まなくて大丈夫です。信頼できる人や専門家に今すぐ相談してください。いのちの電話 0570-783-556（10:00–22:00）、よりそいホットライン 0120-279-338。差し迫った危険がある場合は緊急通報を利用してください。",
    "ko": "혼자 감당하지 않아도 됩니다. 지금 믿을 수 있는 사람이나 전문가에게 연락해 주세요. 자살예방 상담전화 109를 이용할 수 있으며, 즉각적인 위험이 있다면 지역 응급 서비스에 연락하세요.",
    "es": "No tienes que afrontar esto a solas. Habla ahora con alguien de confianza o con un profesional. En España puedes llamar al 024; ante un peligro inmediato, llama al 112 o al número de emergencias local.",
    "fr": "Vous n’avez pas à traverser cela seul·e. Contactez dès maintenant une personne de confiance ou un professionnel. En France, appelez le 3114 ; en cas de danger immédiat, contactez les urgences locales.",
    "de": "Du musst das nicht allein tragen. Bitte wende dich jetzt an eine vertraute Person oder professionelle Hilfe. Telefonseelsorge: 0800 111 0 111 oder 0800 111 0 222. Bei unmittelbarer Gefahr rufe den örtlichen Notdienst.",
}
