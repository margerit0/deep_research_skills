"""Deterministic local Mandarin narration. Each utterance is one inference."""
from pathlib import Path
from pypinyin.style._utils import get_initials, get_finals
import numpy as np
import onnxruntime as ort
import soundfile as sf
import re

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'cache'
DUB = BASE/'dub'
DUB.mkdir(exist_ok=True)
MODEL = BASE/'kokoro-multi-lang-v1_1'
phones = dict(zip('b p m f d t n l g k h j q x zh ch sh r z c s'.split(),'ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙ',strict=True))
phones.update(dict(zip('a o e ie ai ei ao ou an en ang eng er i u ü ii iii üe ia ian iang iao in ing iong iou ong ua uai uan uang uei uen ueng uo üan ün'.split(),'ㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦㄧㄨㄩㄭ十月压言阳要阴应用又中穵外万王为文瓮我元云',strict=True)))
phones['']=''
def phonemes(line):
    def syllable(s):
        word, tone = s[1],s[2]
        onset = get_initials(word,True)
        rime = get_finals(word,True)
        if rime=='i' and onset in ['z','c','s']: rime='ii'
        if rime=='i' and onset in ['zh','ch','sh','r']: rime='iii'
        return phones[onset]+phones[rime]+tone
    return re.sub('([a-zü]+)([1-5])',syllable,line.strip().replace(' ','/')).replace(',/',', ')
vocab={s[0]:int(s[2:]) for s in (MODEL/'tokens.txt').read_text(encoding='utf8').splitlines() if len(s)>2}
styles=np.fromfile(MODEL/'voices.bin',dtype='<f4').reshape(103,510,256)
opt=ort.SessionOptions()
opt.intra_op_num_threads=4
opt.inter_op_num_threads=1
opt.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_ALL
synth=ort.InferenceSession(str(MODEL/'model.onnx'),sess_options=opt,providers=['CPUExecutionProvider'])
def speak(line,sid=81,rate=1.,index=53):
    ph=phonemes(line)
    tokens=[0]+[vocab[x] for x in ph]+[0]
    x=synth.run(['audio'],dict(tokens=np.array([tokens],np.int64),style=styles[sid,index][None,:],speed=np.array([rate],np.float32)))[0].flatten()
    ii=np.flatnonzero(np.abs(x)>max(.0005,np.max(np.abs(x))*.004))
    return x[max(0,ii[0]-1100):ii[-1]+2100]
if __name__=='__main__':
    phrases=['bao4gao4 shuo1, tuan2dui4ban3 zhi1chi2 ling2shu4ju4 liu2cun2.', 'que4ren4 fan4wei2 hou4, san1wei4 yan2jiu1yuan2 fen1tou2 cha2zhao3 guan1fang1 zi1liao4.', 'xing1tu2 gong1zuo4tai2, rang4 mei3yi2fen4 yan2jiu1, dou1 jing1de5qi3 zhui1wen4.']
    for sid in [68,69,79,81,63,89]:
        tracks=[]
        for p in phrases:
            a=speak(p,sid,1.04)
            print(sid,round(len(a)/24000,2),flush=True)
            tracks.extend([a*.1/np.std(a),np.zeros(7000)])
        sf.write(DUB/f'speaker{sid}.wav',np.concatenate(tracks),24000)
