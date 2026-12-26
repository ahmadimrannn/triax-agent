"""Replay saved model drafts through the real reply assembler without provider calls."""
import argparse
import json
from pathlib import Path

from graph.assembler import assemble_ticket_reply
from evals.phase34.formality_demo import CASE_IDS, measure, passes

STYLES = {
    'es': {'greeting_no_name': 'Hola,', 'sign_off_no_name': 'Saludos', 'required_lines': []},
    'ur': {'greeting_no_name': 'سلام،', 'sign_off_no_name': 'شکریہ', 'required_lines': []},
}


def replay(input_dir: Path):
    records = []
    for case_id in CASE_IDS:
        saved = json.loads((input_dir / (case_id + '.json')).read_text(encoding='utf8'))
        language = saved['language']
        row = {'case_id': case_id, 'language': language, 'styles': {}}
        for style in ('formal', 'casual'):
            attempts = saved['attempts']
            key = 'retry_' + style if 'retry_' + style in attempts else 'initial_' + style
            attempt = attempts[key]
            raw = attempt.get('body') or ''
            config = {'language_styles': {language: STYLES[language]}, 'formality': style}
            errors, hashes = [], []
            reply, _ = assemble_ticket_reply([{'issue_id':'0','intent':'real_issue'}], {'0': {'draft_text':raw}},
                                             {'0':{'decision':'approved'}}, config, language=language,
                                             violations=errors, fingerprints=hashes)
            prefix, suffix = STYLES[language]['greeting_no_name'], STYLES[language]['sign_off_no_name']
            body = (reply or '')[len(prefix):].strip()
            if body.endswith(suffix): body = body[:-len(suffix)].strip()
            counts = measure(body, language)
            row['styles'][style] = {'source_attempt': key, 'raw_body': raw, 'assembled_body': body,
                                    'counts': counts, 'passed': passes(counts, style) and not errors and bool(hashes),
                                    'violations': errors, 'invalid_citations': attempt.get('invalid_citations', [])}
        records.append(row)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    rows = replay(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    for row in rows:
        print(row['case_id'], {style: value['passed'] for style, value in row['styles'].items()})

if __name__ == '__main__': main()
