from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from graph.assembler import assemble_ticket_reply, validate_assembled_reply
from graph.body_formality import address_forms

STYLES = {
    'es': {'greeting_no_name': 'Hola,', 'sign_off_no_name': 'Saludos', 'required_lines': []},
    'ur': {'greeting_no_name': 'سلام،', 'sign_off_no_name': 'شکریہ', 'required_lines': []},
}
BODIES = {'es': 'El plan Growth permite 300 solicitudes por minuto.', 'ur': 'Growth پلان کی حد 300 درخواستیں فی منٹ ہے۔'}


def assemble(language, formality, text, **changes):
    cfg = {'language_styles': {language: STYLES[language]}, 'formality': formality, 'max_reply_words': 250, 'banned_words': [], **changes}
    errors, hashes = [], []
    reply, _ = assemble_ticket_reply([{'issue_id': '0', 'intent': 'real_issue'}], {'0': {'draft_text': text}},
                                     {'0': {'decision': 'approved'}}, cfg, language=language, violations=errors, fingerprints=hashes)
    return reply, errors, hashes, cfg


@pytest.mark.parametrize('language', ['es', 'ur'])
def test_real_assembler_provides_distinct_address_when_model_omits_it(language):
    formal, f_errors, f_hashes, f_cfg = assemble(language, 'formal', BODIES[language])
    casual, c_errors, c_hashes, c_cfg = assemble(language, 'casual', BODIES[language])
    assert not f_errors and not c_errors and f_hashes and c_hashes
    assert BODIES[language] in formal and BODIES[language] in casual
    assert formal != casual
    assert sum(address_forms(formal, language)['formal'].values()) > 0
    assert sum(address_forms(casual, language)['casual'].values()) > 0
    assert validate_assembled_reply(formal, language, f_cfg) == []
    assert validate_assembled_reply(casual, language, c_cfg) == []


@pytest.mark.parametrize(('language', 'style', 'text'), [
    ('es', 'formal', 'Tu plan Growth permite 300 solicitudes.'),
    ('es', 'casual', 'Su plan Growth permite 300 solicitudes.'),
    ('ur', 'formal', 'تمہارا Growth پلان 300 درخواستیں دیتا ہے۔'),
    ('ur', 'casual', 'آپ کا Growth پلان 300 درخواستیں دیتا ہے۔'),
])
def test_opposite_address_form_is_held_not_rewritten(language, style, text):
    reply, errors, hashes, _ = assemble(language, style, text)
    assert text in reply
    assert 'formality_mismatch' in errors and not hashes


def test_address_clause_is_checked_for_banned_words_and_length():
    _, errors, hashes, _ = assemble('es', 'formal', BODIES['es'], banned_words=['respecto'])
    assert 'banned_word' in errors and not hashes
    _, errors, hashes, _ = assemble('es', 'formal', BODIES['es'], max_reply_words=3)
    assert 'over_length' in errors and not hashes


def test_neutral_formality_does_not_add_address():
    reply, errors, _, _ = assemble('es', 'neutral', BODIES['es'])
    assert not errors and 'Respecto a su mensaje,' not in reply


def test_preassembled_missing_address_is_held():
    cfg = {'language_styles': {'es': STYLES['es']}, 'formality': 'formal'}
    errors = validate_assembled_reply('Hola,\n\nEl plan Growth permite 300 solicitudes.\n\nSaludos', 'es', cfg)
    assert 'formality_missing' in errors

@pytest.mark.asyncio
async def test_auto_gate_assembles_a_formal_spanish_body(monkeypatch):
    from unittest.mock import Mock
    from graph.nodes import confidence_gate_node
    cfg = {'language_styles': {'es': STYLES['es']}, 'enabled_languages': ['es'],
           'auto_send_non_english': True, 'formality': 'formal'}
    monkeypatch.setattr(confidence_gate_node, 'gate_node', lambda _: {'gate_decision': {'route': 'auto_send', 'reasons': []}})
    monkeypatch.setattr(confidence_gate_node, 'langfuse', Mock())
    state = {'identity_level': 'verified', 'language': 'es', 'language_unsure': False, 'ticket_text': '¿Cuál es el límite?', 'tenant_config': cfg,
             'issues': [{'issue_id': '0', 'intent': 'real_issue'}], 'draft_results': [{'issue_id': '0', 'draft_text': BODIES['es']}]}
    result = await confidence_gate_node.confidence_gate_node(state)
    assert result['gate_decision']['route'] == 'auto_send'
    assert 'Respecto a su mensaje, ' + BODIES['es'] in result['final_reply_text']
    assert BODIES['es'] in result['final_reply_text']
    assert result['gate_decision']['draft_hash']


@pytest.mark.asyncio
async def test_reviewer_edit_with_opposite_formality_is_rejected(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from api.dashboard_routes import decide_review_item, DashboardDecisionRequest
    from config.tenant_config import TenantConfig
    from services import review_service
    tenant_id, ticket_id = uuid4(), uuid4()
    style = {'greeting': 'Hola {name},', 'greeting_no_name': 'Hola,', 'sign_off': 'Saludos',
             'sign_off_no_name': 'Saludos', 'required_lines': []}
    cfg = TenantConfig(enabled_languages=['es'], language_styles={'es': style}, formality='formal')
    monkeypatch.setattr(review_service, 'get_ticket_send_claim', AsyncMock(return_value=None))
    monkeypatch.setattr(review_service, '_pending_proposals', AsyncMock(return_value=[{'issue_id': '0', 'draft_text': BODIES['es'], 'turn_id': None, 'turn_revision': None}]))
    monkeypatch.setattr(review_service, 'get_tenant_config', AsyncMock(return_value=cfg))
    monkeypatch.setattr(review_service, '_review_language', AsyncMock(return_value='es'))
    monkeypatch.setattr(review_service, 'get_issue_decisions', AsyncMock(return_value={}))
    save = AsyncMock()
    monkeypatch.setattr(review_service, 'upsert_issue_decision', save)
    request = DashboardDecisionRequest(issue_id='0', action='approve', edited_text='Tu plan Growth permite 300 solicitudes.')
    with pytest.raises(HTTPException) as exc:
        await decide_review_item(SimpleNamespace(), ticket_id, request, SimpleNamespace(tenant_id=tenant_id, email='reviewer@example.test'))
    assert exc.value.status_code == 422 and 'formality_mismatch' in exc.value.detail
    save.assert_not_awaited()


def test_required_line_with_opposite_formality_is_held_before_hash():
    style = {**STYLES['es'], 'required_lines': ['Estamos aquí para ayudarte con tu cuenta.']}
    cfg = {'language_styles': {'es': style}, 'formality': 'formal'}
    errors, hashes = [], []
    assemble_ticket_reply([{'issue_id':'0'}], {'0':{'draft_text': BODIES['es']}}, {'0':{'decision':'approved'}}, cfg,
                          language='es', violations=errors, fingerprints=hashes)
    assert 'formality_mismatch' in errors and not hashes

def test_four_saved_tickets_replay_through_real_assembler():
    from pathlib import Path
    from evals.phase34.replay_body_formality import replay
    path = Path(__file__).resolve().parents[1] / 'evals/results/phase34-session-d/formality'
    rows = replay(path)
    assert len(rows) == 4
    for row in rows:
        for style in ('formal', 'casual'):
            result = row['styles'][style]
            assert result['passed'] is True, (row['case_id'], style, result['violations'])
            assert result['raw_body'] in result['assembled_body']
