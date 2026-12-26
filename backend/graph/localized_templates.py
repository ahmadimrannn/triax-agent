"""Built-in replies; non-English wording has not been owner verified."""

LOCALIZED_TEMPLATES = {
    "en": {
        "greeting": "Thanks for reaching out! How can I help you today?",
        "how_are_you": "I am doing well, thanks for asking. How can I help you today?",
        "thanks": "You are welcome! I am glad I could help.", "goodbye": "Goodbye, and take care!",
        "are_you_a_bot": "I am an AI assistant. A person from the team can step in whenever you need.",
        "out_of_scope": "I can only help with questions about our products and services. Please contact our team if you need something else.",
        "holding_reply": "Thanks for your message. A team member can review this request and follow up with you directly.",
        "clarifying_question": "Could you share a bit more detail about what you need help with?",
        "rejected_issue_line": "We are looking into {summary} and a team member will follow up with you directly.",
    },
    "es": {
        "greeting": "Gracias por escribirnos. ¿En qué podemos ayudarle?",
        "how_are_you": "Estamos bien, gracias. ¿En qué podemos ayudarle?",
        "thanks": "De nada. Nos alegra poder ayudarle.", "goodbye": "Hasta luego. Cuídese.",
        "are_you_a_bot": "Soy un asistente de inteligencia artificial. Una persona del equipo puede ayudarle.",
        "out_of_scope": "Solo podemos ayudarle con nuestros productos y servicios. Contacte con nuestro equipo para otras consultas.",
        "holding_reply": "Gracias por su mensaje. Una persona del equipo revisará su solicitud y se pondrá en contacto con usted.",
        "clarifying_question": "¿Puede compartir más detalles sobre la ayuda que necesita?",
        "rejected_issue_line": "Estamos revisando {summary}. Una persona del equipo se pondrá en contacto con usted.",
    },
    "hi": {
        "greeting": "संपर्क करने के लिए धन्यवाद। हम आपकी कैसे मदद कर सकते हैं?",
        "how_are_you": "हम ठीक हैं, पूछने के लिए धन्यवाद। हम आपकी कैसे मदद कर सकते हैं?",
        "thanks": "आपका स्वागत है। हमें आपकी मदद करके खुशी हुई।", "goodbye": "फिर मिलेंगे। अपना ध्यान रखें।",
        "are_you_a_bot": "मैं एक एआई सहायक हूँ। जरूरत पड़ने पर हमारी टीम का व्यक्ति मदद कर सकता है।",
        "out_of_scope": "हम केवल अपने उत्पादों और सेवाओं के बारे में मदद कर सकते हैं। अन्य सवालों के लिए हमारी टीम से संपर्क करें।",
        "holding_reply": "आपके संदेश के लिए धन्यवाद। हमारी टीम का व्यक्ति आपके अनुरोध की समीक्षा करके आपसे संपर्क करेगा।",
        "clarifying_question": "आपको किस बारे में मदद चाहिए, कृपया थोड़ा और बताएँ?",
        "rejected_issue_line": "हम {summary} की समीक्षा कर रहे हैं। हमारी टीम का व्यक्ति आपसे संपर्क करेगा।",
    },
    "ur": {
        "greeting": "رابطہ کرنے کا شکریہ۔ ہم آپ کی کیا مدد کر سکتے ہیں؟",
        "how_are_you": "ہم خیریت سے ہیں، پوچھنے کا شکریہ۔ ہم آپ کی کیا مدد کر سکتے ہیں؟",
        "thanks": "آپ کا خیر مقدم ہے۔ آپ کی مدد کر کے خوشی ہوئی۔", "goodbye": "خدا حافظ، اپنا خیال رکھیے۔",
        "are_you_a_bot": "میں ایک اے آئی معاون ہوں۔ ضرورت پر ہماری ٹیم کا فرد مدد کر سکتا ہے۔",
        "out_of_scope": "ہم صرف اپنی مصنوعات اور خدمات سے متعلق مدد کر سکتے ہیں۔ دوسرے سوالات کے لیے ہماری ٹیم سے رابطہ کریں۔",
        "holding_reply": "آپ کے پیغام کا شکریہ۔ ہماری ٹیم کا فرد آپ کی درخواست کا جائزہ لے کر آپ سے رابطہ کرے گا۔",
        "clarifying_question": "براہ کرم بتائیں آپ کو کس بارے میں مزید مدد چاہیے؟",
        "rejected_issue_line": "ہم {summary} کا جائزہ لے رہے ہیں۔ ہماری ٹیم کا فرد آپ سے رابطہ کرے گا۔",
    },
    "roman_ur": {
        "greeting": "Rabita karne ka shukriya. Hum aap ki kya madad kar sakte hain?",
        "how_are_you": "Hum theek hain, poochne ka shukriya. Hum aap ki kya madad kar sakte hain?",
        "thanks": "Aap ka khair maqdam hai. Aap ki madad karke khushi hui.", "goodbye": "Khuda hafiz, apna khayal rakhiye.",
        "are_you_a_bot": "Main AI madadgar hoon. Zaroorat par hamari team ka fard madad kar sakta hai.",
        "out_of_scope": "Hum sirf apne products aur services ke baare mein madad kar sakte hain. Doosre sawalon ke liye team se rabita karein.",
        "holding_reply": "Aap ke paigham ka shukriya. Hamari team ka fard aap ki darkhwast dekh kar rabita karega.",
        "clarifying_question": "Barae meherbani batayein aap ko kis baare mein madad chahiye?",
        "rejected_issue_line": "Hum {summary} ka jaiza le rahe hain. Hamari team ka fard aap se rabita karega.",
    },
}


def templates_for(language: str) -> dict[str, str]:
    if language not in LOCALIZED_TEMPLATES:
        raise ValueError("language_unsure")
    return dict(LOCALIZED_TEMPLATES[language])
