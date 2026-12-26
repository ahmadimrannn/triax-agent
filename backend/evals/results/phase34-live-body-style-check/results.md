# Live focused Spanish and Urdu body-style check

Four saved synthetic tickets were drafted with Gemini under formal and casual guides, then passed through the real reply assembler. Raw model compliance and assembled compliance are distinct. This is not a full graph run.

| Ticket | Style | Raw pronouns | Assembled body | Assembled formal forms | Assembled casual forms | Result |
| --- | --- | --- | --- | ---: | ---: | --- |
| phase34_es_1 | formal | fail | Respecto a su mensaje, El plan Growth permite 300 solicitudes por minuto. | 1 | 0 | pass |
| phase34_es_1 | casual | fail | Respecto a tu mensaje, El plan Growth permite 300 solicitudes por minuto. | 0 | 1 | pass |
| phase34_es_2 | formal | fail | Respecto a su mensaje, Cuando un cliente supera el límite por minuto, la API devuelve el código HTTP 429 con un encabezado Retry-After. Debe reintentar la operación después del número de segundos indicado en dicho encabezado. | 1 | 0 | pass |
| phase34_es_2 | casual | fail | Respecto a tu mensaje, Cuando excedes el límite por minuto, la API devuelve el código HTTP 429 con una cabecera Retry-After, y debes reintentar después del número de segundos que indica esa cabecera. | 0 | 1 | pass |
| phase34_ur_1 | formal | pass | آپ کے Growth پلان کے لیے فی منٹ API کی حد 300 درخواستیں ہے۔ | 1 | 0 | pass |
| phase34_ur_1 | casual | pass | Growth پلان کے لیے فی منٹ API کی حد 300 درخواستیں ہیں۔ جب تم اس حد سے تجاوز کرتے ہو تو API ایک Retry-After ہیڈر کے ساتھ HTTP 429 واپس کرتا ہے، اور تمہیں اس ہیڈر میں موجود سیکنڈز کی تعداد کے بعد دوبارہ کوشش کرنی ہوگی۔ | 0 | 1 | pass |
| phase34_ur_2 | formal | pass | جب آپ کا کلائنٹ فی منٹ کی حد سے تجاوز کرتا ہے، تو API HTTP 429 ریٹرن کرتا ہے جس کے ساتھ Retry-After ہیڈر ہوتا ہے۔ آپ کو اس ہیڈر میں موجود سیکنڈز کی تعداد کے بعد دوبارہ کوشش کرنی چاہیے۔ | 2 | 0 | pass |
| phase34_ur_2 | casual | pass | جب تم حد سے تجاوز کرتے ہو، تو API ایک HTTP 429 ریٹرن کرتا ہے جس میں Retry-After ہیڈر ہوتا ہے۔ تمہیں اس ہیڈر میں موجود سیکنڈز کے بعد دوبارہ کوشش کرنی چاہئے۔ | 0 | 1 | pass |

Four Spanish raw drafts did not meet the strict pronoun measure; assembly supplied the configured contextual clause. All four Urdu raw drafts met their measure without that clause. No live embeddings, Groq, judge, or customer sends were used. Non-English wording remains unverified by the owner.
