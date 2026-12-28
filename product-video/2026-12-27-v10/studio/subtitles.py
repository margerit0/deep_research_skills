from pathlib import Path
import json
base=Path(__file__).resolve().parent
def lines(file):
    for origin,_,cues in json.loads((base/file).read_text(encoding='utf8')):
        for start,end,line in cues:
            yield origin+start,origin+end,line
def mark(t):
    ms=round(t*1000)
    return f'00:{ms//60000:02}:{ms//1000%60:02},{ms%1000:03}'
def save(file,cues):
    prev=0
    output=[]
    for index,(a,b,text) in enumerate(cues,1):
        assert a>=prev and b>a
        prev=b
        output.append(f'{index}\n{mark(a)} --> {mark(b)}\n{text}\n')
    (base.parent/'final'/file).write_text('\n'.join(output),encoding='utf8')
main=list(lines('cues.json'))
save('narration.zh.srt',main)
extra=[(a+73,b+73,s) for a,b,s in lines('engineering.json')]
save('engineering.zh.srt',[x for x in main if x[0]<73]+extra+[(a+90,b+90,s) for a,b,s in main if a>=73])
trailer=[]
offset=0
for start,end in [(0,13.85),(58.5,66.4),(69.75,73),(85,90)]:
    trailer.extend((a-start+offset,min(b,end)-start+offset,text) for a,b,text in main if start<=a<end)
    offset+=end-start
save('trailer.zh.srt',trailer)
