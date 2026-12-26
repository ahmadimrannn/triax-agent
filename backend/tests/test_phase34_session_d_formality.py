import pytest
from evals.phase34.formality_demo import measure, passes

@pytest.mark.parametrize(('lang','formal','casual'),[
    ('es','Usted puede revisar su cuenta.','Tú tienes acceso en tu cuenta.'),
    ('ur','آپ کا اکاؤنٹ تیار ہے۔','تم اپنا اکاؤنٹ دیکھو، تمہارا تیار ہے۔'),
    ('ur','Aap apna account dekhein, aapka account hai.','Tum apna account dekho, tumhara hai.'),
])
def test_body_pronouns_are_measured_exactly(lang,formal,casual):
    assert passes(measure(formal,lang),'formal')
    assert passes(measure(casual,lang),'casual')
    assert not passes(measure('Growth 300 HTTP 429',lang),'formal')
    assert not passes(measure('Growth 300 HTTP 429',lang),'casual')

def test_mixed_formality_does_not_pass():
    assert not passes(measure('Usted y tú tienen acceso.', 'es'), 'formal')

@pytest.mark.parametrize(('language','formal','casual'), [('es','usted or su','tú, tu, or tienes'),('ur','aap/aapka','tum/tumhara')])
def test_explicit_formality_prompts_use_requested_pronouns(language, formal, casual):
    from graph.prompts.prompts import generate_draft_agent_prompt
    args=('Team', [], 'usage', 'low', 'Question', 'Question')
    formal_prompt=generate_draft_agent_prompt(*args,language=language,formality='formal')
    casual_prompt=generate_draft_agent_prompt(*args,language=language,formality='casual')
    assert formal in formal_prompt and casual in casual_prompt
    assert 'reply body address the customer' in formal_prompt
    assert 'reply body address the customer' in casual_prompt

def test_overlapping_urdu_forms_are_not_double_counted():
    counts = measure('آپ کا کھاتہ اور آپ کا پیغام', 'ur')
    assert counts['formal']['آپ کا'] == 2
    assert counts['formal']['آپ'] == 0
