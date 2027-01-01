import { describe, expect, it, vi } from "vitest";
import { useStore } from "@/store/useStore";
const transport=vi.hoisted(()=>vi.fn());
vi.mock("@tauri-apps/api/core",()=>({invoke:transport}));
import { beginNativeCapture, nativeStereoToMono, parseNativeBatch, type NativeCaptureApi, type NativeCaptureIdentity, type NativeCaptureReceipt } from "./nativeCapture";
const identity: NativeCaptureIdentity = {captureId:"capture-1",sessionId:1,generation:0};
const source = {selectionToken:"chosen",name:"source",label:"Microphone",index:4,objectSerial:"99",isMonitor:false};
const descriptor = {...identity,source,format:"s16le",sampleRate:44100,channels:2,channelMap:["front-left","front-right"],frameBytes:4,maxFrames:26460000};
function receipt(ack=0, stopped=true, healthy=true): NativeCaptureReceipt {
  return {state:stopped?"stopped":"stopping",producedFrames:2,lastSequence:1,corkAcknowledged:stopped,
    barrierAcknowledged:stopped,limitReached:false,acknowledgedSequence:ack,health:{healthy,reason:healthy?null:"source moved"}};
}
function packet(ack=0, include=true, changes: Record<string,unknown>={}): Uint8Array {
  const blocks=include?[{sequence:1,frameStart:0,frames:2,byteOffset:0,byteLength:8}]:[];
  const header=new TextEncoder().encode(JSON.stringify({version:1,...identity,blocks,receipt:receipt(ack),...changes}));
  const raw=new Uint8Array(4+header.length+(include?8:0));const view=new DataView(raw.buffer);view.setUint32(0,header.length,true);raw.set(header,4);
  if(include){view.setInt16(4+header.length,16384,true);view.setInt16(6+header.length,0,true);view.setInt16(8+header.length,-32768,true);view.setInt16(10+header.length,-32768,true);}
  return raw;
}
function mockApi(): NativeCaptureApi {
  return {begin:vi.fn(async()=>descriptor),stop:vi.fn(async()=>receipt()),cancel:vi.fn(async()=>undefined),
    drain:vi.fn(async request=>packet(request.ackThroughSequence,request.ackThroughSequence===0))};
}
function callbacks(api:NativeCaptureApi) {
  return {sessionId:1,generation:0,selectionToken:"chosen",api,pollMs:1,timeoutMs:1000,
    onSamples:vi.fn((samples:Float32Array)=>samples.length),onInterrupted:vi.fn(),onLimit:vi.fn()};
}
describe("native capture protocol and ownership",()=>{
  it("binds complete packet identity, bounded extents and unknown fields",()=>{
    expect(parseNativeBatch(packet(),identity).blocks.length).toBe(1);
    for(const changes of [{sessionId:2},{version:2},{extra:true},{blocks:[{sequence:1,frameStart:0,frames:2,byteOffset:1,byteLength:8}]}])
      expect(()=>parseNativeBatch(packet(0,true,changes),identity)).toThrow();
    const extra=new Uint8Array(packet().length+1);extra.set(packet());expect(()=>parseNativeBatch(extra,identity)).toThrow();
    expect(()=>parseNativeBatch([256],identity)).toThrow();
  });
  it("converts unequal, antiphase and full-scale stereo without overflow",()=>{
    const bytes=new Uint8Array(12),v=new DataView(bytes.buffer);
    [[32767,-32767],[-32768,-32768],[16384,0]].forEach((pair,i)=>pair.forEach((n,c)=>v.setInt16(i*4+c*2,n,true)));
    expect([...nativeStereoToMono(bytes)]).toEqual([0,-1,.25]);
  });
  it("does not drain before activation and confirms final ACK before stop success",async()=>{
    const api=mockApi(),opts=callbacks(api),session=await beginNativeCapture(opts);
    expect(api.drain).not.toHaveBeenCalled();
    const done=await session.stopAndDrain();
    expect(opts.onSamples).toHaveBeenCalledTimes(1);
    expect([...opts.onSamples.mock.calls[0]![0]]).toEqual([.25,-1]);
    expect(done.acknowledgedSequence).toBe(1);
    expect(api.drain).toHaveBeenNthCalledWith(2,{...identity,ackThroughSequence:1},true);
    expect(await session.stopAndDrain()).toBe(done);expect(api.cancel).not.toHaveBeenCalled();
  });
  it("accepts exact replay without appending twice and rejects changed replay",async()=>{
    for(const changed of [false,true]) {
      const api=mockApi();let count=0;
      api.drain=vi.fn(async()=>{count++;if(count===1)return packet();if(count===2){const p=packet();if(changed)p[p.length-1]=(p[p.length-1] ?? 0)^1;return p;}return packet(1,false);});
      const opts=callbacks(api),session=await beginNativeCapture(opts);
      if(changed)await expect(session.stopAndDrain()).rejects.toThrow("Conflicting");
      else await session.stopAndDrain();
      expect(opts.onSamples).toHaveBeenCalledTimes(1);
    }
  });
  it("never ACKs a partially retained block",async()=>{
    const api=mockApi(),opts=callbacks(api);opts.onSamples.mockImplementation(()=>1);
    const session=await beginNativeCapture(opts);
    await expect(session.stopAndDrain()).rejects.toThrow("not fully retained");
    expect(api.drain).toHaveBeenCalledTimes(1);expect(opts.onInterrupted).toHaveBeenCalledOnce();
  });
  it("invalidates output immediately on unhealthy receipt but drains received prefix",async()=>{
    const api=mockApi();api.stop=vi.fn(async()=>receipt(0,true,false));
    const opts=callbacks(api),events:string[]=[];opts.onInterrupted.mockImplementation(()=>events.push('invalid'));
    opts.onSamples.mockImplementation(samples=>{events.push('samples');return samples.length;});
    const session=await beginNativeCapture(opts);await expect(session.stopAndDrain()).rejects.toThrow('source moved');
    expect(events).toEqual(['invalid','samples']);expect(api.cancel).not.toHaveBeenCalled();
  });
  it("tells a microphone that stopped sending from audio that a busy computer lost",async()=>{
    // Recording loss is a second of missing audio, in both. Only then does some still come.
    for(const [comes,reason] of [[false,"Native microphone stopped delivering audio"],[true,"capture-duration-deficit"]] as const) {
      const api=mockApi(),opts=callbacks(api);const clock=performance.now.bind(performance);
      const session=await beginNativeCapture(opts);
      const late=vi.spyOn(performance,"now").mockImplementation(()=>clock()+1100);
      try {
        const lost={...receipt(),health:{healthy:false,reason:"capture-duration-deficit"}};
        api.drain=vi.fn(async()=>packet(0,comes,{receipt:lost}));
        session.startDelivery();await vi.waitFor(()=>expect(opts.onInterrupted).toHaveBeenCalledOnce());
        expect(opts.onInterrupted).toHaveBeenCalledWith(reason);
      } finally { late.mockRestore();await session.cancel(); }
    }
  });
  it("rejects delivery gaps and future ACKs",async()=>{
    for(const bad of [packet(1),packet(0,true,{blocks:[{sequence:2,frameStart:2,frames:2,byteOffset:0,byteLength:8}],receipt:{...receipt(),lastSequence:2,producedFrames:4}})]){
      const api=mockApi();api.drain=vi.fn(async()=>bad);const opts=callbacks(api),session=await beginNativeCapture(opts);
      await expect(session.stopAndDrain()).rejects.toThrow();expect(opts.onSamples).not.toHaveBeenCalled();
    }
  });
  it("cancels exactly the owned handle and ignores a late drain response",async()=>{
    let resolve!: (value:unknown)=>void;const api=mockApi();api.drain=vi.fn(()=>new Promise(r=>{resolve=r;}));
    const opts=callbacks(api),session=await beginNativeCapture(opts);session.startDelivery();
    await new Promise(r=>setTimeout(r,5));await session.cancel();resolve(packet());await new Promise(r=>setTimeout(r,5));
    expect(opts.onSamples).not.toHaveBeenCalled();expect(api.cancel).toHaveBeenCalledExactlyOnceWith(identity);
  });
  it("a cancelled capture neither stops nor polls, and says it was cancelled",async()=>{
    // Cancelled before Stop: no Stop is sent for a capture that is gone.
    const api=mockApi(),opts=callbacks(api),session=await beginNativeCapture(opts);
    await session.cancel();session.startDelivery();await new Promise(r=>setTimeout(r,5));
    await expect(session.stopAndDrain()).rejects.toThrow("Native capture cancelled");
    expect(api.drain).not.toHaveBeenCalled();expect(api.stop).not.toHaveBeenCalled();
    expect(opts.onInterrupted).not.toHaveBeenCalled();
    // Cancelled while Stop waits for the tail: the wait ends with the same reason.
    const slow=mockApi();let release!: (value:unknown)=>void;slow.stop=vi.fn(()=>new Promise(r=>{release=r;}));
    const slowOptions=callbacks(slow),stopping=await beginNativeCapture(slowOptions);
    const stopped=stopping.stopAndDrain();const outcome=expect(stopped).rejects.toThrow("Native capture cancelled");
    await new Promise(r=>setTimeout(r,5));await stopping.cancel();release(receipt());await outcome;
    expect(slowOptions.onInterrupted).not.toHaveBeenCalled();
    expect(stopping.stopAndDrain()).toBe(stopped);
  });
  it("polls only between activation and Stop",async()=>{
    const api=mockApi(),opts=callbacks(api),session=await beginNativeCapture(opts);
    await new Promise(r=>setTimeout(r,5));expect(api.drain).not.toHaveBeenCalled();
    await session.stopAndDrain();
    const drains=vi.mocked(api.drain).mock.calls.length,stops=vi.mocked(api.stop).mock.calls.length;
    // Activation after Stop starts nothing, and a second Stop is the first one's answer.
    session.startDelivery();await session.stopAndDrain();await new Promise(r=>setTimeout(r,5));
    expect(api.drain).toHaveBeenCalledTimes(drains);expect(api.stop).toHaveBeenCalledTimes(stops);
  });
  it("waits between Stop rounds only after a round that delivered nothing",async()=>{
    // 37 ms is the wait between rounds here and no other timer's length.
    const waits=()=>vi.mocked(setTimeout).mock.calls.filter(call=>call[1]===37).length;
    vi.spyOn(globalThis,"setTimeout");
    try{
      // The first round's drain delivers the tail, the second acknowledges it: no wait.
      const api=mockApi(),session=await beginNativeCapture({...callbacks(api),pollMs:37});
      expect((await session.stopAndDrain()).acknowledgedSequence).toBe(1);
      expect(api.stop).toHaveBeenCalledTimes(2);expect(api.drain).toHaveBeenCalledTimes(2);expect(waits()).toBe(0);
      // The capture thread hasn't stopped at the first round, which delivers nothing: one wait.
      const slow=mockApi();let round=0;
      slow.stop=vi.fn(async()=>receipt(0,++round>1));
      slow.drain=vi.fn(async request=>round===1?packet(0,false,{receipt:receipt(0,false)}):packet(request.ackThroughSequence,request.ackThroughSequence===0));
      const late=await beginNativeCapture({...callbacks(slow),pollMs:37});
      expect((await late.stopAndDrain()).acknowledgedSequence).toBe(1);
      expect(slow.stop).toHaveBeenCalledTimes(3);expect(waits()).toBe(1);
    }finally{vi.mocked(setTimeout).mockRestore();}
  });
  it("sends the meter's level with the read after the audio that moved it, and only then",async()=>{
    const answers=[packet(),packet(1,false),new Promise(()=>{})];
    transport.mockImplementation(async(name)=>name==="native_capture_begin"?descriptor:name==="native_capture_drain"?answers.shift():undefined);
    const session=await beginNativeCapture({...callbacks(mockApi()),api:undefined,
      onSamples:samples=>{useStore.getState().setAudioLevel(.4);return samples.length;}});
    session.startDelivery();
    const levels=()=>transport.mock.calls.filter(([name])=>name==="native_capture_drain").map(([,args])=>args.level);
    await vi.waitFor(()=>expect(levels()).toHaveLength(3));
    expect(levels()).toEqual([null,.4,null]);await session.cancel();
  });
  it("sends Stop past a batch in flight, and keeps that batch before final ACK",async()=>{
    let resolve!: (value:unknown)=>void; const api=mockApi(); let first=true;
    api.drain=vi.fn(request=>{if(first){first=false;return new Promise(r=>{resolve=r;});}return Promise.resolve(packet(request.ackThroughSequence,false));});
    const opts=callbacks(api),session=await beginNativeCapture(opts);session.startDelivery();
    await new Promise(r=>setTimeout(r,5));const stopping=session.stopAndDrain();
    // Rust holds a poll for its batch, and Stop is what ends that wait.
    expect(api.stop).toHaveBeenCalledOnce();await new Promise(r=>setTimeout(r,5));
    expect(api.drain).toHaveBeenCalledOnce();resolve(packet());
    await stopping;expect(opts.onSamples).toHaveBeenCalledTimes(1);expect(api.drain).toHaveBeenCalledTimes(2);
    expect(api.drain).toHaveBeenLastCalledWith({...identity,ackThroughSequence:1},true);
    // A Stop that fails while that batch is in flight is told once, after it.
    const failing=mockApi();let late!: (value:unknown)=>void;
    failing.drain=vi.fn(()=>new Promise(r=>{late=r;}));failing.stop=vi.fn(async()=>{throw new Error("stop refused");});
    const failingOptions=callbacks(failing),refused=await beginNativeCapture(failingOptions);refused.startDelivery();
    await new Promise(r=>setTimeout(r,5));const outcome=expect(refused.stopAndDrain()).rejects.toThrow("stop refused");
    await new Promise(r=>setTimeout(r,5));expect(failingOptions.onInterrupted).not.toHaveBeenCalled();late(packet());await outcome;
    expect(failingOptions.onSamples).toHaveBeenCalledOnce();expect(failingOptions.onInterrupted).toHaveBeenCalledOnce();
  });
  it("polls again at once after audio, and waits only after a poll that brought none",async()=>{
    // 37 ms is the wait between polls here and no other timer's length.
    const waits=(ms:number)=>vi.mocked(setTimeout).mock.calls.filter(call=>call[1]===ms).length;
    vi.spyOn(globalThis,"setTimeout");
    try{
      const api=mockApi();let hold!: (value:unknown)=>void;
      const answers=[packet(),packet(1,false),new Promise(r=>{hold=r;}),packet(1,false)];
      api.drain=vi.fn(async()=>answers.shift());
      const opts={...callbacks(api),pollMs:37},session=await beginNativeCapture(opts);session.startDelivery();
      await new Promise(r=>setTimeout(r,90));expect(api.drain).toHaveBeenCalledTimes(3);
      // At once after activation and after the audio, then once after the empty poll.
      expect(waits(0)).toBe(2);expect(waits(37)).toBe(1);
      expect(opts.onSamples).toHaveBeenCalledOnce();const done=session.stopAndDrain();hold(packet(1,false));await done;
    }finally{vi.mocked(setTimeout).mockRestore();}
  });
  it("fails bounded missing drain and missing tail acknowledgement",async()=>{
    const stalled=mockApi();stalled.drain=vi.fn(()=>new Promise(()=>{}));
    const stalledOptions={...callbacks(stalled),timeoutMs:5};const waiting=await beginNativeCapture(stalledOptions);
    await expect(waiting.stopAndDrain()).rejects.toThrow("timed out");expect(stalledOptions.onInterrupted).toHaveBeenCalledOnce();
    const incomplete=mockApi();incomplete.drain=vi.fn(async request=>packet(request.ackThroughSequence,request.ackThroughSequence===0,
      {receipt:{...receipt(request.ackThroughSequence),barrierAcknowledged:false}}));
    const session=await beginNativeCapture(callbacks(incomplete));await expect(session.stopAndDrain()).rejects.toThrow("tail unconfirmed");
  });
  it("rejects changed selected source or unexpected descriptor fields",async()=>{
    for(const reply of [{...descriptor,source:{...source,selectionToken:"other"}},{...descriptor,unknown:true}]){
      const api=mockApi();api.begin=vi.fn(async()=>reply);await expect(beginNativeCapture(callbacks(api))).rejects.toThrow();
      expect(api.drain).not.toHaveBeenCalled();
    }
  });
  it("closes the microphone Rust opened before it says it refused the reply",async()=>{
    // Rust records from its answer on, and only this identity ends that
    // capture: left alone, it recorded on and then held up every later start.
    const events:string[]=[],api=mockApi();
    api.begin=vi.fn(async()=>({...descriptor,sampleRate:48000}));
    api.cancel=vi.fn(async()=>{await new Promise(r=>setTimeout(r,5));events.push('closed');});
    await beginNativeCapture(callbacks(api)).catch(error=>events.push(error.message));
    expect(events).toEqual(['closed','Native capture descriptor mismatch']);
    expect(api.cancel).toHaveBeenCalledExactlyOnceWith(identity);
    // The refusal is the reason told, also when the cancel fails.
    const failing=mockApi();failing.begin=api.begin;failing.cancel=vi.fn(async()=>{throw new Error('No active native capture');});
    await expect(beginNativeCapture(callbacks(failing))).rejects.toThrow('descriptor mismatch');
    // A refused reply that came too late is cancelled as well.
    let resolve!: (value:unknown)=>void;const late=mockApi();late.begin=vi.fn(()=>new Promise(r=>{resolve=r;}));
    await expect(beginNativeCapture({...callbacks(late),timeoutMs:5})).rejects.toThrow('timed out');
    resolve({...descriptor,sampleRate:48000});await new Promise(r=>setTimeout(r,1));
    expect(late.cancel).toHaveBeenCalledExactlyOnceWith(identity);
  });
  it("records from a source without a description, as the microphone list offers it",async()=>{
    const api=mockApi();api.begin=vi.fn(async()=>({...descriptor,source:{...source,label:""}}));
    const session=await beginNativeCapture(callbacks(api));
    expect((await session.stopAndDrain()).acknowledgedSequence).toBe(1);expect(api.cancel).not.toHaveBeenCalled();
  });
  it("bounds missing replies and cancels late successful begin",async()=>{
    let resolve!: (value:unknown)=>void;const api=mockApi();api.begin=vi.fn(()=>new Promise(r=>{resolve=r;}));
    // Named apart from a poll or Stop that times out: the microphone didn't start.
    await expect(beginNativeCapture({...callbacks(api),timeoutMs:5})).rejects.toThrow('Native capture start timed out');
    resolve(descriptor);await new Promise(r=>setTimeout(r,1));expect(api.cancel).toHaveBeenCalledExactlyOnceWith(identity);
  });
});
