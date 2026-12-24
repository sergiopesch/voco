"""final.py P N: the frozen product code on the fresh set (other sentences and voices), through its own worker classes and Rust's test binary.
For each recording: the fix, then the same words said to the text as wanted, and to another item's text (every second one)."""
import sys,os,json,time; P,N=int(sys.argv[1]),int(sys.argv[2]); sys.path[:0]=['/tmp/team/out/hear/build/speech','/tmp/team/out/hear/rl']
os.chdir('/tmp/team/out/hear/rl'); os.environ['NEMO_SPEECH_CPU_THREADS']=os.environ.get('TH','3')
import fresh; from fresh import *; import numpy as np
sys.path.insert(0,'/tmp/team/out/hear/build/speech')
from adapters import Nemotron; from spelling import Spelling
import importlib.util
sp=importlib.util.spec_from_file_location('ev','/home/claude/wt/hear/scripts/evaluate-fix-speech.py'); E=importlib.util.module_from_spec(sp); sp.loader.exec_module(E)
B=Spelling().converter('british'); brit=lambda x:B.final(x,[]); R=E.Shipped('/tmp/team/out/hear/build/fixrule'); M=Nemotron(6)
I=list(IT0.items()); out=f'/tmp/team/out/hear/r/res/final-{P}.jsonl'; done={json.loads(l)['id'] for l in open(out)} if os.path.exists(out) else set(); w=open(out,'a'); m=-1
def hear(a,typed):
    q=R.ask(typed); M.start(q['lean'],.5,(q['fix']['words'],q['fix']['near'])); assert M.searching
    for i in range(0,len(a),1600): M.push(a[i:i+1600],16000)
    r={}; M.push(np.zeros(8960,np.float32),16000); r['app']=brit(M.last)
    t=time.time(); M.push(np.zeros(8960,np.float32),16000); r['greedy2']=brit(M.last); H=[[brit(x),s,f] for x,s,f in M.heard()]
    for k in('app','greedy2'): r[k]=[r[k],R.ask(typed,dict(text=r[k]))['decided']]
    d=R.ask(typed,dict(text=r['greedy2'][0],hearings=H)); r['new']=[d['chosen'],d['decided']]; r['hearings']=H[:6]; return r
for k,i in enumerate(I):
    S=styles(i)
    if len(i['typed'].split())>12: S['sentence']=' '.join((i['L'][-6:]+[i['right']]+i['R'][:6]))
    for q,st in enumerate(ST):
        if st not in S: continue
        m+=1
        if m%N!=P: continue
        v=(k+q)%6; voice,ls,snr=REP[v]; spk=h(i['id'],'fresh',v)%NS[voice]; id=f"{i['id']}|{st}"
        a=noisy(np.concatenate([np.zeros(4800,np.float32),synth(S[st],voice,spk,ls),np.zeros(4000,np.float32)]),snr,h(i['id'],st))
        o=I[(k*7+13)%len(I)]; o=I[(k+1)%len(I)] if o is i else o
        J=[('fix',i['typed'])]
        if (k+q)%2==0:
            if st not in('not','notrev','change','replace'): J.append(('same',i['wanted']))
            J.append(('other',o['typed']))
        for kind,t in J:
            if f'{kind}|{id}' in done: continue
            w.write(json.dumps(dict(id=f'{kind}|{id}',kind=kind,said=S[st],typed=t,wanted=i['wanted'] if kind!='other' else t,**hear(a,t)))+'\n'); w.flush()
