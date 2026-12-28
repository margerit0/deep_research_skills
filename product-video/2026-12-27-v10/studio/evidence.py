"""Export only the public counters needed for the film. Never export private receipts."""
from pathlib import Path
import json
base=Path(__file__).parent
out=base.parent/'cache'/'test-output'
def get(name):
    return json.loads(next(out.rglob(name)).read_text(encoding='utf8'))
assert get('.last-run.json')['status']=='passed'
a,b=get('super-agent-crash.json'),get('super-agent-answer.json')
assert a['afterRestart']['receipt']['tasks'][0]==a['before']['receipt']['tasks'][0]
assert b['before']==b['after']
def counts(d):
    return {k:d.get(k,0) for k in ('worker-A','worker-B','search-A','search-B')}
def states(t):
    return [z['status'] for z in t]
summary={
    'source':'frontend/tests/submission-api.spec.ts',
    'mode':'固定模型和搜索响应，隔离服务重启，调用按累计次数计数。',
    'crash':{'before':states(a['before']['receipt']['tasks']),'after':states(a['afterRestart']['receipt']['tasks']),
             'counts':[counts(a[key]['calls']) for key in ['before','afterRestart','final']],
             'result':a['final']['state']['research_status']},
    'answer':{'states':[states(b[k]) for k in ['before','after','final']],
              'counts':[counts(b['calls'][k]) for k in ['beforeRestart','afterRestart','final']],
              'reviews':[r['passed'] for r in b['reviews']]},
    'supplement':{}
}
for mode in ['after-write-restart','rejected']:
    v=json.loads(next(out.glob('*'+mode+'/native-evidence.json')).read_text(encoding='utf8'))
    summary['supplement'][mode]={key:v['calls'][key] for key in ['supplement-read','supplement-revision']}
(base/'evidence.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
