# Session C body style demonstration

Ticket: What happens after an HTTP 429 API limit error?

| Measurement | Formal | Casual |
| --- | --- | --- |
| Draft body | When a client exceeds the per-minute limit, the API returns HTTP 429 with a Retry-After header. You should retry after the number of seconds specified in that header. | When a client exceeds the per-minute limit, the API returns HTTP 429 with a Retry-After header. You can retry after the number of seconds in that header. |
| Body words | 28 | 27 |
| Contractions | [] | [] |
| Style violations | [] | [] |
| Invalid citations | [] | [] |

The bodies differ by wording and one word; neither uses a contraction despite the casual instruction. These measurements do not establish perceived tone quality. The first ticket produced identical eight-word bodies under both guides; its saved result is retained alongside this example.
