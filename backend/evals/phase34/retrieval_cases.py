"""Twelve answerable retrieval questions in each supported language type."""

from evals.phase34.cases import QUESTIONS

EXTRA_QUESTIONS = {
    "en": ["How many times are failed webhook deliveries retried?", "How long is an export download link valid?",
           "Who can manage workspace billing?", "How long are Growth audit logs retained?",
           "When is a deleted workspace permanently purged?", "What prefix do live API keys use?",
           "How far ahead are planned maintenance notices posted?", "What must be completed before enabling SSO?"],
    "es": ["¿Cuántas veces se reintentan las entregas fallidas de webhook?", "¿Cuánto tiempo es válido el enlace de descarga de una exportación?",
           "¿Quién puede gestionar la facturación del espacio de trabajo?", "¿Cuánto tiempo se conservan los registros de auditoría de Growth?",
           "¿Cuándo se elimina permanentemente un espacio de trabajo borrado?", "¿Qué prefijo tienen las claves API de producción?",
           "¿Con cuánta antelación se publican los avisos de mantenimiento?", "¿Qué debe completarse antes de activar SSO?"],
    "hi": ["असफल webhook डिलीवरी कितनी बार दोहराई जाती है?", "एक्सपोर्ट डाउनलोड लिंक कितने समय तक मान्य रहता है?",
           "वर्कस्पेस की बिलिंग कौन संभाल सकता है?", "Growth के ऑडिट लॉग कितने समय रखे जाते हैं?",
           "हटाया गया वर्कस्पेस हमेशा के लिए कब मिटाया जाता है?", "लाइव API कुंजियों का प्रीफिक्स क्या है?",
           "निर्धारित मेंटेनेंस की सूचना कितने समय पहले दी जाती है?", "SSO चालू करने से पहले क्या पूरा करना जरूरी है?"],
    "ur": ["ناکام webhook ڈیلیوری کتنی بار دوبارہ بھیجی جاتی ہے؟", "ایکسپورٹ کا ڈاؤن لوڈ لنک کتنی دیر کارآمد رہتا ہے؟",
           "ورک اسپیس کی بلنگ کون سنبھال سکتا ہے؟", "Growth کے آڈٹ لاگز کتنی دیر محفوظ رہتے ہیں؟",
           "حذف شدہ ورک اسپیس مستقل طور پر کب ختم ہوتا ہے؟", "لائیو API کلیدوں کا پری فکس کیا ہے؟",
           "طے شدہ مینٹیننس کا نوٹس کتنی دیر پہلے دیا جاتا ہے؟", "SSO فعال کرنے سے پہلے کیا مکمل کرنا ضروری ہے؟"],
    "roman_ur": ["Nakam webhook delivery kitni baar dobara bheji jati hai?", "Export ka download link kitni dair tak valid rehta hai?",
                 "Workspace ki billing kaun sambhal sakta hai?", "Growth ke audit logs kitni dair rakhe jate hain?",
                 "Delete hua workspace hamesha ke liye kab mitaya jata hai?", "Live API keys ka prefix kya hai?",
                 "Planned maintenance ka notice kitni dair pehle diya jata hai?", "SSO enable karne se pehle kya mukammal karna hai?"],
}

EXPECTED = [
    ("api_rate_limits", ["Growth", "300"]), ("api_rate_limits", ["429", "Retry-After"]),
    ("plans_pricing", ["Starter", "$29"]), ("trial_policy", ["14 day", "Growth"]),
    ("webhook_retry_rules", ["6 times", "exponential backoff"]), ("data_export_steps", ["24 hours", "download link"]),
    ("roles_permissions", ["Owners", "billing"]), ("audit_logs", ["90 days", "Growth"]),
    ("data_retention", ["30 days", "purged"]), ("api_auth_keys", ["bp_live_", "Live"]),
    ("status_page", ["72 hours", "maintenance"]), ("onboarding_steps", ["domain verification", "SSO"]),
]


def retrieval_cases():
    return [{"id": f"retrieval_{language}_{index + 1}", "language": language, "question": question,
             "doc": EXPECTED[index][0], "required_chunk_text": EXPECTED[index][1],
             "lang_verified": language == "en"}
            for language in QUESTIONS for index, question in enumerate(QUESTIONS[language] + EXTRA_QUESTIONS[language])]
