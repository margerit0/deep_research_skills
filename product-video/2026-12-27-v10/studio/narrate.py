"""Check the reading sheet against both storyboards and synthesize whole sentences."""
from mandarin import *
import json, sys
SID=81
INDEX=53
RATE=1.10
if __name__=='__main__':
    scripts=[]
    for name in ('cues','engineering'):
        cuts=json.loads((HERE/(name+'.json')).read_text(encoding='utf-8'))
        scripts.append([(s+a,s+b,text) for s,_,rows in cuts for a,b,text in rows])
    readings=(HERE/'reading.txt').read_text(encoding='utf-8').strip().splitlines()
    rows=[]
    for i,((a,b,text),ph) in enumerate(zip(scripts[0]+scripts[1],readings,strict=True),1):
        assert len(re.findall('[一-鿿]',text))==len(re.findall('[1-5]',ph)),(i,text,ph)
        assert set(phonemes(ph))<=set(vocab)
        rows.append(dict(id=i,start=round(a,3),end=round(b,3),text=text,reading=ph,segment='main' if i<=len(scripts[0]) else 'tech'))
    (DUB/'timings.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1),encoding='utf8')
    for row in rows:
        i,ph=row['id'],row['reading']
        goal=row['end']-row['start']
        if len(sys.argv)>1 and str(i) not in sys.argv[1:]:continue
        path=DUB/f'utterance-{i:02}.wav'
        key=f'{ph}/{SID}/{INDEX}/{RATE}'
        if path.exists() and path.with_suffix('.key').exists() and path.with_suffix('.key').read_text(encoding='utf8')==key:
            continue
        x=speak(ph,SID,RATE,INDEX)
        duration=len(x)/24000
        speed=RATE
        if duration>goal+.10 or duration<goal-.24:
            speed=float(np.clip(RATE*(duration/(goal+.025))**.98,1.015,1.245))
            if abs(speed-RATE)>.012:x=speak(ph,SID,speed,INDEX)
        print(i, row['text'],round(speed,3),round(len(x)/24000,2),'window',round(goal,2),flush=True)
        sf.write(path,x,24000,subtype='FLOAT')
        path.with_suffix('.key').write_text(key,encoding='utf8')
