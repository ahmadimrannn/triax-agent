from unittest.mock import Mock
import pytest
from graph.language import latin_language_conflict, select_language
from graph.nodes import confidence_gate_node

SPANISH = ["Hola necesito ayuda con mi cuenta", "Gracias quiero resolver este error", "Tengo un problema, por favor ayuda", "Cuando necesito ayuda con mi cuenta", "Hola, quiero soporte por favor"]
ROMAN = ["Mujhe mera account chahiye", "Aap kaise madad kar sakte hain", "Mera paisa nahi aaya, paise bhej", "Kya mujhe support chahiye", "Aap mera issue nahi samajhte"]
ENGLISH = ["Please help with my account", "My API is returning HTTP 429", "What is the price for the plan?", "Can you send the invoice?", "I need to reset my password", "How do I configure webhooks?", "The system says access denied", "Your support team was helpful", "Where can I find my order?", "The customer sent a message"]

@pytest.mark.parametrize('text', SPANISH + ROMAN)
@pytest.mark.asyncio
async def test_two_distinct_markers_hold_mislabeled_english(monkeypatch, text):
    assert latin_language_conflict(text, 'en')
    assert select_language(text, 'en', False) == (None, False)
    monkeypatch.setattr(confidence_gate_node, 'gate_node', lambda _: {'gate_decision': {'route':'auto_send','reasons':[]}})
    monkeypatch.setattr(confidence_gate_node, 'langfuse', Mock())
    result = await confidence_gate_node.confidence_gate_node({'language':'en','language_unsure':False,'ticket_text':text,'tenant_config':{}})
    assert result['gate_decision']['route'] == 'human_review'
    assert 'language_unsure' in result['gate_decision']['reasons']

@pytest.mark.parametrize('text', ENGLISH)
def test_english_messages_untouched(text):
    assert not latin_language_conflict(text, 'en')
    assert select_language(text, 'en', False) == ('en', True)

def test_repeated_marker_does_not_reach_threshold():
    assert not latin_language_conflict('hola hola hola', 'en')
    assert not latin_language_conflict('hola mujhe', 'en')

@pytest.mark.asyncio
async def test_mislabeled_spanish_is_blocked_at_send_boundary():
    from graph.assembler import message_fingerprint
    from graph.nodes.auto_send import auto_send_node
    reply = 'Hi there,\n\nPlease review the account.\n\nBest regards,\nSupport Team'
    state = {'ticket_text': 'Hola necesito ayuda con mi cuenta', 'language': 'en',
             'tenant_config': {}, 'final_reply_text': reply,
             'gate_decision': {'route': 'auto_send', 'reasons': [], 'draft_hash': message_fingerprint(reply)}}
    result = await auto_send_node(state)
    assert result == {'outbound_blocked': 'language_unsure', 'outbound_sent': False}
