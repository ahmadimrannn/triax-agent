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
