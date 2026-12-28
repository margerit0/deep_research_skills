"""One fixed Mandarin narrator. Mix in 48 kHz float. Keep video streams untouched."""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
from pathlib import Path
import json
import soundfile as sf
import numpy as np
from scipy import signal, ndimage
import pyloudnorm as pyln
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
CACHE=ROOT/'cache'
DUB=CACHE/'dub'
RATE=48000
METER=pyln.Meter(RATE)
SRCS=json.loads((DUB/'timings.json').read_text(encoding='utf8'))
t0=lambda x:round(RATE*x)
db=lambda d:10**(d/20)
def lu(x):
    return METER.integrated_loudness(x)
def stereo(x):
    return np.repeat(x[:,None],2,axis=1) if x.ndim==1 else x
def fade(x,ms=7):
    v=np.sin(np.linspace(0,np.pi/2,t0(ms/1000)))**2
    a=v[:,None] if x.ndim==2 else v
    x[:len(v)]*=a
    x[-len(v):]*=a[::-1]
    return x
def load(name):
    x,r=sf.read(CACHE/name,dtype='float64')
    if r!=RATE:x=signal.resample_poly(x,RATE,r,axis=0)
    return x
def envelope(x):
    # A short lookahead and soft knee keep syllables intact.
    rms=np.sqrt(np.maximum(1e-9,ndimage.uniform_filter1d(x*x,t0(.08))))
    d=20*np.log10(rms)
    reduction=.46*np.logaddexp(0,(d+19)*.7)/.7
    return ndimage.uniform_filter1d(reduction,t0(.065))
def voice(row):
    x=load('dub/utterance-%02d.wav'%row['id'])
    x=signal.sosfilt(signal.butter(2,72,fs=RATE,btype='highpass',output='sos'),x)
    ii=np.flatnonzero(abs(x)>max(.0004,max(abs(x))*.013))
    x=fade(x[max(0,ii[0]-t0(.057)):ii[-1]+t0(.089)])
    x*=db(-19.5-lu(x))
    x*=db(-envelope(x))
    x=stereo(x)
    x*=db(-16.7-lu(x))
    return x
def score(tech):
    m=load('techbed.wav' if tech else 'score.wav')
    # Do not over-amplify quiet bars or room tone.
    blocks=m.reshape(-1,RATE//2,2)
    level=np.sqrt((blocks**2).mean(axis=(1,2)))
    g=ndimage.gaussian_filter1d(20*np.log10(level+1e-6),2.25)
    g=np.clip((-31.3-g)*.78,-7.8,4.3)
    m*=db(np.interp((np.arange(len(m))/RATE)*2,np.arange(len(g))+.5,g))[:,None]
    m*=db(-31.2-lu(m))
    return fade(m,135)
def effect(y,lo,hi,at,level):
    x=fade(load('sfx.wav')[t0(lo):t0(hi)].copy())
    y[t0(at):t0(at)+len(x)]+=x*db(level)/np.max(abs(x))
def mix(segment):
    tech=segment=='tech'
    v=np.zeros((90*RATE,2))
    last=0
    report=[]
    for row in SRCS:
        if row['segment']!=segment:continue
        x=voice(row)
        a,b=row['start'],row['end']
        s=t0(a+np.clip((b-a-len(x)/RATE)/2,-.155,.085))
        assert s>last and s+len(x)<len(v), (s,last,row)
        v[s:s+len(x)]=x
        last=s+len(x)
        report.append([row['id'],round(s/RATE,3),round(last/RATE,3),round(lu(x),2),
                       round(lu(v[t0(a):t0(b)]),2)])
    bg=score(tech)
    # Let the music lift very gently in the longer gaps.
    active=abs(v[:,0]).reshape(-1,480).max(axis=1)>.007
    active=ndimage.maximum_filter1d(active.astype(float),65)
    trim=ndimage.gaussian_filter1d(active,20)
    bg*=db(np.interp(np.arange(len(bg))/480,np.arange(len(trim)),1.6-2.3*trim))[:,None]
    for at in ([21.5,23,44.9,58.1,76.4] if tech else [3.17,18.05,20.9,22.5,31.77,41.29,47.83,61.94,66.18,71.66,78.74]):
        effect(bg,.25,.85,at-.13,-25.5)
    if not tech:
        for at in [14.65,44.64,63.49]:effect(bg,2.13,3.99,at,-32)
        for at in [9.98,22.68,37.18,54.76,72.82,84.76]:effect(bg,5.19,5.88,at,-29)
        for at in [48.36,69.45]:effect(bg,7.48,9.82,at,-29.5)
    full=bg+v
    # Stereo-linked peak control, usually inactive.
    high=ndimage.maximum_filter1d(np.max(abs(full),axis=1),t0(.025))
    control=ndimage.uniform_filter1d(np.minimum(1,.78/np.maximum(.0001,high)),t0(.018))
    full*=control[:,None]
    print(segment,'range',min(r[-1] for r in report),max(r[-1] for r in report),'mix',round(lu(full),2),
          'max amplitude',round(np.max(abs(full)),3),flush=True)
    sf.write(DUB/(segment+'-voice.wav'),v,RATE)
    sf.write(DUB/(segment+'.wav'),full,RATE,subtype='PCM_24')
    (DUB/(segment+'.json')).write_text(json.dumps(report),encoding='utf8')
    return full
def cut(x,a,b,ms):
    return fade(x[t0(a):t0(b)].copy(),ms)
def versions():
    main=mix('main')
    tech=mix('tech')
    original=load('dub/main-voice.wav')
    preview=np.vstack([cut(original,a,b,30) for a,b in [(0,13.85),(58.5,66.4),(69.75,73),(85,90)]])
    bed=fade(score(False)[-30*RATE:].copy(),435)
    bed*=db(-31.7-lu(bed))
    for at in [3.17,17.29,21.53,23.66]:
        effect(bed,.25,.85,at-.13,-26)
    effect(bed,5.19,5.88,9.92,-30)
    effect(bed,2.13,3.99,18.84,-33)
    preview+=bed
    high=ndimage.maximum_filter1d(np.max(abs(preview),axis=1),t0(.025))
    preview*=ndimage.uniform_filter1d(np.minimum(1,.78/np.maximum(.0001,high)),t0(.018))[:,None]
    sf.write(DUB/'short.wav',preview,RATE,subtype='PCM_24')
    long=np.vstack((cut(main,0,73,65),tech,cut(main,73,90,65)))
    sf.write(DUB/'long.wav',long,RATE,subtype='PCM_24')
def export():
    for suffix,track,br in [('','main',256),('-web','main',128),('-trailer','short',192),('-engineering','long',192)]:
        f=f'atlas-v10{suffix}.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-i',str(ROOT/'final'/f),'-i',str(DUB/(track+'.wav')),
                        '-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a',str(br)+'k',
                        '-metadata:s:a:0','language=zho','-movflags','+faststart',str(DUB/f)],check=True)
if __name__=='__main__':
    versions()
    export()
