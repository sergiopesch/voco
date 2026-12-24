"""Real model, local subprocess, bounded protocol/lifecycle checks."""
import base64
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
import time
import sys
import numpy as np
ROOT=Path(__file__).resolve().parent


def run(output, fixtures=ROOT.parents[1]/'tests/fixtures/speech'):
    output.mkdir(parents=True, exist_ok=True)
    results=[]
    with tempfile.TemporaryDirectory() as state:
        with (output/'worker-protocol.stderr').open('w') as errors:
            child=subprocess.Popen([sys.executable,str(ROOT/'stream_worker.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,env={**os.environ,'XDG_STATE_HOME':state,'VOCO_PERFORMANCE_LOG':'1'})
            def read():
                assert select.select([child.stdout],[],[],30)[0], 'worker timeout'
                return json.loads(child.stdout.readline())
            def exchange(op,session,seq,**fields):
                child.stdin.write(json.dumps({'op':op,'session':session,'seq':seq,**fields})+'\n');child.stdin.flush();response=read()
                assert response.get('session')==session and response.get('seq')==seq
                return response
            def check(name,condition):
                results.append({'name':name,'passed':bool(condition)});assert condition,name
            try:
                check('inference warmed before ready',read()['ready'])
                check('start',exchange('start','one',0)['text'] is None)
                check('reject stale push', 'error' in exchange('push','old',1,audio=[0.]*800,rate=16000))
                check('start replacement',exchange('start','two',0)['text'] is None)
                check('old cancellation cannot close replacement','error' not in exchange('cancel','one',3))
                check('replacement still accepts audio','error' not in exchange('push','two',1,audio=[0.]*800,rate=16000))
                check('silence final empty',exchange('finish','two',2)['text']=='')
                check('cannot push after finish','error' in exchange('push','two',3,audio=[0.]*800,rate=16000))
                exchange('start','three',0)
                check('duplicate sequence rejected','error' in exchange('push','three',0,audio=[0.]*800,rate=16000))
                check('invalid rate rejected','error' in exchange('push','three',1,audio=[0.]*800,rate=0))
                check('active cancel','error' not in exchange('cancel','three',2))
                check('spelling start',exchange('start','four',0,spelling='british')['text'] is None)
                check('spelling session final',exchange('finish','four',1)['text']=='')
                check('unknown spelling rejected','error' in exchange('start','five',0,spelling='klingon'))
                # A public LibriSpeech clip in which the model writes "a History
                # of Costume": the list's spelling comes back, and the pinned
                # model carries the tokenizer the recognizer needs to boost
                # listed phrases.
                load=lambda name:np.frombuffer((fixtures/name).read_bytes()[44:],dtype='<i2').astype(np.float32)/32768
                audio=load('1462-170138-0000.wav')
                pushes={}
                def dictate(session,clip=audio,packed=False,**start):
                    exchange('start',session,0,**start)
                    pushes[session]=[]
                    for seq,offset in enumerate(range(0,len(clip),1600),start=1):
                        packet=clip[offset:offset+1600]
                        # The desktop packs a packet's samples; fixtures and the
                        # evaluation tools send them as a list.
                        samples={'audio_f32':base64.b64encode(packet.astype('<f4').tobytes()).decode()} if packed else {'audio':packet.tolist()}
                        response=exchange('push',session,seq,rate=16000,**samples)
                        assert 'error' not in response,response
                        pushes[session].append(response['text'])
                    return exchange('finish',session,seq+1)['text']
                plain=dictate('six')
                # A peek in the quiet after six seconds has every word finish would
                # write, the closing stop aside, and leaves the session open for what follows.
                samples=lambda clip:{'audio_f32':base64.b64encode(clip.astype('<f4').tobytes()).decode()}
                spoken=lambda text:text.rstrip(' .?!').split()
                said,peek_seq,live=np.concatenate([audio[:96000],np.zeros(4800,np.float32)]),0,''
                def push(clip):
                    nonlocal peek_seq,live
                    for offset in range(0,len(clip),1600):
                        peek_seq+=1;text=exchange('push','peek',peek_seq,rate=16000,**samples(clip[offset:offset+1600]))['text']
                        if text is not None:assert text.startswith(live),'a push revised earlier words';live=text
                exchange('start','peek',0);push(said)
                peek_seq+=1;peeked=exchange('peek','peek',peek_seq)['text']
                early=live;push(audio);both=exchange('finish','peek',peek_seq+1)['text']
                check('a peeked session goes on',both.startswith(live) and both.count('Dancing')==2)
                check('a peek writes the words finish would',spoken(peeked)==spoken(dictate('said',said)) and len(spoken(early))<len(spoken(peeked)))
                check('packed samples are recognized as the list is',dictate('six-packed',packed=True)==plain and pushes['six-packed']==pushes['six'] and any(pushes['six']))
                listed=dictate('seven',words=['Dowson','A History of Costume'])
                check('listed words written as listed','A History of Costume' in listed and 'a History of Costume' not in listed and 'Dowson' in listed)
                check('an empty list changes nothing',dictate('eight',words=[])==plain)
                # In a held-out public clip the model writes "idolization" for
                # "idealisation", even with the word listed. Taught that version,
                # the worker writes the word, and recognition is otherwise the same.
                clip=load('adversarial/777-126732-0000.wav')
                listed=dictate('nine',clip,words=['idealisation'])
                taught=dictate('ten',clip,words=['idealisation'],heard=[{'heard':'idolization','writes':'idealisation'}])
                check('a taught version writes its word','All idealisation makes' in taught and 'idolization' not in taught)
                check('a taught version changes nothing else',taught==listed.replace('idolization','idealisation'))
                child.stdin.close();child.wait(timeout=10)
                check('EOF exits and reaps',child.returncode==0)
                logs=[json.loads(x) for x in (Path(state)/'voco/stream-performance/worker.jsonl').read_text().splitlines()]
                check('warmup logged',any(row.get('event')=='worker_ready' and row['warmup_ms']>0 for row in logs))
                identity=json.loads((ROOT/'MODEL-IDENTITY.json').read_text())
                check('ready logs the verified model and thread count',any(row.get('event')=='worker_ready'
                      and row['model_sha256']==identity['model_sha256'] and type(row['cpu_threads']) is int
                      and 1<=row['cpu_threads']<=16 for row in logs))
                check('content-free logs',all(not ({'audio','text','transcript','app_name','words','phrases'} & x.keys()) for x in logs))
                check('logs never name listed words or taught versions',all(word not in json.dumps(logs) for word in ('Dowson','Costume','idealisation','idolization')))
                errors.flush()
                check('the model carries the tokenizer for boosting','no phrases could be tokenized' not in (output/'worker-protocol.stderr').read_text())
                # The adapter hands phrases to the decoder: at the runtime's
                # strongest boost, a listed phrase overrides what the model hears
                # ("idolization") in a held-out public clip.
                from adapters import Nemotron
                from streaming import right_context
                clip=load('adversarial/777-126732-0000.wav')
                model=Nemotron(right_context())
                def recognise(*start):
                    model.start(*start)
                    for offset in range(0,len(clip),1600):model.push(clip[offset:offset+1600],16000)
                    return model.finish().lower()
                try:
                    check('a phrase reaches the decoder','idealisation' not in recognise() and 'idealisation' in recognise(['all idealisation'],5.0))
                finally:
                    model.close()
                (output/'worker-protocol-metrics.json').write_text(json.dumps(logs,indent=2)+'\n')
            finally:
                if child.poll() is None:child.kill();child.wait()
    (output/'worker-protocol-results.json').write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps({'checks':len(results),'passed':all(r['passed'] for r in results)}))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    # A packaged worker has no fixtures beside it; release assembly names the checkout's.
    parser.add_argument("--fixtures", type=Path, default=ROOT.parents[1]/"tests/fixtures/speech")
    arguments = parser.parse_args()
    run(arguments.output_dir, arguments.fixtures)
