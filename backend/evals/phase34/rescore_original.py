"""Rescore original saved language cases; no model calls and no reply reconstruction."""
import argparse,json
from pathlib import Path
from evals.phase34.cases import language_cases
from evals.phase34.score_saved import score_result

def rescore(case_dir: Path, old_summary: Path):
    old={r['case_id']:r for r in json.loads(old_summary.read_text(encoding='utf8'))}
    rows=[]
    for case in language_cases():
        path=case_dir/(case['id']+'.json')
        if not path.exists():
            rows.append({'case_id':case['id'],'language':case['language'],'detected_language':None,'reply_language_ok':None,'facts_ok':None,'outcome':'error','passed':False,'reason':'saved record missing','original_pass':old.get(case['id'],{}).get('passed')});continue
        result=json.loads(path.read_text(encoding='utf8'))
        state=((result.get('raw_response') or {}).get('state') or {})
        score=score_result(case,result)
        status=result.get('status')
        if status!='ok' and not result.get('captured_sends'):
            outcome='error'; reason='provider or graph error: '+str(result.get('error') or 'unknown')[:120]
        elif score['actual_outcome']=='unknown':
            outcome='unknown'; reason='no captured send or known hold'
        else:
            outcome='sent' if score['actual_outcome']=='auto_send' else 'held'
            reasons=[]
            if score['language_correct'] is not True: reasons.append('reply language mismatch or undetermined')
            if score['missing_facts']: reasons.append('missing facts: '+', '.join(score['missing_facts']))
            if score['actual_outcome']!=case['expected_outcome']: reasons.append('outcome differs from expectation')
            reason='; '.join(reasons) or 'all checks passed'
        rows.append({'case_id':case['id'],'language':case['language'],'detected_language':state.get('language'),
                     'reply_language_ok':score['language_correct'] if outcome != 'error' else None,'facts_ok':not bool(score['missing_facts']) if outcome != 'error' else None,
                     'outcome':outcome,'passed':score['passed'] and status == 'ok' and outcome not in {'unknown','error'},'reason':reason,
                     'original_pass':old.get(case['id'],{}).get('passed')})
    return rows

def main():
    parser=argparse.ArgumentParser();parser.add_argument('cases',type=Path);parser.add_argument('original',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args(); rows=rescore(args.cases,args.original);args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    for row in rows: print(json.dumps(row,ensure_ascii=True))
if __name__=='__main__': main()
