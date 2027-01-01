import {beforeEach,describe,expect,it,vi} from 'vitest';
const transport=vi.hoisted(()=>vi.fn().mockResolvedValue({}));
vi.mock('@tauri-apps/api/core',()=>({invoke:transport}));
import {appendOnlySuffix,DictationStream,endsSentence,packSamples,RecognitionFailure,textLengths} from './dictationStream';
const worker=vi.fn();
const quality=()=>transport.mock.calls.map(c=>c[1].request).filter(r=>r.op==='quality');
// Each push with its samples as numbers again, read as the worker reads them.
const unpack=(packed:string)=>Array.from(new Float32Array(Uint8Array.from(atob(packed),c=>c.charCodeAt(0)).buffer));
const sent=()=>transport.mock.calls.map(c=>c[1].request).map(r=>typeof r.audio_f32==='string'?{...r,audio:unpack(r.audio_f32)}:r);
const requests=()=>sent().filter(r=>!['quality','diagnostic'].includes(r.op));
const noMutation={outcome:'no-mutation',message:'Physical modifiers are still held.',clipboardChanged:true};
const make=()=>{const paste=vi.fn(async(_s:string)=>{}),observed=vi.fn(),failure=vi.fn();return {paste,observed,failure,queue:new DictationStream(paste,observed,failure,vi.fn())};};
// Lets the start's answer arrive.
const settle=async()=>{for(let n=0;n<10;n++)await Promise.resolve();};
beforeEach(()=>{worker.mockReset().mockResolvedValue({});transport.mockReset().mockImplementation((c,args)=>['quality','diagnostic'].includes(args.request.op)?Promise.resolve({logged:true}):worker(c,args));});
describe('append-only dictation stream',()=>{
 it('knows a sentence end: . ? ! or …, perhaps before closing quotes or brackets',()=>{
  for(const text of ['Hello.','Really?','Wow!','Wait…','He said "go."','He said “go.”','It’s done.’','(See below.)','[Done!]','Between ten and eleven P.M.','And so...'])
   expect(endsSentence(text),text).toBe(true);
  // A text that already ends in a blank, a space or a control pasted as one, needs no other.
  for(const text of ['Hello','Hello. ','Hello.\n','Hello.\u001b','','Hi,','Wait;','Visit voco.dev','Pi is 3.14','"Quoted"','(An aside)','Done.)x'])
   expect(endsSentence(text),text).toBe(false);
 });
 it('extends partial words and punctuation without inventing spaces',()=>{
  expect(appendOnlySuffix('Every elevat','Every elevation')).toBe('ion');
  expect(appendOnlySuffix('Hello','Hello, world.')).toBe(', world.');
  expect(()=>appendOnlySuffix('I happen','I happened')).not.toThrow();
  expect(()=>appendOnlySuffix('Hello','hello.')).toThrow('revised');
 });
 it('appends exactly once and preserves final punctuation',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'Every elevation.':['Every elevat','Every elevation'][n++]}));
  const {queue,paste}=make();queue.pushAudio(new Float32Array(3200),16000);queue.enqueue();await queue.finish();
  expect(paste.mock.calls.map(c=>c[0]).join('')).toBe('Every elevation.');
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Every elevat','ion','.']);
 });
 it('ends every desktop paste inside the words, so no space is pasted alone or at an edge',async()=>{
  // Chromium's address bar strips the spaces around pasted text, and its
  // rich-text fields turn a space pasted alone into a no-break space.
  const hypotheses=()=>{let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'Hello linux.':['Hello','Hello linux'][n++]}));};
  hypotheses();const field=vi.fn(async(_s:string)=>{});const exact=new DictationStream(field,vi.fn(),vi.fn(),vi.fn(),undefined,false);
  exact.pushAudio(new Float32Array(3200),16000);exact.enqueue();await exact.finish();
  // A browser field takes the words exactly, so its appends keep the space.
  expect(field.mock.calls.map(c=>c[0])).toEqual(['Hello',' linux','.']);
  hypotheses();transport.mockClear();const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(3200),16000);queue.enqueue();await queue.finish();
  // The last letter waits for the next words; the final text goes out whole.
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hell','o linu','x.']);
  const requested=quality().filter(e=>e.event==='delivery_requested');
  expect(requested.map(e=>[e.hypothesis_seq,e.partial,e.committed_utf8_bytes,e.suffix_utf8_bytes,e.target_utf8_bytes]))
   .toEqual([[1,true,0,4,4],[2,true,4,6,10],[3,false,10,2,12]]);
  expect(quality().filter(e=>e.event==='delivery_dispatched').map(e=>e.committed_utf8_bytes)).toEqual([4,10,12]);
 });
 it('keeps every space of real speech inside a desktop paste',async()=>{
  // The worker's pushes for a public LibriSpeech clip (174-168635-0000).
  const pushes=['He had',' never',' been',' father',',',' lo','ver',',',' husband',',',' friend'];
  const final='He had never been father, lover, husband, friend.';
  let n=0;const texts=pushes.map((_p,i)=>pushes.slice(0,i+1).join(''));
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?final:texts[n++]}));
  const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(1600*pushes.length),16000);queue.enqueue();await queue.finish();
  const chunks=paste.mock.calls.map(c=>c[0]);
  expect(chunks).toEqual(['He ha','d neve','r bee','n fathe','r',', l','ove','r',', husban','d',', frien','d.']);
  expect(chunks.join('')).toBe(final);
  expect(chunks.every(chunk=>/^\S(?:[^]*\S)?$/.test(chunk))).toBe(true);
 });
 it('never splits a letter from its marks, a ZWJ sequence or a surrogate pair',async()=>{
  // Adéṣọ̀lá with every accent a combining mark: ọ̀ is o, a dot below and a grave.
  const name='Adéṣọ̀lá';
  const texts=['Adéṣọ̀',name+' met 👩‍💻',name+' met 👩‍💻👍'];
  const final=name+' met 👩‍💻👍 🇬🇧!';
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?final:texts[n++]}));
  const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(4800),16000);queue.enqueue();await queue.finish();
  const chunks=paste.mock.calls.map(c=>c[0]);
  expect(chunks).toEqual(['Adéṣ','ọ̀lá me','t 👩‍💻','👍 🇬🇧!']);
  expect(chunks.join('')).toBe(final);
  // No paste starts with a mark, a joiner or the second half of a surrogate pair.
  expect(chunks.some(chunk=>/^[\p{M}‍\udc00-\udfff]/u.test(chunk))).toBe(false);
 });
 it('leaves a trailing space for the words it joins',async()=>{
  // British spelling holds back an open word starting with "e" (aesthetic), so
  // a push can end in ", ".
  const hypotheses=()=>{let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'Ernest Dowson, etcetera.':['Ernest Dowson','Ernest Dowson, '][n++]}));};
  hypotheses();const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(3200),16000);queue.enqueue();await queue.finish();
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Ernest Dowso','n',', etcetera.']);
  const requested=quality().filter(e=>e.event==='delivery_requested');
  expect(requested.map(e=>[e.hypothesis_seq,e.partial,e.target_utf8_bytes])).toEqual([[1,true,12],[2,true,13],[3,false,24]]);
  // A browser field appends the space with the words it joins, as the
  // extension refuses a url field that ends in one.
  hypotheses();transport.mockClear();const field=vi.fn(async(_s:string)=>{});
  const exact=new DictationStream(field,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,false);
  exact.pushAudio(new Float32Array(3200),16000);exact.enqueue();await exact.finish();
  expect(field.mock.calls.map(c=>c[0])).toEqual(['Ernest Dowson',',',' etcetera.']);
  expect(quality().filter(e=>e.event==='delivery_requested').map(e=>e.partial)).toEqual([false,true,false]);
 });
 it('pastes nothing while only a space is new, and the final text whole',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'Hello ':['Hello','Hello '][n++]}));
  const paste=vi.fn(async(_s:string)=>{}),observed=vi.fn();
  const queue=new DictationStream(paste,observed,vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(3200),16000);
  await vi.waitFor(()=>expect(observed).toHaveBeenCalledTimes(2));
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hell']);
  queue.enqueue();
  await expect(queue.finish()).resolves.toEqual({undelivered:'',uncertain:false,complete:true,text:'Hello '});
  // Nothing extends the final text, so it goes out whole, its trailing space too.
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hell','o ']);
 });
 describe('quiet release',()=>{
  // The worker's text for each push packet (100 ms of audio); other packets bring no new words.
  const timeline=(byPacket:Record<number,string>,final:string)=>{let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?final:r.op==='push'?(byPacket[n++]??null):null}));};
  const pushes=()=>worker.mock.calls.filter(c=>c[1].request.op==='push').length;
  const packets=async(queue:DictationStream,count:number)=>{
   const before=pushes();queue.pushAudio(new Float32Array(1600*count),16000);
   await vi.waitFor(()=>expect(pushes()).toBe(before+count));await new Promise(resolve=>setTimeout(resolve,5));
  };
  const desktop=(paste:(text:string)=>Promise<void>)=>new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  const texts=(paste:ReturnType<typeof vi.fn>)=>paste.mock.calls.map(c=>c[0]);
  it('releases the held letter after a pause, then pastes the next joining space alone',async()=>{
   timeline({0:'Hello world',9:'Hello world and more'},'Hello world and more.');
   const paste=vi.fn(async(_s:string)=>{});const queue=desktop(paste);
   // 0.7 s without new words keeps the last letter; 0.8 s releases it.
   await packets(queue,8);expect(texts(paste)).toEqual(['Hello worl']);
   await packets(queue,1);expect(texts(paste)).toEqual(['Hello worl','d']);
   await packets(queue,1);expect(texts(paste)).toEqual(['Hello worl','d',' ','and mor']);
   queue.enqueue();await queue.finish();
   expect(texts(paste)).toEqual(['Hello worl','d',' ','and mor','e.']);
   expect(quality().filter(e=>e.event==='delivery_requested').map(e=>[e.hypothesis_seq,e.partial]))
    .toEqual([[1,true],[1,false],[10,true],[10,true],[11,false]]);
  });
  it('restarts the quiet count with every new hypothesis',async()=>{
   timeline({0:'Hello',6:'Hello world',12:'Hello world again'},'Hello world again.');
   const paste=vi.fn(async(_s:string)=>{});const queue=desktop(paste);
   // Ten quiet packets since "Hello", but only five since "Hello world".
   await packets(queue,12);expect(texts(paste)).toEqual(['Hell','o worl']);
   await packets(queue,9);expect(texts(paste)).toEqual(['Hell','o worl','d agai','n']);
   queue.enqueue();await queue.finish();
   expect(texts(paste)).toEqual(['Hell','o worl','d agai','n','.']);
  });
  it('keeps a trailing space for the next words, and pastes the final words after it alone first',async()=>{
   timeline({0:'Hello world, ',9:'Hello world, again'},'Hello world, again.');
   const paste=vi.fn(async(_s:string)=>{});const queue=desktop(paste);
   await packets(queue,9);expect(texts(paste)).toEqual(['Hello world',',']);
   await packets(queue,1);queue.enqueue();await queue.finish();
   expect(texts(paste)).toEqual(['Hello world',',',' ','agai','n.']);
   timeline({0:'Hello world'},'Hello world again.');
   const last=vi.fn(async(_s:string)=>{});const ended=desktop(last);
   await packets(ended,9);ended.enqueue();await ended.finish();
   // Nothing extends the final text, but its joining space still goes alone.
   expect(texts(last)).toEqual(['Hello worl','d',' ','again.']);
  });
  it('tries a deferred paste again after each quiet stretch',async()=>{
   timeline({0:'Hello world'},'Hello world.');
   // The app is busy, and the person has stopped talking until it isn't.
   let busy=true;const typed:string[]=[];
   const paste=vi.fn(async(text:string)=>{if(busy)throw noMutation;typed.push(text);});const queue=desktop(paste);
   await packets(queue,9);expect(texts(paste)).toEqual(['Hello worl','Hello world']);
   await packets(queue,8);expect(texts(paste)).toEqual(['Hello worl','Hello world','Hello world']);
   busy=false;
   await packets(queue,8);expect(typed).toEqual(['Hello world']);
   queue.enqueue();await queue.finish();
   expect(typed).toEqual(['Hello world','.']);
  });
  it('waits for a paste in flight and never releases after Stop or cancel',async()=>{
   timeline({0:'Hello world'},'Hello world.');
   let open=0,most=0,finishFirst=()=>{};
   const paste=vi.fn(async(text:string)=>{open++;most=Math.max(most,open);if(text==='Hello worl')await new Promise<void>(resolve=>{finishFirst=resolve;});open--;});
   const queue=desktop(paste);
   await packets(queue,9);
   // The release came while "Hello worl" was still being pasted, so it waits for it.
   expect(texts(paste)).toEqual(['Hello worl']);
   finishFirst();await vi.waitFor(()=>expect(texts(paste)).toEqual(['Hello worl','d']));
   queue.enqueue();await queue.finish();
   expect(texts(paste)).toEqual(['Hello worl','d','.']);expect(most).toBe(1);
   // Stop's tail packet would complete the quiet period, but Stop already took over.
   timeline({0:'Hello world'},'Hello world.');
   const stopped=vi.fn(async(_s:string)=>{});const atStop=desktop(stopped);
   await packets(atStop,8);atStop.pushAudio(new Float32Array(800),16000);atStop.enqueue();await atStop.finish();
   expect(texts(stopped)).toEqual(['Hello worl','d.']);
   timeline({0:'Hello world'},'Hello world.');
   const cancelled=vi.fn(async(_s:string)=>{});const gone=desktop(cancelled);
   await packets(gone,1);gone.cancel();gone.pushAudio(new Float32Array(1600*9),16000);
   await new Promise(resolve=>setTimeout(resolve,20));
   expect(texts(cancelled)).toEqual(['Hello worl']);
  });
 });
 it('counts a control character as the space it is pasted as, never at a paste edge',async()=>{
  // insertion.rs pastes ASCII controls as spaces, so one at an edge would be a
  // space the address bar strips.
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'Hello\u001bworld.':['Hello\u001b','Hello\u001bworld'][n++]}));
  const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(3200),16000);queue.enqueue();await queue.finish();
  const chunks=paste.mock.calls.map(c=>c[0]);
  expect(chunks).toEqual(['Hell','o\u001bworl','d.']);
  expect(chunks.filter(c=>/^[\s\p{Cc}]|[\s\p{Cc}]$/u.test(c))).toEqual([]);
 });
 it('retains a revision and refuses to paste it',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:['Hello','Hallo'][n++]}));
  const {queue,paste,observed,failure}=make();queue.pushAudio(new Float32Array(3200),16000);await expect(queue.finish()).rejects.toThrow('revised');
  expect(paste).toHaveBeenCalledTimes(1);expect(observed).toHaveBeenLastCalledWith('Hallo');expect(failure).toHaveBeenCalledOnce();
  expect(transport).toHaveBeenCalledWith('speech_stream',{request:expect.objectContaining({op:'diagnostic',reason:'prefix_revision'})});
 });
 it('types what it recognized before a recognition failure, then rejects with nothing left',async()=>{
  // The last letter of each live paste waits for the next words (desktopChunk);
  // a failure must not leave the word cut off (#353).
  let n=0;worker.mockImplementation(async(_c,{request:r})=>{
   if(r.op!=='push')return {...r,mode:'append-only',text:null};
   if(n===2)throw new Error('worker response timed out');
   return {...r,mode:'append-only',text:['Please send the','Please send the report to Zoe\u0308 tomorrow '][n++]};});
  const paste=vi.fn(async(_s:string)=>{}),failure=vi.fn();
  const queue=new DictationStream(paste,vi.fn(),failure,vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(4800),16000);
  const error=await queue.finish().then(()=>null,e=>e);
  expect(error).toBeInstanceOf(RecognitionFailure);
  expect(error).toMatchObject({message:'worker response timed out',undelivered:' ',uncertain:false});
  // Every paste still ends inside the words; the trailing space stays behind.
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Please send th','e report to Zoe\u0308 tomorro','w']);
  expect(failure).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({message:'worker response timed out'}),'recognition');
  // No finish was sent, and nothing goes out afterwards.
  expect(requests().some(r=>r.op==='finish')).toBe(false);
  queue.pushAudio(new Float32Array(1600),16000);await new Promise(resolve=>setTimeout(resolve,0));
  expect(paste).toHaveBeenCalledTimes(3);
 });
 it('types what it recognized when recognition fails at Stop',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>{
   if(r.op==='finish')throw new Error('worker response timed out');
   return {...r,mode:'append-only',text:r.op==='push'?'Hello world':null};});
  const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();
  await expect(queue.finish()).rejects.toMatchObject({name:'RecognitionFailure',message:'worker response timed out',undelivered:''});
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hello worl','d']);
 });
 it('rejects with the recognized words a failed paste left untyped',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>{
   if(r.op!=='push')return {...r,mode:'append-only',text:null};
   if(n===1)throw new Error('worker response timed out');
   n++;return {...r,mode:'append-only',text:'Synthetic phrase'};});
  const paste=vi.fn(async(_s:string)=>{throw noMutation;});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(3200),16000);
  const error=await queue.finish().then(()=>null,e=>e);
  // Nothing was typed, so the whole text is what remains, for the copy.
  expect(error).toBeInstanceOf(RecognitionFailure);
  expect(error).toMatchObject({undelivered:'Synthetic phrase',uncertain:false});
  expect(paste.mock.calls.every(c=>c[0]==='Synthetic phras'||c[0]==='Synthetic phrase')).toBe(true);
  expect(paste.mock.calls[paste.mock.calls.length-1]![0]).toBe('Synthetic phrase');
 });
 it('appends the recognized rest to a browser field exactly after a failure',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>{
   if(r.op!=='push')return {...r,mode:'append-only',text:null};
   if(n===1)throw new Error('worker response timed out');
   n++;return {...r,mode:'append-only',text:'Hello there '};});
  const {queue,paste}=make();queue.pushAudio(new Float32Array(3200),16000);
  await expect(queue.finish()).rejects.toMatchObject({undelivered:' '});
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hello there']);
 });
 it('leaves revised words untyped and offers none of them for a copy',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:['Hello there','Hallo'][n++]}));
  const paste=vi.fn(async(_s:string)=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
  queue.pushAudio(new Float32Array(3200),16000);
  await expect(queue.finish()).rejects.toMatchObject({message:expect.stringContaining('revised'),undelivered:''});
  expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hello ther']);
 });
 it('preserves the native insertion rejection message for recovery',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?'Synthetic phrase':null}));
  const failure={outcome:'rejected',message:'Click in a text field and try again.',clipboardChanged:false};
  const onFailure=vi.fn();
  const queue=new DictationStream(async()=>{throw failure},vi.fn(),onFailure,vi.fn());
  queue.pushAudio(new Float32Array(1600),16000);
  await expect(queue.finish()).resolves.toEqual({undelivered:'Synthetic phrase',uncertain:false,complete:false,text:''});
  expect(onFailure).toHaveBeenCalledWith(expect.objectContaining({message:failure.message}),'delivery');
  expect(quality().find(e=>e.event==='delivery_failed')).toMatchObject({delivery_seq:1,outcome:'rejected'});
 });
 it('continues recognition and Stop tail after delivery fails without retrying insertion',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'First and later words.':r.sample_end<=1600?'First':'First and later words'}));
  const paste=vi.fn(async()=>{throw new Error('Destination changed');}),observed=vi.fn(),failure=vi.fn();
  const queue=new DictationStream(paste,observed,failure,vi.fn());
  queue.pushAudio(new Float32Array(1600),16000);
  await vi.waitFor(()=>expect(failure).toHaveBeenCalledOnce());
  queue.pushAudio(new Float32Array(1701),16000);queue.enqueue();
  await expect(queue.finish()).resolves.toEqual({undelivered:'First and later words.',uncertain:true,complete:false,text:''});
  expect(observed).toHaveBeenLastCalledWith('First and later words.');
  expect(failure.mock.calls[0]?.[0]).toMatchObject({message:'Destination changed'});
  expect(quality().find(e=>e.event==='delivery_failed')).toMatchObject({outcome:'uncertain'});
  expect(paste).toHaveBeenCalledOnce();
  expect(requests().filter(r=>r.op==='push').reduce((n,r)=>n+r.audio.length,0)).toBe(3301);
  expect(requests().filter(r=>r.op==='finish')).toHaveLength(1);
  expect(failure).toHaveBeenCalledOnce();
  expect(quality().filter(e=>e.event==='terminal').pop()).toMatchObject({outcome:'failed',finish_responded:true,responded_samples:3301,failed_delivery_seq:1});
 });
 it('defers a no-mutation paste and delivers the whole pending suffix once',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'Hello world.':r.sample_end<=1600?'Hello':'Hello world'}));
  const typed:string[]=[];
  const paste=vi.fn(async(text:string)=>{if(paste.mock.calls.length===1)throw noMutation;typed.push(text);});
  const failure=vi.fn(),preview=vi.fn();
  const queue=new DictationStream(paste,vi.fn(),failure,preview);
  queue.pushAudio(new Float32Array(1600),16000);
  await vi.waitFor(()=>expect(preview).toHaveBeenCalledWith('deferred'));
  queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();
  await expect(queue.finish()).resolves.toEqual({undelivered:'',uncertain:false,complete:true,text:'Hello world.'});
  expect(paste.mock.calls[0]?.[0]).toBe('Hello');
  expect(typed[0]).toMatch(/^Hello/);
  expect(typed.join('')).toBe('Hello world.');
  expect(failure).not.toHaveBeenCalled();
  expect(quality().filter(e=>e.event==='delivery_failed')).toEqual([expect.objectContaining({delivery_seq:1,outcome:'no-mutation'})]);
  expect(quality().filter(e=>e.event==='terminal').pop()).toMatchObject({outcome:'finished',accepted_equals_dispatched:true,failed_delivery_seq:null});
 });
 it.each([['no app has read the paste before','unread'],['GNOME Shell has the keyboard','shell'],['no app has the keyboard','no-app']])('says when %s, apart from other deferrals',async(_why,heldBack)=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?'Hello':null}));
  const paste=vi.fn(async()=>{throw {outcome:'no-mutation',message:'Nobody read it.',clipboardChanged:false,heldBack};});
  const preview=vi.fn(),failure=vi.fn();
  const queue=new DictationStream(paste,vi.fn(),failure,preview);
  queue.pushAudio(new Float32Array(1600),16000);
  await vi.waitFor(()=>expect(preview.mock.calls).toEqual([[heldBack]]));
  expect(failure).not.toHaveBeenCalled();
 });
 it('gives a cancel the words that a Stop would copy, and no others',async()=>{
  const unread={...noMutation,heldBack:'unread'},shell={...noMutation,heldBack:'shell'},noApp={...noMutation,heldBack:'no-app'},uncertain={outcome:'uncertain',message:'Interrupted.',clipboardChanged:true},rejected={outcome:'rejected',message:'Refused.',clipboardChanged:false};
  // Each try's failure, the cancel's own included, and what then waits.
  for(const [tries,waits] of [
   [[unread],'Hello'],
   [[unread,unread],'Hello Linux'],[[shell],'Hello'],[[shell,null],''],[[noApp],'Hello'],[[unread,noApp],'Hello Linux'],[[noApp,null],''],
   // Nothing typed, or typed after all but for the letter that is always held.
   [[noMutation],'Hello'],[[null,noMutation],' Linux'],[[unread,null],''],[[null],''],
   // Refused, or perhaps typed: the first of them may be in the app already.
   [[rejected],'Hello'],[[unread,uncertain],'Hello Linux'],
  ] as const){
   let said=0,tried=0,answer=()=>{};
   worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?['Hello','Hello Linux'][said++]:null}));
   const paste=vi.fn(async()=>{const failure=tries[tried++];if(tried===tries.length)await new Promise<void>(done=>{answer=done;});if(failure)throw failure;});
   const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn());
   for(let n=1;n<=tries.length;n++){queue.pushAudio(new Float32Array(1600),16000);await vi.waitFor(()=>expect(paste).toHaveBeenCalledTimes(n));await settle();}
   queue.cancel();const waiting=queue.waiting();answer();
   expect(await waiting).toEqual({undelivered:waits,uncertain:tries[tries.length-1]===uncertain});
   expect(paste).toHaveBeenCalledTimes(tries.length);
  }
 });
 it('gives a cancel neither the letter that waits for more words nor words that recognition revised',async()=>{
  for(const [texts,typed] of [[['Hello'],['Hell']],[['Hello','Goodbye all'],['Hell']]] as const){
   let said=0;
   worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?texts[said++]:null}));
   const paste=vi.fn(async(_text:string)=>{});
   const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),undefined,true,false,true);
   for(let n=1;n<=texts.length;n++){queue.pushAudio(new Float32Array(1600),16000);await vi.waitFor(()=>expect(said).toBe(n));await settle();}
   queue.cancel();
   expect(await queue.waiting()).toEqual({undelivered:'',uncertain:false});
   expect(paste.mock.calls.map(([text])=>text)).toEqual(typed);
  }
 });
 it('retries deferred text at Stop and succeeds without replaying it',async()=>{
  vi.useFakeTimers();
  try{
   worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?'Hello':null}));
   const paste=vi.fn(async(_text:string)=>{if(paste.mock.calls.length===1)throw noMutation;});
   const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn());
   queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();
   const result=queue.finish();
   await vi.advanceTimersByTimeAsync(1000);
   await expect(result).resolves.toEqual({undelivered:'',uncertain:false,complete:true,text:'Hello'});
   expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hello','Hello']);
  }finally{vi.useRealTimers();}
 });
 it('gives up after three Stop retries and returns deferred text as undelivered',async()=>{
  vi.useFakeTimers();
  try{
   worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?'Hello':null}));
   const paste=vi.fn(async()=>{throw noMutation;});
   const failure=vi.fn(),preview=vi.fn();
   const queue=new DictationStream(paste,vi.fn(),failure,preview);
   queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();
   const result=queue.finish();
   await vi.advanceTimersByTimeAsync(1000);
   await expect(result).resolves.toEqual({undelivered:'Hello',uncertain:false,complete:false,text:''});
   expect(paste).toHaveBeenCalledTimes(4);
   expect(failure).not.toHaveBeenCalled();
   expect(preview.mock.calls.filter(c=>c[0]==='deferred')).toHaveLength(4);
   expect(quality().filter(e=>e.event==='delivery_failed').map(e=>e.outcome)).toEqual(Array(4).fill('no-mutation'));
   expect(quality().filter(e=>e.event==='terminal').pop()).toMatchObject({outcome:'finished',accepted_equals_dispatched:false,dispatched_count:0});
  }finally{vi.useRealTimers();}
 });
 it('never replays an uncertain chunk and returns it for the Stop copy',async()=>{
  vi.useFakeTimers();
  try{
   worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?'One two.':'One'}));
   const paste=vi.fn(async()=>{throw {outcome:'uncertain',message:'Keyboard dispatch failed',clipboardChanged:true};});
   const failure=vi.fn();
   const queue=new DictationStream(paste,vi.fn(),failure,vi.fn());
   queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();
   const result=queue.finish();
   await vi.advanceTimersByTimeAsync(1000);
   await expect(result).resolves.toEqual({undelivered:'One two.',uncertain:true,complete:false,text:''});
   expect(paste).toHaveBeenCalledOnce();
   expect(failure).toHaveBeenCalledOnce();
   expect(failure.mock.calls[0]?.[1]).toBe('delivery');
  }finally{vi.useRealTimers();}
 });
 it('still bounds recognition failure after a delivery interruption',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?'First':null}));
  const paste=vi.fn(async()=>{throw new Error('Destination changed');}),failure=vi.fn();
  const queue=new DictationStream(paste,vi.fn(),failure,vi.fn());
  queue.pushAudio(new Float32Array(1600),16000);
  await vi.waitFor(()=>expect(failure).toHaveBeenCalledOnce());
  worker.mockRejectedValue(new Error('Worker unavailable'));
  queue.pushAudio(new Float32Array(3200),16000);queue.enqueue();
  await expect(queue.finish()).rejects.toThrow('Worker unavailable');
  expect(failure.mock.calls.map(call=>call[1])).toEqual(['delivery','recognition']);
  expect(paste).toHaveBeenCalledOnce();
  expect(requests().filter(r=>r.op==='push')).toHaveLength(2);
 });
 it('bounds queued audio and retains recovery without sending a partial backlog',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:null}));
  const {queue,failure}=make();
  // The bound is on recognition, so it holds once the worker has answered start.
  await settle();queue.pushAudio(new Float32Array(16000*4),16000);
  await expect(queue.finish()).rejects.toThrow('three seconds');expect(failure).toHaveBeenCalledOnce();expect(transport).toHaveBeenCalledWith('speech_stream',{request:expect.objectContaining({op:'diagnostic',reason:'backlog_limit'})});
  expect(requests().map(r=>r.op)).toEqual(['start']);
 });
 describe('audio that waits for the worker',()=>{
  // The worker at the test's pace: start waits for begin() and, when paced,
  // each push for answer(). One request is in flight at a time.
  const pace=(pushes:'paced'|'at once',text:(r:{op:string;seq:number})=>string|null=()=>null)=>{
   const held:Array<()=>void>=[];let start=()=>{};
   worker.mockImplementation(async(_c,{request:r})=>{
    if(r.op==='start')await new Promise<void>(done=>{start=done;});
    if(r.op==='push'&&pushes==='paced')await new Promise<void>(done=>held.push(done));
    return {...r,mode:'append-only',text:text(r)};});
   // Until what is queued has reached the worker and its answers the stream.
   const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
   return {
    settle,
    begin:async()=>{await settle();expect(worker).toHaveBeenCalledOnce();start();await settle();},
    answer:async(count:number)=>{for(let n=0;n<count;n++){held.shift()!();await settle();}},
    release:()=>held.splice(0).forEach(done=>done()),
   };
  };
  // Capture callbacks of 100 ms, as a microphone delivers them.
  const speak=(queue:DictationStream,packets:number)=>{for(let n=0;n<packets;n++)queue.pushAudio(new Float32Array(1600),16000);};
  const lagged=expect.objectContaining({message:'Recognition fell more than three seconds behind, so VOCO stopped transcribing.'});
  const diagnostics=()=>sent().filter(r=>r.op==='diagnostic').map(r=>r.reason);
  it('keeps what is said while the worker starts and recognizes all of it in order',async()=>{
   const {begin,settle,answer}=pace('paced',r=>r.op==='finish'?'Hello world.':r.seq===32?'Hello world':null);
   const {queue,paste,failure}=make();
   const audio=Float32Array.from({length:1600*32},(_,i)=>i/65536);
   const say=(from:number,to:number)=>{for(let n=from;n<to;n++)queue.pushAudio(audio.subarray(n*1600,(n+1)*1600),16000);};
   say(0,31);await settle();
   // 3.1 s wait behind a start that isn't answered: recognition isn't behind, it hasn't begun.
   expect(failure).not.toHaveBeenCalled();
   expect(requests().map(r=>r.op)).toEqual(['start']);
   await begin();
   // The person speaks on while the worker catches up.
   say(31,32);expect(failure).not.toHaveBeenCalled();
   await answer(32);queue.enqueue();
   await expect(queue.finish()).resolves.toEqual({undelivered:'',uncertain:false,complete:true,text:'Hello world.'});
   expect(failure).not.toHaveBeenCalled();expect(diagnostics()).toEqual([]);
   const pushes=requests().filter(r=>r.op==='push');
   expect(pushes.map(r=>r.seq)).toEqual(Array.from({length:32},(_,i)=>i+1));
   expect(pushes.flatMap(r=>r.audio)).toEqual(Array.from(audio));
   expect(requests()[requests().length-1]?.op).toBe('finish');
   expect(paste.mock.calls.map(c=>c[0])).toEqual(['Hello world','.']);
   expect(quality().filter(e=>e.event==='terminal').pop()).toMatchObject({outcome:'finished',captured_samples:51200,enqueued_samples:51200,responded_samples:51200});
  });
  it('still stops when recognition falls three seconds further behind after a late start',async()=>{
   const {begin,answer,release}=pace('paced');
   const {queue,failure}=make();
   speak(queue,50);expect(failure).not.toHaveBeenCalled();
   await begin();
   // The worker catches up from 5 s behind to 3 s behind, then recognizes half
   // as fast as the person speaks, so each answer leaves it 100 ms further behind.
   await answer(20);
   for(let round=0;round<28;round++){speak(queue,2);await answer(1);}
   // 5.9 s wait now, within three seconds of the least that waited; 6.1 s are not.
   speak(queue,1);expect(failure).not.toHaveBeenCalled();
   speak(queue,2);
   expect(failure).toHaveBeenCalledExactlyOnceWith(lagged,'recognition');expect(diagnostics()).toEqual(['backlog_limit']);
   await expect(queue.finish()).rejects.toThrow('three seconds');
   release();
  });
  it('holds a stream that has caught up to three seconds again',async()=>{
   const {begin,answer,release}=pace('paced');
   const {queue,failure}=make();
   speak(queue,50);expect(failure).not.toHaveBeenCalled();
   await begin();await answer(50);
   expect(requests().filter(r=>r.op==='push')).toHaveLength(50);
   speak(queue,29);expect(failure).not.toHaveBeenCalled();
   speak(queue,2);
   expect(failure).toHaveBeenCalledExactlyOnceWith(lagged,'recognition');expect(diagnostics()).toEqual(['backlog_limit']);
   release();
  });
  it('gives up after a minute of speech and says what to do, so what waits stays bounded',async()=>{
   const {begin,settle}=pace('at once',()=>'Late words');
   const {queue,paste,failure}=make();
   await settle();expect(requests().map(r=>r.op)).toEqual(['start']);
   speak(queue,599);expect(failure).not.toHaveBeenCalled();
   speak(queue,2);
   expect(failure).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({message:'The speech model is still loading. Wait a minute, then start again.'}),'recognition');
   expect(diagnostics()).toEqual(['loading_limit']);
   // finish() doesn't wait for the start, which may never be answered.
   await expect(queue.finish()).rejects.toMatchObject({name:'RecognitionFailure',message:expect.stringContaining('still loading'),undelivered:''});
   // An answer after that sends none of the audio and types nothing.
   await begin();
   expect(requests().map(r=>r.op)).toEqual(['start']);expect(paste).not.toHaveBeenCalled();
  });
  it('bounds a stream whose start was answered before any audio at three seconds, as ever',async()=>{
   const {begin,settle,release}=pace('paced');
   const {queue,failure}=make();
   await begin();
   // The first packet is with the worker, which doesn't answer it.
   speak(queue,29);await settle();
   expect(requests().filter(r=>r.op==='push')).toHaveLength(1);expect(failure).not.toHaveBeenCalled();
   speak(queue,2);
   expect(failure).toHaveBeenCalledExactlyOnceWith(lagged,'recognition');expect(diagnostics()).toEqual(['backlog_limit']);
   release();
  });
 });
 describe('while the worker loads the speech model',()=>{
  // The start waits in Rust until a worker has loaded the model; every push after it is answered by `push`.
  const loading=(push:(r:{seq:number})=>Promise<unknown>|unknown)=>{
   let ready!:()=>void;const loaded=new Promise<void>(done=>{ready=done;});
   worker.mockImplementation(async(_c,{request:r})=>{if(r.op==='start')await loaded;return {...r,mode:'append-only',text:null,...(r.op==='push'?await push(r) as object:r.op==='finish'?{text:'Every word is kept.'}:{})};});
   return ()=>ready();
  };
  const speak=(queue:DictationStream,seconds:number)=>{for(let n=0;n<seconds*10;n++)queue.pushAudio(new Float32Array(1600),16000);};
  it('keeps the words said meanwhile, every sample once and in order',async()=>{
   const ready=loading(()=>({}));const {queue,paste,failure}=make();await settle();
   speak(queue,10);expect(failure).not.toHaveBeenCalled();expect(requests().map(r=>r.op)).toEqual(['start']);
   ready();speak(queue,1);queue.enqueue();await queue.finish();
   expect(paste.mock.calls.map(c=>c[0]).join('')).toBe('Every word is kept.');
   const pushed=sent().filter(r=>r.op==='push');
   expect(pushed.map(r=>r.sample_start)).toEqual(Array.from({length:110},(_,n)=>n*1600));
   expect(failure).not.toHaveBeenCalled();
  });
  it('still ends when recognition then falls three seconds further behind, and forgets what it caught up on',async()=>{
   // It answers `quick` pushes, then none: 8 s waited, and 5 s of that is caught up on.
   const quick=50;const ready=loading(r=>r.seq<=quick?{}:new Promise(()=>{}));
   const {queue,failure}=make();await settle();speak(queue,8);ready();
   await vi.waitFor(()=>expect(requests().filter(r=>r.op==='push')).toHaveLength(quick+1));
   speak(queue,3);expect(failure).not.toHaveBeenCalled();
   speak(queue,.2);expect(failure).toHaveBeenCalledOnce();
   await expect(queue.finish()).rejects.toThrow('three seconds');
  });
  it('tells the person after three seconds that the words wait, and ends the wait after Stop too',async()=>{
   vi.useFakeTimers();
   try{
    loading(()=>({}));const seen=vi.fn(),failure=vi.fn();
    const queue=new DictationStream(vi.fn(),vi.fn(),failure,seen);
    queue.pushAudio(new Float32Array(16000),16000);queue.enqueue();
    const ended=expect(queue.finish()).rejects.toThrow('still loading');
    await vi.advanceTimersByTimeAsync(2900);expect(seen).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(200);expect(seen.mock.calls).toEqual([['loading']]);
    await vi.advanceTimersByTimeAsync(56000);expect(failure).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1000);expect(failure).toHaveBeenCalledOnce();await ended;
   }finally{vi.useRealTimers();}
  });
  it('says nothing about loading once the worker answered',async()=>{
   vi.useFakeTimers();
   try{
    const seen=vi.fn();
    const ready=loading(()=>({}));ready();
    new DictationStream(vi.fn(),vi.fn(),vi.fn(),seen);
    await vi.advanceTimersByTimeAsync(70000);
    expect(seen).not.toHaveBeenCalled();
   }finally{vi.useRealTimers();}
  });
  it('ends at a cancel, without waiting for the model or reporting a failure later',async()=>{
   vi.useFakeTimers();
   try{
    loading(()=>({}));const seen=vi.fn(),failure=vi.fn(),ended=vi.fn();
    const queue=new DictationStream(vi.fn(),vi.fn(),failure,seen);speak(queue,2);
    await vi.advanceTimersByTimeAsync(2000);expect(requests().map(r=>r.op)).toEqual(['start']);
    queue.cancel();void queue.finish().then(ended);
    await vi.advanceTimersByTimeAsync(0);expect(ended).toHaveBeenCalledWith(expect.objectContaining({undelivered:'',complete:false}));
    await vi.advanceTimersByTimeAsync(70000);
    expect(seen).not.toHaveBeenCalled();expect(failure).not.toHaveBeenCalled();
    expect(transport.mock.calls.some(c=>c[1].request.op==='diagnostic')).toBe(false);
   }finally{vi.useRealTimers();}
  });
  // Once loaded, the worker takes `ms` for each 100 ms packet. Resolves to how the stream ended, and how long after Stop.
  const afterStop=async(waited:number,load:number,ms:number,more=0)=>{
   const ready=loading(()=>new Promise(done=>setTimeout(()=>done({}),ms)));
   const failure=vi.fn(),queue=new DictationStream(vi.fn(async()=>{}),vi.fn(),failure,vi.fn());
   for(let n=0;n<waited;n++){speak(queue,1);await vi.advanceTimersByTimeAsync(1000);if(n+1===load)ready();}
   for(let n=0;n<more;n++){speak(queue,1);await vi.advanceTimersByTimeAsync(1000);}
   const stopped=performance.now();queue.enqueue();
   const ended=queue.finish().then(()=>'whole',(error:Error)=>error.message).then(how=>({how,after:(performance.now()-stopped)/1000}));
   if(load>waited)setTimeout(ready,(load-waited)*1000);
   await vi.advanceTimersByTimeAsync(2000000);
   return ended;
  };
  it('ends after Stop once what waited has had as long as it took to say, not whenever a slow recognizer is through',async()=>{
   vi.useFakeTimers();
   try{
    // The start is answered 4 s after Stop, and 10 s of speech gets 10 s.
    const late=await afterStop(10,14,1000);
    expect(late.how).toContain('three seconds');expect(late.after).toBeCloseTo(14,0);
    // It was answered before Stop: nearly all that waited is still there.
    const early=await afterStop(20,20,1000,1);
    expect(early.how).toContain('three seconds');expect(early.after).toBeGreaterThan(20);expect(early.after).toBeLessThan(22);
    // The longest wait: a minute after the start, the load and what waited are both over.
    const longest=await afterStop(50,59,3000);
    expect(longest.how).toContain('three seconds');expect(longest.after).toBeLessThan(60);
   }finally{vi.useRealTimers();}
  });
  it('types all that waited when recognition falls less than three seconds behind it, and gives a Stop without a wait no limit',async()=>{
   vi.useFakeTimers();
   try{
    expect((await afterStop(10,12,20)).how).toBe('whole');
    // A third slower than speech: 10 s takes 13 s.
    expect((await afterStop(10,12,130)).how).toBe('whole');
    // An answered start, and 2 s of speech that recognition is slow with, as before.
    expect(await afterStop(2,1,1000)).toMatchObject({how:'whole'});
   }finally{vi.useRealTimers();}
  });
 });
 it('ignores an in-flight response after cancellation',async()=>{
  let resolve!:(x:unknown)=>void;let inflight:Record<string,unknown>={};
  worker.mockImplementation(async(_c,{request:r})=>r.op==='push'?new Promise(done=>{resolve=done;inflight=r;}):({...r,mode:'append-only',text:null}));
  const {queue,paste}=make();queue.pushAudio(new Float32Array(1600),16000);
  await vi.waitFor(()=>expect(resolve).toBeDefined());queue.cancel();resolve({...inflight,mode:'append-only',text:'Late text'});await queue.finish();expect(paste).not.toHaveBeenCalled();
  expect(requests()[requests().length-1]?.op).toBe('cancel');
 });
 it('rejects stale response identity',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,session:'stale',mode:'append-only',text:'Wrong'}));
  const {queue,paste}=make();await expect(queue.finish()).rejects.toThrow('Unexpected');expect(paste).not.toHaveBeenCalled();
 });
 it('keeps recognition moving during slow paste and coalesces only insertion',async()=>{
  let n=0;worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:['Every','Every elevat','Every elevation.'][n++]}));
  let release!:()=>void;const pasted:string[]=[];
  const paste=vi.fn(async(text:string)=>{pasted.push(text);if(pasted.length===1)await new Promise<void>(done=>{release=done;});});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn());
  queue.pushAudio(new Float32Array(4800),16000);
  await vi.waitFor(()=>expect(requests()).toHaveLength(4));
  expect(paste).toHaveBeenCalledTimes(1);release();await queue.finish();
  expect(pasted).toEqual(['Every',' elevation.']);
 });

 it('preserves every sample across irregular callback boundaries and flushes the tail',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:null}));
  const {queue}=make();
  const audio=Float32Array.from({length:4841},(_,i)=>i/8192);
  queue.pushAudio(audio.subarray(0,111),16000);
  queue.pushAudio(audio.subarray(111,2878),16000);
  queue.pushAudio(audio.subarray(2878),16000);
  queue.enqueue();await queue.finish();
  const packets=sent().filter(r=>r.op==='push');
  expect(packets.map(r=>r.audio.length)).toEqual([1600,1600,1600,41]);
  expect(packets.flatMap(r=>r.audio)).toEqual(Array.from(audio));
 });
 it('rejects sample rate changes before the first complete packet',async()=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:null}));
  const {queue,failure}=make();queue.pushAudio(new Float32Array(100),16000);
  queue.pushAudio(new Float32Array(100),48000);
  await expect(queue.finish()).rejects.toThrow('sample rate changed');
  expect(failure).toHaveBeenCalledOnce();
  expect(transport.mock.calls.some(c=>c[1].request.op==='push')).toBe(false);
 });

 it('retains even a falsy transport rejection as a terminal failure',async()=>{
  worker.mockRejectedValue(undefined);
  const {queue,failure}=make();
  await expect(queue.finish()).rejects.toThrow('undefined');
  expect(failure).toHaveBeenCalledOnce();
 });
 it.each([8000,22050,44100,48000,96000])('keeps packet geometry at %i Hz',async rate=>{
  worker.mockImplementation(async(_c,{request:r})=>({...r,mode:'append-only',text:null}));
  const {queue}=make();const count=Math.round(rate*.1);
  const audio=Float32Array.from({length:count*2+7},(_,i)=>i/(count*3));
  queue.pushAudio(audio.subarray(0,3),rate);queue.pushAudio(audio.subarray(3),rate);
  queue.enqueue();await queue.finish();
  const packets=sent().filter(r=>r.op==='push');
  expect(packets.map(r=>r.audio.length)).toEqual([count,count,7]);
  expect(packets.every(r=>r.rate===rate)).toBe(true);
  expect(packets.flatMap(r=>r.audio)).toEqual(Array.from(audio));
 });

});


describe('privacy-preserving delivery attribution', () => {
 it('names text units explicitly for astral and multibyte characters', () => {
  expect(textLengths(' é😀', 'suffix')).toEqual({suffix_utf16_units:4,suffix_utf8_bytes:7,suffix_unicode_scalars:3});
 });
 it('correlates native paste identities and reconciles a completed stream without claiming field receipt', async () => {
  worker.mockImplementation(async (_c,{request:r}) => ({...r,mode:'append-only',text:r.op==='start'?null:'Private_SENTINEL é😀'}));
  const paste=vi.fn(async()=>{});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn(),17);
  queue.pushAudio(new Float32Array(327),16000);queue.enqueue();await queue.finish();await queue.finish();
  const events=quality();
  const requested=events.find(e=>e.event==='delivery_requested');
  expect(paste).toHaveBeenCalledWith('Private_SENTINEL é😀', {session:requested.session,dictationSessionId:17,deliverySeq:1,hypothesisSeq:1});
  const terminal=events.filter(e=>e.event==='terminal');expect(terminal).toHaveLength(1);
  expect(terminal[0]).toMatchObject({outcome:'finished',accepted_equals_dispatched:true,captured_samples:327,enqueued_samples:327,responded_samples:327,buffered_samples:0,dispatched_count:1});
  // Rust records that a desktop paste never observes the field's content.
  expect(events.some(e=>'destination_content_observation' in e)).toBe(false);
  expect(JSON.stringify(events)).not.toContain('Private_SENTINEL');
  expect(events.every(e=>e.session===requested.session)).toBe(true);
 });
 it('reports coalescing and a pending delivery without mistaking it for lost recognition', async () => {
  let n=0;worker.mockImplementation(async (_c,{request:r}) => ({...r,mode:'append-only',text:r.op==='start'?null:['A','A b','A bc'][n++]}));
  let release!:()=>void;const paste=vi.fn(async()=>{if(paste.mock.calls.length===1)await new Promise<void>(done=>{release=done;});});
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn());queue.pushAudio(new Float32Array(4800),16000);
  await vi.waitFor(()=>expect(requests()).toHaveLength(4));release();await queue.finish();
  const deliveries=quality().filter(e=>e.event==='delivery_requested');
  expect(deliveries.map(e=>[e.delivery_seq,e.hypothesis_seq,e.coalesced_hypotheses])).toEqual([[1,1,0],[2,3,1]]);
  expect(deliveries[1].pending_age_ms).toBeGreaterThanOrEqual(0);
  expect(quality()[quality().length-1]).toMatchObject({outcome:'incomplete',dispatched_count:2,accepted_equals_dispatched:true});
 });
 it('keeps uncertain delivery explicit and does not leak rejection content', async () => {
  worker.mockImplementation(async (_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:'secret_SENTINEL'}));
  const queue=new DictationStream(async()=>{throw new Error('secret_SENTINEL /private/path window title');},vi.fn(),vi.fn(),vi.fn());
  queue.pushAudio(new Float32Array(1600),16000);await expect(queue.finish()).resolves.toEqual({undelivered:'secret_SENTINEL',uncertain:true,complete:false,text:''});
  expect(quality().find(e=>e.event==='delivery_failed')).toMatchObject({delivery_seq:1,outcome:'uncertain'});
  expect(quality()[quality().length-1]).toMatchObject({outcome:'failed',failed_delivery_seq:1,pending_delivery_count:0,dispatched_count:0,accepted_equals_dispatched:false});
  expect(JSON.stringify(quality())).not.toContain('SENTINEL');
 });
 it('keeps diagnostics rejection independent of successful dictation', async () => {
  transport.mockImplementation(async (_c,{request:r})=>{if(r.op==='quality')throw new Error('disk unavailable');return {...r,mode:'append-only',text:r.op==='start'?null:'Hello'};});
  const {queue,paste,failure}=make();queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();await queue.finish();
  expect(paste).toHaveBeenCalledOnce();expect(failure).not.toHaveBeenCalled();
 });
});


describe('bounded diagnostic transport', () => {
 it('drops excess diagnostic requests and reports gaps without blocking capture or paste', async () => {
  let n=0;const releases:Array<()=>void>=[];
  transport.mockImplementation(async (_c,{request:r})=>{
   if(r.op==='quality')return new Promise<void>(done=>releases.push(done));
   return {...r,mode:'append-only',text:r.op==='start'?null:'x'.repeat(++n)};
  });
  const {queue,paste}=make();queue.pushAudio(new Float32Array(1600*20),16000);
  await vi.waitFor(()=>expect(requests()).toHaveLength(21));
  expect(releases).toHaveLength(32);expect(paste).toHaveBeenCalledTimes(20);
  releases.forEach(release=>release());await Promise.resolve();await Promise.resolve();await Promise.resolve();
  queue.enqueue();await queue.finish();
  expect(quality()[quality().length-1]).toMatchObject({event:'terminal',outcome:'finished'});
  expect(quality()[quality().length-1].quality_dropped).toBeGreaterThan(0);
  releases.forEach(release=>release());
 });
});


describe('exact suffix preservation with attributed diagnostics', () => {
 it.each([
  ['Every elevat', 'Every elevation.'],
  ['Hello', 'Hello, world!'],
  ['I can', "I can't."],
  [' leading', ' leading  spaces '],
  ['line\n', 'line\n\tindent'],
  ['café', 'café 😀世界'],
  ['Unicode', 'Unicode\u00a0space\u2003end'],
  ['https://', 'https://example.test/a_b?x=2026-09-15'],
 ])('preserves the exact final payload for %j', async (first, final) => {
  worker.mockImplementation(async (_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:r.op==='finish'?final:first}));
  const {queue,paste}=make();queue.pushAudio(new Float32Array(1600),16000);queue.enqueue();await queue.finish();
  expect(paste.mock.calls.map(c=>c[0]).join('')).toBe(final);
  expect(quality()[quality().length-1]).toMatchObject({outcome:'finished',accepted_equals_dispatched:true,...textLengths(final,'dispatched')});
 });
 it('waits for an in-flight dispatch on cancellation and reports its weaker outcome', async () => {
  worker.mockImplementation(async (_c,{request:r})=>({...r,mode:'append-only',text:r.op==='push'?'Hello':null}));
  let release!:()=>void;const paste=vi.fn(async()=>new Promise<void>(done=>{release=done;}));
  const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn());queue.pushAudio(new Float32Array(1600),16000);
  await vi.waitFor(()=>expect(release).toBeDefined());queue.cancel();
  expect(quality().some(e=>e.event==='terminal')).toBe(false);release();await queue.finish();
  expect(quality()[quality().length-1]).toMatchObject({outcome:'cancelled',dispatched_count:1});
 });
});


it('keeps coalesced delivery linked to a recorded hypothesis when identical replies repeat', async () => {
 let n=0;worker.mockImplementation(async (_c,{request:r})=>({...r,mode:'append-only',text:r.op==='start'?null:['A','A b','A b'][n++]}));
 let release!:()=>void;const paste=vi.fn(async()=>{if(paste.mock.calls.length===1)await new Promise<void>(done=>{release=done;});});
 const queue=new DictationStream(paste,vi.fn(),vi.fn(),vi.fn());queue.pushAudio(new Float32Array(4800),16000);
 await vi.waitFor(()=>expect(requests()).toHaveLength(4));release();await queue.finish();
 const hypotheses=quality().filter(e=>e.event==='hypothesis').map(e=>e.hypothesis_seq);
 const deliveries=quality().filter(e=>e.event==='delivery_requested').map(e=>e.hypothesis_seq);
 expect(hypotheses).toEqual([1,2]);expect(deliveries).toEqual([1,2]);
});

it('uses ten ordered audio requests per second and flushes Stop without waiting for another callback', async () => {
 worker.mockImplementation(async (_c,{request:r})=>({...r,mode:'append-only',text:null}));
 const {queue}=make();
 const audio=Float32Array.from({length:44117},(_,i)=>Math.sin(i/37));
 for(let offset=0;offset<audio.length;offset+=882) queue.pushAudio(audio.subarray(offset,offset+882),44100);
 queue.enqueue(); await queue.finish();
 const pushes=requests().filter(r=>r.op==='push');
 expect(pushes).toHaveLength(11);
 expect(pushes.slice(0,10).every(r=>r.audio.length===4410)).toBe(true);
 expect(pushes[10].audio.length).toBe(17);
 expect(pushes.flatMap(r=>r.audio)).toEqual(Array.from(audio));
 expect(requests()[requests().length-1]?.op).toBe('finish');
 expect(quality()[quality().length-1]).toMatchObject({captured_samples:44117,enqueued_samples:44117,responded_samples:44117,buffered_samples:0});
});

it('packs samples as little-endian float32 in base64, exactly and at any offset', () => {
 // 1 and -0.5 in IEEE 754 single precision, least significant byte first.
 expect(packSamples(Float32Array.of(1,-0.5))).toBe(btoa(String.fromCharCode(0,0,128,63,0,0,0,191)));
 expect(packSamples(new Float32Array(0))).toBe('');
 // A view into a longer buffer packs only its own samples.
 const whole=Float32Array.from({length:10},(_,i)=>i/7);
 expect(unpack(packSamples(whole.subarray(3,8)))).toEqual(Array.from(whole.subarray(3,8)));
 // A second of 96 kHz audio, the longest packet the worker takes, with
 // values a float32 rounds, the smallest subnormal and negative zero.
 const long=Float32Array.from({length:96000},(_,i)=>Math.sin(i/37)/3);
 long.set([0,-0,1e-45,3.4028234663852886e38,-1],5);
 const round=unpack(packSamples(long));
 expect(round).toHaveLength(96000);
 expect(round.every((sample,index)=>Object.is(sample,long[index]))).toBe(true);
});

it('counts Unicode metrics without changing TextEncoder semantics', () => {
  const samples = ['', 'ASCII', 'é中😀', '\ud800', '\udc00', '\ud800A\udc00', '👩‍💻'];
  for (let point = 0; point <= 0x10ffff; point += 997) samples.push(String.fromCodePoint(point));
  for (const text of samples) expect(textLengths(text, 'text')).toEqual({
    text_utf16_units: text.length, text_utf8_bytes: new TextEncoder().encode(text).length,
    text_unicode_scalars: Array.from(text).length,
  });
});
