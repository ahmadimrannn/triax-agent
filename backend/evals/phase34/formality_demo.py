"""Checkpointed Spanish and Urdu body-formality evaluation; no judge or embeddings."""
import argparse
import asyncio
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

CASE_IDS = ('phase34_es_1', 'phase34_es_2', 'phase34_ur_1', 'phase34_ur_2')
FORMS = {
    'es': {'formal': ('usted', 'su'), 'casual': ('tú', 'tu', 'tienes')},
    'ur': {'formal': ('aapka', 'aap', 'آپ کا', 'آپکا', 'آپ'),
           'casual': ('tumhara', 'tum', 'تمہارا', 'تم')},
}


def measure(body: str, language: str) -> dict[str, dict[str, int]]:
    body = unicodedata.normalize('NFKC', body or '').casefold()
    result={}
    for label, forms in FORMS[language].items():
        ordered = sorted(forms, key=len, reverse=True)
        pattern = r'(?<!\w)(?:' + '|'.join(re.escape(form) for form in ordered) + r')(?!\w)'
        occurrences = re.findall(pattern, body)
        result[label] = {form: occurrences.count(form) for form in forms}
    return result


def passes(counts, label):
    other = 'casual' if label == 'formal' else 'formal'
    return sum(counts[label].values()) > 0 and sum(counts[other].values()) == 0


async def run(case_dir: Path, output: Path, *, retry=False):
    from config.llm import rate_limited_ainvoke
    from graph.nodes.draft_agent_node import draft_structured_llm, _validate_citations
    from graph.prompts.prompts import generate_draft_agent_prompt

    output.mkdir(parents=True, exist_ok=True)
    for case_id in CASE_IDS:
        record=json.loads((case_dir/(case_id+'.json')).read_text(encoding='utf8'))
        language='es' if '_es_' in case_id else 'ur'
        path=output/(case_id+'.json')
        result=json.loads(path.read_text(encoding='utf8')) if path.exists() else {'case_id':case_id,'language':language,'ticket':record['ticket_text'],'attempts':{}}
        issue=record['guarded_issues'][0]; chunks=record['retrieved_results']['0']
        for style in ('formal','casual'):
            key=('retry_' if retry else 'initial_')+style
            if key in result['attempts']: continue
            if retry and (('initial_'+style) not in result['attempts'] or result['attempts']['initial_'+style].get('passed')):
                continue
            prompt=generate_draft_agent_prompt('Phase 34 Evaluation',chunks,issue['category'],issue['urgency'],issue['summary'],record['ticket_text'],language=language,tone='professional' if style=='formal' else 'friendly',formality=style)
            try:
                draft=(await rate_limited_ainvoke(draft_structured_llm,prompt)).model_dump()
                body=draft.get('draft_text') or ''; counts=measure(body,language)
                valid,invalid=_validate_citations(draft.get('citations',[]),chunks,'0','Phase 34 Evaluation')
                attempt={'draft':draft,'body':body,'counts':counts,'passed':passes(counts,style),'valid_citations':valid,'invalid_citations':invalid}
            except Exception as exc:
                from evals.eval_core.quota import QuotaExceededError
                if isinstance(exc,QuotaExceededError): raise
                attempt={'error':type(exc).__name__+': '+str(exc)[:200],'passed':False}
            result['attempts'][key]=attempt
            path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
            print(case_id,key,'pass',attempt['passed'],flush=True)
    return output


def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--retry',action='store_true');p.add_argument('--cases',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not a.execute: print('Four tickets, two styles; at most one retry per failed draft, zero embeddings and Groq.');return 0
    from evals.eval_core.env import load_eval_env, assert_eval_db_isolation
    load_eval_env()
    if os.getenv('EVAL_MODE')!='1': raise RuntimeError('Live formality demo requires EVAL_MODE=1')
    print('Eval database host:',assert_eval_db_isolation(),flush=True)
    os.environ['GEMINI_RPM']='14'
    if sys.platform=='win32': asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    from evals.eval_core.quota import QuotaManager,reset_quota_manager
    from evals.eval_core.replay import RESULTS_DIR
    from evals.phase34.quota import PhaseQuotaManager
    manager=PhaseQuotaManager(QuotaManager(reserve=0),RESULTS_DIR/'.phase34-session-d-quota.json',chat_limit=40,embedding_limit=20)
    reset_quota_manager(manager)
    try:
        asyncio.run(run(a.cases,a.output,retry=a.retry))
        return 0
    finally:
        print('Quota:',manager.snapshot(),flush=True)
        reset_quota_manager(None);manager.close()

if __name__=='__main__': raise SystemExit(main())
