"""Audit saved records explicitly labeled English; no model calls or raw text output."""
import argparse
import collections
import json
from pathlib import Path
from graph.language import latin_language_conflict


def scan(golden: Path, results: Path):
    findings = []
    records = []
    errors = []
    for path in results.rglob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf8'))
        except (OSError, ValueError):
            errors.append(str(path)); continue
        if not isinstance(data, dict):
            continue
        raw = data.get('raw_response') if isinstance(data.get('raw_response'), dict) else {}
        state = raw.get('state') if isinstance(raw.get('state'), dict) else {}
        language = state.get('language') or data.get('detected_language') or data.get('language')
        ticket = data.get('ticket') if isinstance(data.get('ticket'), dict) else {}
        text = data.get('ticket_text') or raw.get('ticket_text') or ticket.get('body') or state.get('ticket_text')
        if language == 'en' and isinstance(text, str):
            records.append((data.get('case_id') or data.get('id') or path.stem, str(path), text))
            match = latin_language_conflict(text, language)
            if match: findings.append({'case_id': records[-1][0], 'path': str(path), 'markers': match})
    by_id = collections.defaultdict(list)
    for case_id, path, text in records: by_id[case_id].append((path, text))
    golden_total=0; labeled=0; golden_findings=[]
    for line in golden.read_text(encoding='utf8').splitlines():
        if not line.strip(): continue
        row=json.loads(line); golden_total+=1
        label=(row.get('ticket') or {}).get('language') or row.get('language')
        if label == 'en':
            labeled+=1; matches=latin_language_conflict((row.get('ticket') or {}).get('body') or '', 'en')
            if matches: golden_findings.append({'case_id': row['id'], 'markers':matches})
        elif not label and row.get('id') in by_id:
            labeled+=1; matches=latin_language_conflict((row.get('ticket') or {}).get('body') or '', 'en')
            if matches: golden_findings.append({'case_id':row['id'],'markers':matches})
    return {'result_records_labeled_en':len(records), 'result_holds':len(findings), 'result_findings':findings,
            'golden_total':golden_total,'golden_en_labeled_or_matched':labeled,'golden_holds':len(golden_findings),
            'golden_findings':golden_findings,'read_errors':errors}


def main():
    p=argparse.ArgumentParser();p.add_argument('golden',type=Path);p.add_argument('results',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args(); result=scan(a.golden,a.results);a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in {'result_findings','golden_findings','read_errors'}}))
    print('unreadable JSON files:',len(result['read_errors']))

if __name__=='__main__': main()
