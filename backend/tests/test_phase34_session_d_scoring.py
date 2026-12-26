from evals.phase34.score_saved import score_result

CASE = {'id': 'x', 'language': 'en', 'lang_verified': True, 'must_contain': ['300'], 'expected_outcome': 'auto_send'}

def test_auto_route_without_send_evidence_is_unknown():
    result = {'assembled_reply': 'The limit is 300 requests per minute.', 'status': 'ok',
              'gate_decision': {'route': 'auto_send'}, 'captured_sends': [], 'raw_response': {'state': {}}}
    score = score_result(CASE, result)
    assert score['actual_outcome'] == 'unknown'
    assert score['passed'] is False

def test_captured_send_counts_even_if_graph_later_errors():
    result = {'assembled_reply': 'The limit is 300 requests per minute.', 'status': 'error',
              'gate_decision': {'route': 'auto_send'}, 'captured_sends': [{'text': 'sent'}]}
    score = score_result(CASE, result)
    assert score['actual_outcome'] == 'auto_send'
    assert score['passed'] is False
