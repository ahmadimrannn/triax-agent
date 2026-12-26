# Spanish and Urdu body formality

One initial draft per style; failed measures were retried once after one drafter-prompt adjustment. Counts use non-overlapping exact forms in the body only.

| Ticket | Formal body | Formal forms | Casual body | Casual forms | Result |
| --- | --- | ---: | --- | ---: | --- |
| phase34_es_1 | El plan Growth permite 300 solicitudes por minuto. | 0 (retry_formal) | El plan Growth permite 300 solicitudes por minuto. | 0 (retry_casual) | fail |
| phase34_es_2 | Cuando un cliente supera el límite por minuto, la API devuelve HTTP 429 con un encabezado Retry-After. Debe reintentar después del número de segundos indicado en ese encabezado. | 0 (retry_formal) | Cuando excedes el límite por minuto, la API responde con un error HTTP 429 acompañado de una cabecera Retry-After. Debes intentar la solicitud nuevamente después de que transcurran los segundos indicados en esa cabecera. | 0 (retry_casual) | fail |
| phase34_ur_1 | Growth پلان کے لیے فی منٹ API کی حد 300 درخواستیں ہے۔ جب کوئی کلائنٹ فی منٹ کی حد سے تجاوز کرتا ہے، تو API ایک Retry-After ہیڈر کے ساتھ HTTP 429 واپس کرتا ہے۔ آپ کو اس ہیڈر میں موجود سیکنڈز کی تعداد کے بعد دوبارہ کوشش کرنی چاہیے۔ | 1 (initial_formal) | Growth پلان کے لیے فی منٹ API کی حد 300 درخواستیں ہے۔ | 0 (retry_casual) | fail |
| phase34_ur_2 | جب آپ کا کلائنٹ فی منٹ کی حد سے تجاوز کرتا ہے، تو API ایک HTTP 429 خرابی کا کوڈ اور Retry-After ہیڈر واپس کرتا ہے۔ آپ کو اس ہیڈر میں موجود سیکنڈز کی تعداد کے بعد دوبارہ کوشش کرنی چاہیے۔ | 2 (retry_formal) | جب تم حد سے تجاوز کرتے ہو تو API ایک HTTP 429 واپس کرتا ہے جس میں Retry-After ہیڈر ہوتا ہے۔ اس ہیڈر میں موجود سیکنڈز کے بعد دوبارہ کوشش کرو۔ | 1 (retry_casual) | pass |

Spanish formal forms: usted/su; casual: tú/tu/tienes. Urdu formal forms: aap/aapka and آپ/آپ کا; casual: tum/tumhara and تم/تمہارا. Mixed forms fail. These are unverified synthetic examples.
