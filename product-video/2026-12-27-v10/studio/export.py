"""Assemble web, trailer and interview editions from rendered segments."""
import subprocess as sp
import sys
import os
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])

def ff(*args):
    sp.run(['ffmpeg','-y','-v','error',*args],check=True)
def mux(src,out,rate,title,concat=False):
    ff(*(['-f','concat','-safe','0'] if concat else []),'-i',src,'-i','studio/media/mix.wav','-map','0:v','-map','1:a',
       '-c:v','copy','-c:a','aac','-b:a',rate,'-movflags','+faststart','-metadata','title=星图工作台 · '+title,out)
def edits(source,segments,out,title,rate):
    filters=[]
    for i,(start,end) in enumerate(segments):
        p='start='+str(start)+':end='+str(end)
        filters.append(f'[0:v]trim={p},setpts=PTS-STARTPTS[v{i}]')
    items=''.join(f'[v{i}]' for i in range(len(segments)))
    filters.append(f'{items}concat=n={len(segments)}:v=1:a=0[v]')
    ff('-i',source,'-i','studio/media/trailer.wav','-filter_complex',';'.join(filters),'-map','[v]','-map','1:a','-threads','10','-c:v','libx264','-preset','fast','-crf',rate,'-c:a','aac','-b:a','192k','-metadata','title=星图工作台 · '+title,'-movflags','+faststart',out)
main='final/atlas-v10.mp4'
if 'main' in sys.argv:
    mux('cache/parts.txt',main,'256k','让每一份研究都经得起追问',True)
    if not Path('cache/small.mp4').exists() or Path('cache/parts.txt').stat().st_mtime>Path('cache/small.mp4').stat().st_mtime:
        for i in [1,2]:
            ff('-i',main,'-vf','fps=30','-c:v','libx264','-b:v','692k','-threads','10','-preset','medium','-passlogfile','cache/web-pass','-pass',str(i),'-an',*(['-f','null',os.devnull] if i==1 else ['cache/small.mp4']))
    mux('cache/small.mp4','final/atlas-v10-web.mp4','128k','产品演示')
    edits(main,[(0,13.85),(58.5,66.4),(69.75,73),(85,90)],'final/atlas-v10-trailer.mp4','选型报告里的引用靠谱吗？','20')
if 'extended' in sys.argv:
    ff('-i',main,'-f','concat','-safe','0','-i','cache/tech-parts.txt','-i','studio/media/engineering.wav',
       '-filter_complex','[0:v]trim=end=73,fps=30,setpts=PTS-STARTPTS[v0];[0:a]atrim=end=73,asetpts=PTS-STARTPTS,afade=t=out:st=72.88:d=0.12[a0];[0:v]trim=start=73,setpts=PTS-STARTPTS,fps=30[v2];[0:a]atrim=start=73,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.14[a2];[v0][a0][1:v][2:a][v2][a2]concat=n=3:v=1:a=1[v][a]',
       '-map','[v]','-map','[a]','-c:v','libx264','-preset','fast','-threads','12','-crf','19','-c:a','aac','-b:a','192k','-movflags','+faststart','-metadata','title=星图工作台 · 任务恢复与证据核验','final/atlas-v10-engineering.mp4')
