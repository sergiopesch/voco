import path from 'node:path';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { prepareEvidence, productionShell, openRenderer, routeTauriModules, routeAppShell, installRendererMocks } from './renderer-fixture.mjs';
// Native source selection, the onboarding voice test and native/WebKit capture-failure
// recovery in the actual App, hooks, store and ControlPanel; every native/media boundary
// is mocked. These checks never request host microphone access or model inference.
const { out, save } = await prepareEvidence(import.meta.url, [
    'src/main.tsx', 'src/styles.css', 'src/lib/shortcutPresentation.ts', 'src/lib/windowRemap.ts', 'src/types/index.ts', 'src/App.tsx', 'src/components/ControlPanel.tsx', 'src/components/Onboarding.tsx', 'src/lib/dictationRecording.ts', 'src/lib/dictationStream.ts', 'src/lib/microphoneRefresh.ts', 'src/lib/audioInput.ts', 'src/store/useStore.ts', 'src/lib/nativeCapture.ts', 'src/lib/plainFailure.ts', 'src/lib/nativeCaptureAudit.ts', 'src/lib/captureDescriptor.ts', 'src/lib/tauri.ts', 'src/lib/nativeCaptureSettings.ts', 'src/hooks/useNativeCaptureSettings.ts', 'src/components/NativeMicrophoneSettings.tsx', 'src/hooks/useDictation.ts'
]);
// Mirror the production entry point's CSS imports, including its packaged fonts.
const shell = await productionShell(out);
const results = [], errors = [], consoleWarnings = [];
let server, browser, page, origin;
// The recorder below fails in its own words, as Rust and the C shim do; a person reads these (plainFailure.ts).
const plainWords = {
    disconnected: 'The microphone was disconnected or stopped working. Check its connection, then try again.',
    noServer: "VOCO can't reach your system's sound server. Try again in a moment. If that doesn't help, sign out and back in.",
    noPipeWire: "VOCO couldn't find PipeWire's PulseAudio service. Check that pipewire-pulse is installed and running, then try again.",
    listChanged: 'The microphone list changed. Choose Refresh devices in Settings, then try again.',
    silence: "Your microphone sent only silence. Check in your sound settings that it isn't muted or turned down to zero, then try again.",
    field: "VOCO couldn't use the text field in your browser. Click in the field, then start again.",
    failed: "VOCO couldn't record from the microphone. Try again. If it happens again, choose a microphone in Settings.",
    busy: 'Microphone could not be read; it may be busy. Close other programs that use the microphone, or choose another one in Settings.',
};
const chooseNative = async value => {
    await page.getByRole('combobox', { name: 'Microphone', exact: true }).click();
    await page.getByRole('listbox', { name: 'Microphone', exact: true }).locator(`[data-value="${value}"]`).click();
};
try {
    ({ server, browser, page, origin } = await openRenderer(errors));
    page.on('console', message => { if (['warning', 'error'].includes(message.type())) consoleWarnings.push({ type: message.type(), text: message.text() }); });
    await routeTauriModules(page, 'export const invoke=(name,args)=>window.nativeInvoke(name,args); export class Channel {}');
    await routeAppShell(page, shell);
    await installRendererMocks(page, { worklet: true });
    await page.addInitScript(() => {
        Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
            writeText: async text => {
                if (window.failClipboard) throw Error('Fixture clipboard unavailable');
                window.copiedText = text;
            }
        } });
        window.nativeCommands=[];window.auditUploads=[];
        window.captureScenario=new URL(location.href).searchParams.get('scenario')||'enabled';
        window.catalogError=new URL(location.href).searchParams.get('catalogError');
        // A launch noted before the renderer loads, as a cold launch from the launcher has.
        if(new URL(location.href).searchParams.get('onboarded')==='1')window.config.onboardingCompleted=true;
        if(new URL(location.href).searchParams.get('launcher')==='pending')window.activationPending=true;
        // An X11 session, whose popover closes on any focus loss.
        if(new URL(location.href).searchParams.get('session')==='x11'){
          const base=window.nativeCall;
          window.nativeCall=async(name,args)=>{const value=await base(name,args);return name==='getRuntimeDiagnostics'?{...value,sessionType:'x11-or-other'}:value;};
        }
        window.source={selectionToken:'token-1',name:'fixture-source',label:'Public fixture source',index:62,objectSerial:'62',isMonitor:false};
        window.catalog={revision:'r1',sources:[window.source],defaultSelectionToken:'token-1'};
        // VOCO's process outlives its page. Stood in for by the tab's session
        // storage, it remembers which microphone the person chose.
        window.rust=new URL(location.href).searchParams.get('choice');
        if(window.rust) window.catalog={...window.catalog,chosenSelectionToken:sessionStorage.getItem('chosen'),
          sources:[window.source,...(window.rust==='unplugged'?[]:[{...window.source,selectionToken:'token-2',name:'fixture-headset',label:'Public fixture headset',index:63,objectSerial:'63'}])]};
        window.nativeInvoke=async(name,args)=>{
          window.nativeCommands.push({name,args});
          if(name==='get_crash_journal_epoch') return 1;
          if(name.endsWith('_crash_journal')) return null;
          if(name==='has_crash_recovery') return Boolean(window.crashEntries?.length);
          if(name==='list_crash_recovery') {await window.holdReview?.();return window.crashEntries??[];}
          if(name==='dismiss_crash_recovery') { window.crashEntries=(window.crashEntries??[]).filter(entry=>entry.id!==args.id); return null; }
          if(name==='speech_stream') {
            const r=args.request;
            if(['quality','diagnostic','cancel'].includes(r.op))return {};
            if(r.op==='finish'&&window.holdFinish)await window.holdFinish;
            if(window.recognitionError || window.transcriptionError)throw {message:'Speech engine unavailable for this test.'};
            const text=window.onboardingFixture ? (window.silentFixture?'':r.op==='finish'?'This is my voice test.':'This is my voice test') : (r.op==='finish'?'Fixture transcript':null);
            return {...r,mode:'append-only',text:r.op==='start'?null:text};
          }
          if(name==='native_capture_capabilities') {
            if(window.captureScenario==='pending') return new Promise(resolve=>window.resolveCapability=resolve);
            if(window.captureScenario==='error') throw Error('Capture backend has not been chosen');
            return {enabled:window.captureScenario!=='off'};
          }
          if(name==='native_capture_list_sources') {if(window.holdCatalog)await window.holdCatalog;if(window.catalogError)throw Error(window.catalogError);return window.catalog;}
          if(name==='native_capture_select_source') {if(window.selectError)throw {message:window.selectError};if(window.rust){if(args.chosen)sessionStorage.setItem('chosen',args.selectionToken);else sessionStorage.removeItem('chosen');}return window.catalog.sources.find(source=>source.selectionToken===args.selectionToken)??window.source;}
          if(name==='native_capture_begin') {
            if(window.deferBegin) await new Promise((resolve,reject)=>{window.rejectBegin=reject;});
            if(!window.allowBegin)throw Error('source-removed');
            window.captureIdentity={captureId:'capture-'+args.request.sessionId,sessionId:args.request.sessionId,generation:args.request.generation};window.stopped=false;window.ack=0;
            return {...window.captureIdentity,source:window.catalog.sources.find(source=>source.selectionToken===args.request.selectionToken)??window.source,format:'s16le',sampleRate:44100,channels:2,channelMap:['front-left','front-right'],frameBytes:4,maxFrames:26460000};
          }
          // Muted, the fixture sends five blocks, a second, of the zeros a muted microphone sends.
          const blockCount=()=>window.mutedFixture?5:4;
          const receipt=()=>({state:window.stopped?'stopped':'stopping',producedFrames:8820*blockCount(),lastSequence:blockCount(),corkAcknowledged:window.stopped,barrierAcknowledged:window.stopped,limitReached:false,acknowledgedSequence:window.ack||0,health:{healthy:!window.unhealthy,reason:window.unhealthy?'stream-failed':null}});
          if(name==='native_capture_stop'){if(window.holdStop)await window.holdStop;window.stopped=true;return receipt();}
          if(name==='native_capture_drain'){
            window.ack=args.request.ackThroughSequence;
            const blocks=window.ack===0?Array.from({length:blockCount()},(_,i)=>({sequence:i+1,frameStart:i*8820,frames:8820,byteOffset:i*35280,byteLength:35280})):[];
            const meta=new TextEncoder().encode(JSON.stringify({version:1,...window.captureIdentity,blocks,receipt:receipt()}));
            const bytes=new Uint8Array(4+meta.length+blocks.length*35280);const view=new DataView(bytes.buffer);view.setUint32(0,meta.length,true);bytes.set(meta,4);
            for(let i=4+meta.length;i<bytes.length&&!window.mutedFixture;i+=2)view.setInt16(i,Math.round(Math.sin(i/18)*8000)+(window.auditEnabled?4000:0),true);
            if(blocks.length)window.issuedFixturePcm=bytes.slice(4+meta.length);
            return bytes.buffer;
          }
          if(name==='native_capture_cancel')return null;
          throw Error('Unexpected native capture call '+name);
        };
        window.nativeHandlers = {
            debugNativeCaptureEnabled: () => window.auditEnabled===true&&window.auditUploads.length===0,
            getDesktopPasteStatus: () => ({enabled:true,available:true,streamingEnabled:true,detail:'Desktop input is ready.'}),
            pasteDesktopText: () => ({outcome:'dispatched'}),
            copyDesktopText: async args => {
                if(window.failClipboard)throw {outcome:'no-mutation',message:'Fixture clipboard unavailable',clipboardChanged:false};
                if(window.holdCopy)await window.holdCopy;
                window.copiedText=args[0];
            },
            saveDebugNativeRetainedSource: args => {
                if(!window.stopped||window.ack!==4)throw Error('Retained-source export preceded terminal ACK');
                window.auditUploads.push(new Uint8Array(args[0]));
                return '/mock-private-renderer/COMMIT.json';
            },
            getConfig: () => {
                if (window.captureScenario === 'config-error') throw new Error('Fixture settings file is malformed.');
                return { revision: 1, config: window.config };
            },
            getPanelSetupStatus: () => window.panelSetupStatus ?? {status:'active', detail:'Live panel bars and Stop are active.',canEnable:false},
            enableGnomePanel: () => { window.panelSetupStatus={status:'restart',detail:'Panel enabled. Sign out and back in to load it.',canEnable:false}; return window.panelSetupStatus; },
            takeLauncherActivation: () => { const pending=window.activationPending;window.activationPending=false;return pending; },
            getDesktopInputStatus: () => ({available:true,detail:'Desktop input is ready.'}),
        };
    });
    const captureStyledPanel = async (name, target, viewport) => {
      await page.evaluate(async () => {
        await document.fonts.load('400 14px Geist');
        await document.fonts.load('400 14px "Geist Mono"');
        await document.fonts.ready;
      });
      assert.equal(await page.title(), 'VOCO');
      assert.equal(new URL(page.url()).origin, origin);
      assert.equal(new URL(page.url()).pathname, '/app-microphone-check');
      assert.equal(await page.locator('vite-error-overlay').count(), 0);
      await page.screenshot({ path: path.join(out, name + '-first-viewport.png') });
      await target.scrollIntoViewIfNeeded();
      const proof = await target.evaluate((element) => {
        const shell = document.querySelector('.voco-panel__shell');
        const style = getComputedStyle(shell);
        const rect = element.getBoundingClientRect();
        const shellRect = shell.getBoundingClientRect();
        const visible = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
        return {
          fontFamily: getComputedStyle(document.body).fontFamily,
          fonts: [...document.fonts].filter(font => font.status === 'loaded').map(font => ({ family: font.family, status: font.status })),
          accent: getComputedStyle(document.documentElement).getPropertyValue('--voco-accent').trim(),
          display: style.display, backgroundImage: style.backgroundImage, backgroundColor: style.backgroundColor, radius: style.borderRadius,
          shell: { x: shellRect.x, y: shellRect.y, width: shellRect.width, height: shellRect.height },
          target: { x: rect.x, y: rect.y, width: rect.width, height: rect.height, text: element.textContent, clientWidth: element.clientWidth, scrollWidth: element.scrollWidth, clientHeight: element.clientHeight, scrollHeight: element.scrollHeight },
          unobstructed: visible === element || element.contains(visible),
          surface: document.querySelector('.voco-panel').dataset.surface,
        };
      });
      assert.ok(proof.fontFamily.includes('Geist'));
      assert.ok(proof.fonts.some(font => font.family.replaceAll('"', '') === 'Geist'));
      assert.ok(proof.fonts.some(font => font.family.replaceAll('"', '') === 'Geist Mono'));
      assert.equal(proof.accent, '#9ea4af');
      assert.equal(proof.display, 'grid');
      assert.ok(parseFloat(proof.radius) > 0);
      assert.ok(proof.backgroundImage !== 'none' || !['transparent', 'rgba(0, 0, 0, 0)'].includes(proof.backgroundColor));
      for (const box of [proof.shell, proof.target]) {
        assert.ok(box.width > 0 && box.height > 0 && box.x >= -1 && box.y >= -1 && box.x + box.width <= viewport.width + 1 && box.y + box.height <= viewport.height + 1, JSON.stringify(box));
      }
      assert.ok(proof.unobstructed, 'Target is covered by another element');
      assert.ok(proof.target.scrollWidth <= proof.target.clientWidth + 1 && proof.target.scrollHeight <= proof.target.clientHeight + 1, 'Target text is internally clipped');
      const png = await page.screenshot({ path: path.join(out, name + '.png') });
      const pixels = await page.evaluate(async (encoded) => {
        const data = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
        const image = await createImageBitmap(new Blob([data], { type: 'image/png' }));
        const canvas = document.createElement('canvas'); canvas.width = image.width; canvas.height = image.height;
        const context = canvas.getContext('2d'); context.drawImage(image, 0, 0); image.close();
        const rgba = context.getImageData(0, 0, canvas.width, canvas.height).data;
        const colors = new Set(); let opaque = 0;
        for (let i = 0; i < rgba.length; i += 4) { if (rgba[i + 3] > 0) opaque++; colors.add(`${rgba[i]},${rgba[i + 1]},${rgba[i + 2]},${rgba[i + 3]}`); }
        return { width: canvas.width, height: canvas.height, distinctColors: colors.size, opaquePixels: opaque };
      }, png.toString('base64'));
      assert.equal(pixels.width, viewport.width); assert.equal(pixels.height, viewport.height);
      assert.ok(pixels.distinctColors > 32 && pixels.opaquePixels > pixels.width * pixels.height / 2, 'Blank screenshot');
      await save(name + '.json', { ...proof, url: page.url(), title: await page.title(), pixels, screenshotSha256: createHash('sha256').update(png).digest('hex'), mockedPlatform: true });
    };
    if (process.env.VOCO_RENDERER_SUITE === 'onboarding') {
      const loadTest = async (scenario = 'enabled') => {
        await page.goto(origin + '/app-microphone-check?scenario=' + scenario);
        await page.waitForFunction(mode => window.store?.getState().captureBackendMode === mode, scenario === 'off' ? 'webkit' : 'native');
        await page.evaluate(() => {
          window.onboardingFixture = true; window.allowBegin = true;
          const previous = window.nativeCall;
          window.nativeCall = async (name,args) => {
            if (name === 'saveConfigPatch') {
              window.calls.push([name,...args]);
              window.config = {...window.config,...args[0]};
              return {revision:2,config:window.config};
            }
            if (name === 'getDesktopPasteStatus') {
              window.calls.push([name,...args]);
              if (window.holdPasteStatus) await window.holdPasteStatus;
              return {enabled:true,available:false,streamingEnabled:true,detail:'Pasting on Wayland requires: wl-copy.'};
            }
            if (name === 'getRuntimeDiagnostics') {
              const base = await previous(name,args);
              return {...base, desktopInput:{available:true,detail:'Input helpers are ready.'},
                desktopPaste:{enabled:true,available:false,detail:'Pasting on Wayland requires: wl-copy.'},
                ibusShortcut:{...base.ibusShortcut,setupState:'not-installed',available:false}};
            }
            return previous(name,args);
          };
        });
        await page.getByRole('button',{name:'Start test',exact:true}).waitFor();
      };
      const assertOnboardingHidden = async () => {
        await page.waitForFunction(()=>window.config.onboardingCompleted);
        assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden','Done must go directly to the tray');
        await page.waitForFunction(()=>window.calls.some(c=>c[0]==='traceHotkeyEvent'&&c[1]==='onboarding_handoff_hidden'));
        assert.deepEqual(await page.evaluate(()=>{
          const calls=window.calls.slice(window.calls.findLastIndex(c=>c[0]==='traceHotkeyEvent'&&c[1]==='onboarding_handoff_requested'));
          return calls.filter(c=>c[0]==='window:show'||c[0]==='window:setFocus'||c[0]==='presentWindow');
        }),[],'Done must not present or focus an extra window');
        // Rust sets which part of the window takes the pointer (pointer_region.rs). The window's own
        // setIgnoreCursorEvents removes the X11 input shape, which xfwm4's frame copies at the hidden size.
        const pointer=await page.evaluate(()=>window.calls.filter(c=>c[0]==='setWindowClickThrough'||c[0]==='window:setIgnoreCursorEvents'));
        assert.deepEqual(pointer.at(-1),['setWindowClickThrough',true],'The hidden window must let clicks through');
        assert.ok(pointer.every(c=>c[0]==='setWindowClickThrough'),'Only Rust sets the window\'s pointer region');
      };
      // A passed test continues to setup's words step; skipping it reaches Done.
      const finishSetup = async () => {
        await page.getByRole('button',{name:'Continue',exact:true}).click();
        await page.getByRole('button',{name:'Skip for now',exact:true}).click();
        await page.getByRole('button',{name:'Done',exact:true}).click();
      };
      const noOutput = async () => {
        const calls = await page.evaluate(() => window.calls.map(c=>c[0]));
        assert.ok(!calls.includes('pasteDesktopText'));
        assert.ok(!calls.includes('insertText'));
        assert.ok(!calls.includes('copyDesktopText'));
        assert.ok(!calls.includes('startBrowserField'));
        assert.equal(await page.evaluate(() => window.copiedText),undefined);
        assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='speech_stream'&&c.args.request.op==='quality')),false);
      };
      for (const scenario of ['onboarding-toggle', 'dictation-toggle', 'dictation-stop', 'browser-stop']) {
        await loadTest();
        await page.evaluate(scenario => {
          const previous = window.nativeInvoke;
          window.nativeInvoke = async (name,args) => {
            if (name === 'native_capture_select_source') {
              await new Promise(resolve => { window.finishSelection = resolve; });
            }
            return previous(name,args);
          };
          if (scenario !== 'onboarding-toggle') window.store.getState().setSurface('hidden');
        }, scenario);
        if (scenario === 'onboarding-toggle') {
          await page.getByRole('button',{name:'Start test',exact:true}).click();
        } else {
          await page.evaluate(scenario => window.listeners['voco:toggle-dictation']({payload:
            scenario === 'browser-stop' ? {triggerId:'browser:pending-test',action:'start'} : null}), scenario);
        }
        await page.waitForFunction(()=>Boolean(window.finishSelection));
        await page.evaluate(scenario => {
          window.listeners['voco:toggle-dictation']({payload: scenario.endsWith('-stop') ? {action:'stop'} : null});
          window.finishSelection();
        }, scenario);
        await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
        // Allow the original async handler and any incorrectly admitted start to settle.
        await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,100)));
        assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false,scenario);
        assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='getDesktopPasteStatus')),false,scenario);
        assert.equal(await page.evaluate(()=>window.store.getState().status),'idle',scenario);
        if (scenario === 'onboarding-toggle') assert.equal(await page.evaluate(()=>window.store.getState().surface),'onboarding');
        if (scenario === 'browser-stop') assert.ok(await page.evaluate(()=>window.calls.some(c=>c[0]==='releaseBrowserRecording'&&c[1]==='browser:pending-test')));
        await noOutput();
        results.push({case:scenario+'-cancels-pending-microphone-setup',passed:true});
      }
      for (const problem of ['missing-helper', 'no-uinput-access', 'probe-failed', 'probe-timeout']) {
        await loadTest();
        await page.evaluate(problem => {
          const previous = window.nativeCall;
          window.nativeCall = async (name, args) => {
            if (name === 'getPanelSetupStatus') return window.panelSetupStatus ?? {status:'active', detail:'Live panel bars and Stop are active.',canEnable:false};
            if (name === 'enableGnomePanel') { window.panelSetupStatus={status:'restart',detail:'Panel enabled. Sign out and back in to load it.',canEnable:false}; return window.panelSetupStatus; }
            if (name === 'takeLauncherActivation') { const pending=window.activationPending;window.activationPending=false;return pending; }
            if (name === 'getDesktopInputStatus') {
              window.calls.push([name, ...args]);
              if (window.setupRepaired) return {available:true,detail:'Desktop input is ready.'};
              if (problem === 'probe-failed') throw new Error('Input check unavailable');
              if (problem === 'probe-timeout') return new Promise(()=>{});
              return {available:false,detail:problem === 'missing-helper'
                ? 'Pasting on Wayland requires: wl-copy.'
                : "VOCO can't open /dev/uinput, so it can't send the paste keys. Sign out and back in once after installing VOCO; if that doesn't help, see Platform support: Access to /dev/uinput."};
            }
            return previous(name,args);
          };
        }, problem);
        await page.getByRole('button',{name:'Start test',exact:true}).click();
        await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
        if (await page.getByRole('button',{name:'Finish test',exact:true}).count()) { await page.getByRole('button',{name:'Finish test',exact:true}).click(); await page.waitForFunction(()=>window.store.getState().onboardingTestPassed); }
        await page.waitForFunction(()=>window.store.getState().status==='idle');
        assert.equal(await page.evaluate(()=>window.config.onboardingCompleted),false,problem+' must block completion');
        // The words step comes first; the last screen checks desktop setup before Done.
        await page.getByText('Your voice test worked. Desktop setup needs one more step.',{exact:true}).waitFor();
        await page.getByRole('button',{name:'Continue',exact:true}).click();
        await page.getByRole('button',{name:'Skip for now',exact:true}).click();
        await page.getByRole('button',{name:'Check desktop setup',exact:true}).waitFor();
        assert.equal(await page.getByRole('button',{name:'Done',exact:true}).count(),0);
        assert.equal(await page.getByText('VOCO stays in your tray.',{exact:true}).count(),0);
        assert.equal(await page.evaluate(()=>window.store.getState().onboardingTestPassed),true);
        if (problem === 'missing-helper') {
          await page.setViewportSize({width:760,height:560});
          await captureStyledPanel('onboarding-desktop-repair',page.getByRole('button',{name:'Check desktop setup',exact:true}),{width:760,height:560});
          await page.setViewportSize({width:1100,height:800});
        }
        await noOutput();
        if (problem === 'missing-helper') {
          // The sound server stops answering while setup is hidden, and answers again once the person asks from the
          // microphone's own step. The passed test then stands, and the last screen takes the step's place: with
          // desktop setup still to do, it is the only screen with a way on.
          await page.evaluate(()=>window.store.getState().setSurface('hidden'));
          await page.locator('.voco-setup').waitFor({state:'detached'});
          await page.evaluate(()=>{window.catalogError='The sound server did not answer.';navigator.mediaDevices.dispatchEvent(new Event('devicechange'));});
          await page.waitForFunction(()=>window.store.getState().nativeCaptureSource===null);
          await page.evaluate(()=>window.store.getState().setSurface('onboarding'));
          await page.getByRole('button',{name:'Retry microphone setup',exact:true}).waitFor();
          await page.getByRole('button',{name:'Change microphone',exact:true}).click();
          await page.locator('.voco-setup').getByRole('alert').waitFor();
          await page.evaluate(()=>{window.catalogError=null;});
          await page.getByRole('button',{name:'Refresh devices',exact:true}).click();
          await page.locator('.voco-setup__microphone').getByRole('alert').waitFor({state:'detached'});
          assert.equal(await page.evaluate(()=>window.store.getState().onboardingTestPassed),true);
          await page.getByRole('button',{name:'Check desktop setup',exact:true}).waitFor({timeout:3000})
            .catch(async()=>assert.fail('Setup stayed in the microphone step, with only '+(await page.locator('.voco-setup button').allInnerTexts()).join(', ')));
          results.push({case:'a-microphone-list-that-answers-again-leads-back-to-the-last-screen',passed:true});
        }
        // Repaired and pressed in one step: VOCO also looks by itself, which makes this
        // button Done, and a press that came after that finished setup.
        await page.waitForFunction(()=>{
          const check=[...document.querySelectorAll('button:enabled')].find(button=>button.textContent==='Check desktop setup');
          if(!check)return false;
          window.setupRepaired=true;check.click();
          return true;
        });
        await page.getByRole('button',{name:'Done',exact:true}).click();
        await assertOnboardingHidden();
        await noOutput();
        results.push({case:'onboarding-blocks-'+problem+'-and-finishes-after-repair-without-external-cursor',passed:true});
      }
      // On X11 another program can hold the shortcut: the last screen says so, and says to press it once it is free.
      await loadTest();
      await page.evaluate(()=>{
        window.shortcutHeld=true;const previous=window.nativeCall;
        window.nativeCall=async(name,args)=>{
          const value=await previous(name,args);
          return name!=='getRuntimeDiagnostics'?value:{...value,sessionType:'x11-or-other',shortcut:{hotkey:window.config.hotkey,
            ...(window.shortcutHeld?{route:null,state:'unavailable'}:{route:'global-shortcut',state:'available'}),detail:'Fixture shortcut.',byHand:null,trayStart:true}};
        };
      });
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.getByRole('button',{name:'Continue',exact:true}).click();
      await page.getByRole('button',{name:'Skip for now',exact:true}).click();
      const handoff=page.locator('.voco-setup__handoff');
      await handoff.getByText('so it does nothing in VOCO now. Choose Done, then open VOCO again and choose another shortcut in Settings, under Shortcut.').waitFor({timeout:5000});
      assert.doesNotMatch(await handoff.innerText(),/text and press/);
      await page.setViewportSize({width:760,height:560});
      await captureStyledPanel('onboarding-shortcut-held',page.getByRole('button',{name:'Done',exact:true}),{width:760,height:560});
      await page.setViewportSize({width:1100,height:800});
      await page.evaluate(()=>{window.shortcutHeld=false;});
      await handoff.getByText('Choose Done, click where you want the text and press').waitFor({timeout:5000});
      await page.getByRole('button',{name:'Done',exact:true}).click();
      await assertOnboardingHidden();
      results.push({case:'onboarding-names-a-shortcut-something-else-holds',passed:true});
      await loadTest();
      await page.getByRole('button',{name:'Change microphone',exact:true}).click();
      await page.setViewportSize({width:760,height:560});
      await captureStyledPanel('onboarding-inline-microphone',page.getByRole('button',{name:'Back to test',exact:true}),{width:760,height:560});
      await page.setViewportSize({width:1100,height:800});
      await page.evaluate(()=>window.selectError='Source selection is stale');
      await chooseNative('token-1');
      await page.getByText(plainWords.listChanged,{exact:true}).waitFor();
      assert.equal(await page.getByRole('button',{name:'Back to test',exact:true}).count(),1);
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false);
      await page.evaluate(()=>window.selectError=null);
      await chooseNative('token-1');
      await page.waitForFunction(()=>window.store.getState().nativeCaptureSource?.selectionToken==='token-1');
      await page.getByRole('button',{name:'Start test',exact:true}).waitFor();
      assert.equal(await page.getByRole('button',{name:'Back to test',exact:true}).count(),0);
      assert.equal(await page.getByRole('button',{name:'Start test',exact:true}).evaluate(el=>el===document.activeElement),true);
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.nativeCommands.filter(c=>c.name==='native_capture_select_source').length),2);
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.waitForFunction(()=>window.store.getState().onboardingTestPassed);
      await noOutput();
      results.push({case:'change-microphone-return-to-setup-preserves-explicit-selection',passed:true});
      await loadTest();
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false);
      assert.equal(await page.getByRole('button',{name:/^(Continue|Done)$/}).count(),0);
      assert.equal(await page.getByRole('button',{name:'Test speaker',exact:true}).count(),0);
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false);
      await page.evaluate(()=>{window.source={...window.source,selectionToken:'previous-device'};window.store.getState().setNativeCaptureSource(window.source,true);});
      await captureStyledPanel('onboarding-idle',page.getByRole('button',{name:'Start test',exact:true}),{width:1100,height:800});
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.config.onboardingCompleted),false);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'onboarding');
      assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSource.selectionToken),'previous-device');
      assert.ok(Number(await page.getByRole('meter',{name:'Microphone signal'}).getAttribute('aria-valuenow'))>0);
      await noOutput();
      await captureStyledPanel('onboarding-listening',page.getByRole('button',{name:'Finish test',exact:true}),{width:1100,height:800});
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.waitForFunction(()=>window.store.getState().onboardingTestPassed);
      assert.equal(await page.getByRole('region',{name:'Test transcript'}).innerText(),'This is my voice test.');
      assert.equal(await page.evaluate(()=>window.stopped&&window.ack===4),true);
      assert.equal(await page.evaluate(()=>window.config.onboardingCompleted),false);
      await noOutput();
      await captureStyledPanel('onboarding-complete-test',page.getByRole('button',{name:'Continue',exact:true}),{width:1100,height:800});
      await page.setViewportSize({width:760,height:560});
      await captureStyledPanel('onboarding-minimum-window',page.getByRole('button',{name:'Continue',exact:true}),{width:760,height:560});
      if (await page.getByRole('button',{name:'Finish test',exact:true}).count()) { await page.getByRole('button',{name:'Finish test',exact:true}).click(); await page.waitForFunction(()=>window.store.getState().onboardingTestPassed); }
        await finishSetup();
      await assertOnboardingHidden();
      results.push({case:'default-microphone-live-meter-transcript-stop-finish-no-external-output',passed:true});
      await page.evaluate(()=>{window.activationPending=true;window.listeners['voco:activate']({payload:null});});
      await page.waitForFunction(()=>window.store.getState().surface==='popover');
      await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===false,null,{timeout:5000});
      // Rust presents the window, with the X server's time on X11 (window_focus.rs); never the window's own setFocus.
      await page.waitForFunction(()=>window.calls.some(c=>c[0]==='presentWindow'),null,{timeout:5000});
      assert.ok(!(await page.evaluate(()=>window.calls.some(c=>c[0]==='window:setFocus'))),'Only Rust asks for the keyboard');
      // Rust keeps the window at the size it is asked for (window_size.rs), asked before the resize: on X11 a
      // resize alone can be lost to the move that follows it. The popover keeps its size while it shows, setup
      // and Settings while the resize settles, and each is placed from the size asked for, never by center().
      const sizing=await page.evaluate(()=>window.calls.filter(c=>['fixWindowSize','window:setSize','window:setPosition','window:center'].includes(c[0])));
      assert.deepEqual(sizing.slice(-3),[['fixWindowSize',420,380,'while-shown'],['window:setSize'],['window:setPosition']],'The popover fixes its size before it resizes the window');
      const [[setupCall,setupWidth,setupHeight,setupHold],...setupRest]=sizing;
      assert.deepEqual([setupCall,setupHold,...setupRest.slice(0,2)],['fixWindowSize','while-settling',['window:setSize'],['window:setPosition']],'Setup holds its size while the resize settles, before it resizes the window');
      assert.ok(setupWidth>=760&&setupWidth<=1040&&setupHeight>=560&&setupHeight<=760,`Setup asks for a size between its minimum and its own: ${setupWidth} x ${setupHeight}`);
      assert.ok(!sizing.some(c=>c[0]==='window:center'),'No window is placed from the size it still has');
      // Made resizable, the popover's window first grows to Settings' minimum on X11. That size is VOCO's doing:
      // remembered as the person's choice, it was the size of every later Settings window of that run.
      const settingsSize=async()=>{
        const before=await page.evaluate(()=>window.calls.length);
        await page.evaluate(()=>window.store.getState().setSurface('settings'));
        await page.waitForFunction(before=>window.calls.slice(before).some(c=>c[0]==='window:setPosition'),before,{timeout:5000});
        return page.evaluate(before=>window.calls.slice(before).find(c=>c[0]==='fixWindowSize'),before);
      };
      await page.evaluate(()=>{window.monitor={scaleFactor:1,position:{x:0,y:0},size:{width:1920,height:1080},workArea:{position:{x:0,y:32},size:{width:1920,height:1048}}};});
      const firstSettings=await settingsSize();
      assert.deepEqual(firstSettings,['fixWindowSize',1040,760,'while-settling'],'Settings asks for its own size where the work area has room for it');
      await page.waitForFunction(()=>window.resizeListeners?.size>0,null,{timeout:5000});
      await page.evaluate(()=>window.resizeListeners.forEach(listener=>listener({payload:{toLogical:()=>({width:760,height:560})}})));
      await page.waitForTimeout(100);
      await page.evaluate(()=>{window.store.getState().setSurface('hidden');});
      await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===true,null,{timeout:5000});
      assert.deepEqual(await settingsSize(),firstSettings,'A size the window passed through while its resize settled became the size of the next Settings window');
      // Past the settling, a resize is the person's, and the next Settings window has it.
      await page.waitForTimeout(1100);
      await page.evaluate(()=>window.resizeListeners.forEach(listener=>listener({payload:{toLogical:()=>({width:800,height:600})}})));
      await page.waitForTimeout(100);
      await page.evaluate(()=>{window.store.getState().setSurface('hidden');});
      await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===true,null,{timeout:5000});
      assert.deepEqual(await settingsSize(),['fixWindowSize',800,600,'while-settling'],'Settings forgot the size the person gave it');
      // A 1080p laptop at 200 % leaves 513 logical pixels under Xfce's panel. Settings kept its usual minimum
      // of 560 there, and its lower edge lay below the screen.
      await page.evaluate(()=>{window.store.getState().setSurface('hidden');});
      await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===true,null,{timeout:5000});
      await page.evaluate(()=>{window.monitor={scaleFactor:2,position:{x:0,y:0},size:{width:1920,height:1080},workArea:{position:{x:0,y:54},size:{width:1920,height:1026}}};});
      assert.deepEqual(await settingsSize(),['fixWindowSize',1600,1026,'while-settling'],'Settings is taller than the screen');
      const smallest=await page.evaluate(()=>window.smallestSize);
      assert.ok(smallest.width===760&&smallest.height<=513,`Settings can't shrink to the screen: ${JSON.stringify(smallest)}`);
      // The size the person gives it there is under the usual minimum, and was forgotten for that.
      await page.waitForTimeout(1100);
      await page.evaluate(()=>window.resizeListeners.forEach(listener=>listener({payload:{toLogical:()=>({width:900,height:480})}})));
      await page.waitForTimeout(100);
      await page.evaluate(()=>{window.store.getState().setSurface('hidden');});
      await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===true,null,{timeout:5000});
      assert.deepEqual(await settingsSize(),['fixWindowSize',1800,960,'while-settling'],'Settings forgot the size the person gave it on a small screen');
      // Hidden on Wayland, the window keeps the scale of the monitor it was last on, while GTK names the
      // monitor at the layout's origin. Where the two scales differ, a size in that monitor's device pixels
      // gave a popover and Settings half or twice their size. Here Settings has its usual minimum again.
      for (const [monitorScale,windowScale] of [[1,2],[2,1]]) for (const [surface,width,height] of [['popover',420,380],['settings',900,560]]) {
        await page.evaluate(()=>window.store.getState().setSurface('hidden'));
        await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===true,null,{timeout:5000});
        await page.evaluate(([scaleFactor,windowScale,surface])=>{
          window.monitor={scaleFactor,position:{x:0,y:0},size:{width:1920*scaleFactor,height:1080*scaleFactor},workArea:{position:{x:0,y:0},size:{width:1920*scaleFactor,height:1080*scaleFactor}}};
          window.windowScale=windowScale;window.windowSize=null;
          window.store.getState().setSurface(surface);
        },[monitorScale,windowScale,surface]);
        await page.waitForFunction(()=>window.windowSize,null,{timeout:5000});
        assert.deepEqual(await page.evaluate(()=>window.windowSize),{width,height},`The ${surface} opens at its own size at scale ${windowScale} beside a monitor at scale ${monitorScale}`);
      }
      results.push({case:'windows-keep-their-size-between-monitors-of-different-scales',passed:true});
      await page.evaluate(()=>{window.windowScale=undefined;});
      await page.evaluate(()=>{window.monitor=undefined;window.activationPending=true;window.store.getState().setSurface('hidden');window.listeners['voco:activate']({payload:null});});
      await page.waitForFunction(()=>window.store.getState().surface==='popover');
      await page.getByText('Ready',{exact:true}).waitFor();
      await captureStyledPanel('launcher-requested-ready-panel',page.getByRole('button',{name:'Hide to tray',exact:true}),{width:760,height:560});
      for (const busy of ['starting','recording','processing']) {
        await page.evaluate(busy=>{window.store.getState().setSurface('hidden');window.store.getState().setStatus(busy);window.activationPending=true;window.listeners['voco:activate']({payload:null});},busy);
        await page.waitForFunction(()=>window.activationPending===false);
        assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden');
      }
      await page.evaluate(()=>window.store.getState().setStatus('idle'));
      // Start shows "starting" only after its paste check; the launcher must not open over it before then.
      const pasteChecks = await page.evaluate(()=>window.calls.filter(c=>c[0]==='getDesktopPasteStatus').length);
      await page.evaluate(()=>{window.holdPasteStatus=new Promise(resolve=>{window.releasePasteStatus=resolve;});window.store.getState().setSurface('hidden');window.listeners['voco:toggle-dictation']({payload:null});});
      await page.waitForFunction(count=>window.calls.filter(c=>c[0]==='getDesktopPasteStatus').length>count,pasteChecks);
      assert.equal(await page.evaluate(()=>window.store.getState().status),'idle');
      await page.evaluate(()=>{window.activationPending=true;window.listeners['voco:activate']({payload:null});});
      await page.waitForFunction(()=>window.activationPending===false);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden');
      await page.evaluate(()=>{window.holdPasteStatus=null;window.releasePasteStatus();});
      await page.waitForFunction(()=>window.calls.some(c=>c[0]==='showNotification'&&c[1]==='Dictation setup incomplete'));
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden');
      results.push({case:'launcher-reopens-idle-and-preserves-capture-focus',passed:true});
      // A cold launch sends no voco:activate: only the listener's first check of the pending
      // launch can open VOCO, and without one it stays in the tray.
      for (const launch of ['pending', 'none']) {
        await page.goto(origin + '/app-microphone-check?scenario=enabled&onboarded=1&launcher=' + launch);
        await page.waitForFunction(()=>window.calls?.some(c=>c[0]==='takeLauncherActivation'));
        if (launch === 'pending') await page.waitForFunction(()=>window.store.getState().surface==='popover');
        else await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,300)));
        assert.equal(await page.evaluate(()=>window.store.getState().surface),launch === 'pending' ? 'popover' : 'hidden',launch);
        assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='traceHotkeyEvent'&&c[1]==='launcher_activation_presented')),launch === 'pending',launch);
      }
      results.push({case:'cold-launch-opens-the-popover-only-for-a-pending-launch',passed:true});
      // What no notification could say waits for the popover, the one page that says it, and it says it once.
      // One that closed before anyone could read it, as on X11 when it loses the focus as it opens, didn't.
      const late=['Dictation saved in Review. VOCO closed before your last dictation ended. Open VOCO and choose Review to copy what it heard.','Synthetic shortcut. Check it.'];
      await page.evaluate(late=>{let kept=late;window.nativeHandlers.unshownNotices=()=>kept;window.nativeHandlers.forgetUnshownNotices=([said])=>{kept=kept.filter(one=>!said.includes(one));};},late);
      const open=surface=>page.evaluate(surface=>{window.store.getState().setSurface(surface);return new Promise(resolve=>setTimeout(resolve,100));},surface);
      const notes=()=>page.locator('.voco-popover > .voco-inline-note').allTextContents();
      const forgotten=()=>page.evaluate(()=>window.calls.filter(c=>c[0]==='forgetUnshownNotices').length);
      await open('settings');await open('popover');
      assert.deepEqual(await notes(),late);
      await open('hidden');await open('popover');
      assert.deepEqual(await notes(),late,'a popover that closed at once took what it had to say with it');
      await page.waitForTimeout(5300);
      assert.equal(await forgotten(),1);
      assert.deepEqual(await notes(),late,'the open popover keeps what it says');
      await open('hidden');await open('popover');
      assert.deepEqual(await notes(),[]);
      results.push({case:'the-popover-says-once-what-no-notification-could',passed:true});
      // Under the longest notice of the last dictation, the words a crash left in Review still show without scrolling.
      await open('hidden');
      await page.setViewportSize({width:420,height:380});
      await page.evaluate(late=>{window.nativeHandlers.unshownNotices=()=>late;
        window.store.getState().setCaptureNotice("Dictation stopped. VOCO listens for at most 10 minutes at a time. Start again to carry on. Dictation copied to clipboard. No app has taken your last words yet. If the app is busy, wait: they appear once it responds. If they don't, or you weren't in a text field, click in one and press Shift+Insert or Ctrl+V. VOCO hasn't started the next dictation, which would replace these words: press the shortcut again once they are in the app.");},late);
      await open('popover');
      const review=await page.getByText('Dictation saved in Review.',{exact:false}).boundingBox();
      assert.ok(review.y+review.height<=380,`the notice of Review ends at ${review.y+review.height} of 380`);
      await page.screenshot({path:path.join(out,'popover-with-late-notices.png')});
      await page.evaluate(()=>window.store.getState().setCaptureNotice(null));
      results.push({case:'a-crash-notice-shows-in-full-under-the-last-dictation-s',passed:true});
      // A launcher start's popover can close as it opens (#204). The trace says when it
      // was shown and what closed it: on X11, a focus loss.
      await page.goto(origin + '/app-microphone-check?scenario=enabled&onboarded=1&launcher=pending&session=x11');
      await page.waitForFunction(()=>window.calls?.some(c=>c[0]==='traceHotkeyEvent'&&c[1]==='interactive_surface_shown'));
      const shown=await page.evaluate(()=>window.calls.find(c=>c[0]==='traceHotkeyEvent'&&c[1]==='interactive_surface_shown')[2]);
      assert.ok(Number.isInteger(shown?.durationMs)&&shown.durationMs>=0,JSON.stringify(shown));
      await page.waitForFunction(()=>window.calls.some(c=>c[0]==='getRuntimeDiagnostics'));
      // X11 can report the focus lost and gained again as the shown window settles. That closed the
      // popover about 70 ms after it opened; it now stays, however late the computer shows the window.
      const focus=(...changes)=>page.evaluate(changes=>{for(const payload of changes)window.focusListeners.forEach(listener=>listener({payload}));},changes);
      const ignored=()=>page.evaluate(()=>window.calls.filter(c=>c[0]==='traceHotkeyEvent'&&c[1]==='popover_focus_loss_ignored').length);
      await focus(true,false,true);
      await page.waitForTimeout(700);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'popover','a focus loss while the popover settles closed it');
      await focus(false,true);
      await page.waitForTimeout(300);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'popover','a focus loss taken back at once closed the popover');
      assert.equal(await ignored(),2);
      results.push({case:'an-x11-focus-loss-taken-back-at-once-closes-nothing',passed:true});
      // A loss that stays closes it, as a click elsewhere does.
      await focus(false);
      await page.waitForFunction(()=>window.store.getState().surface==='hidden');
      const surfaceTrace=await page.evaluate(()=>window.calls.filter(c=>c[0]==='traceHotkeyEvent'&&/^(popover_focus|interactive_surface)_/.test(c[1])).map(c=>c[1]));
      assert.deepEqual(surfaceTrace,['interactive_surface_shown','popover_focus_gained','popover_focus_lost','popover_focus_gained','popover_focus_loss_ignored',
        'popover_focus_lost','popover_focus_gained','popover_focus_loss_ignored','popover_focus_lost','interactive_surface_dismissed']);
      results.push({case:'an-x11-focus-loss-closes-the-popover-and-says-so',passed:true});
      // So does one right after the popover appears. No other loss follows it: missed, it left the
      // popover open on top of everything, whatever the person clicked next.
      const openAgain=async()=>{
        const before=await page.evaluate(()=>window.calls.filter(c=>c[1]==='interactive_surface_shown').length);
        await page.evaluate(()=>{window.activationPending=true;window.listeners['voco:activate']({payload:null});});
        await page.waitForFunction(before=>window.calls.filter(c=>c[1]==='interactive_surface_shown').length>before,before);
      };
      await openAgain();
      await focus(true,false);
      await page.waitForFunction(()=>window.store.getState().surface==='hidden',null,{timeout:2000});
      results.push({case:'an-x11-click-elsewhere-as-the-popover-appears-closes-it',passed:true});
      // The launcher click that asks for the popover again takes its focus first: it stays.
      await openAgain();
      await focus(true,false);
      await openAgain();
      await page.waitForTimeout(300);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'popover','a second launcher click closed the popover it asked for');
      results.push({case:'an-x11-launcher-click-that-takes-the-popover-s-focus-keeps-it',passed:true});
      // The shortcut with the popover open starts. Its grab takes the focus and, released soon, gives it
      // back just before the press arrives: the popover still shows, and isn't in the way.
      const hides=await page.evaluate(()=>window.calls.filter(c=>c[0]==='hideStatusOverlay').length);
      await focus(false,true);
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin'),null,{timeout:5000});
      assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='showNotification'&&c[1]==='VOCO hidden')),false,'a press with the popover open only hid it');
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden');
      assert.ok(await page.evaluate(()=>window.calls.filter(c=>c[0]==='hideStatusOverlay').length)>hides);
      results.push({case:'an-x11-press-with-the-popover-open-starts',passed:true});
      // The hidden window waits beyond the top left corner, so the monitor it is nearest to is the
      // one there: on X11 every window opened on that one, whichever monitor the person used.
      const openedAt=async(surface,pointer)=>{
        await page.evaluate(()=>{window.store.getState().setSurface('hidden');});
        await page.waitForFunction(()=>window.calls.findLast(c=>c[0]==='setWindowClickThrough')?.[1]===true,null,{timeout:5000});
        await page.evaluate(({surface,pointer})=>{
          const monitor=x=>({scaleFactor:1,position:{x,y:0},size:{width:1920,height:1080},workArea:{position:{x,y:0},size:{width:1920,height:1080}}});
          window.monitors=[monitor(0),monitor(1920)];window.monitor=window.monitors[0];window.pointer=pointer;window.placedAt=null;
          window.store.getState().setSurface(surface);
        },{surface,pointer});
        await page.waitForFunction(()=>window.placedAt,null,{timeout:5000});
        return page.evaluate(()=>window.placedAt.x);
      };
      for (const surface of ['popover','settings']) {
        assert.ok(await openedAt(surface,{x:2900,y:700})>=1920,`On X11 ${surface} opened on another monitor than the pointer's`);
        assert.ok(await openedAt(surface,{x:400,y:300})<1920,`On X11 ${surface} opened on another monitor than the pointer's`);
      }
      // VOCO never learns the session while it can't read its settings file.
      await page.goto(origin + '/app-microphone-check?scenario=config-error&session=x11');
      await page.getByRole('heading',{name:'VOCO settings need attention',exact:true}).waitFor();
      assert.ok(await openedAt('settings',{x:2900,y:700})>=1920,'On X11 the settings recovery opened on another monitor than the pointer\'s');
      // A Wayland session tells nobody where the pointer is: the window's own monitor stands.
      await page.goto(origin + '/app-microphone-check?scenario=enabled&onboarded=1');
      await page.waitForFunction(()=>window.calls?.some(c=>c[0]==='getRuntimeDiagnostics'));
      assert.ok(await openedAt('popover',{x:2900,y:700})<1920,'On Wayland the popover was placed by a pointer nobody knows');
      results.push({case:'an-x11-window-opens-on-the-pointer-s-monitor',passed:true});
      // On Wayland nothing takes the keyboard from the popover, so the press hides it, starts nothing and says so.
      await page.goto(origin + '/app-microphone-check?scenario=enabled&onboarded=1&launcher=pending');
      await page.waitForFunction(()=>window.store?.getState().surface==='popover'&&window.calls.some(c=>c[0]==='getRuntimeDiagnostics'));
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.calls.some(c=>c[0]==='showNotification'&&c[1]==='VOCO hidden'));
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden');
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false,'A press that found the popover open started a dictation');
      results.push({case:'a-wayland-press-with-the-popover-open-only-hides-it',passed:true});
      await page.setViewportSize({width:1100,height:800});
      await loadTest();
      await page.evaluate(()=>window.silentFixture=true);
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.waitForFunction(()=>window.ack===4);
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.waitForFunction(()=>window.store.getState().status==='idle');
      assert.equal(await page.getByRole('button',{name:/^(Continue|Done)$/}).count(),0);
      await page.getByText('No speech detected.',{exact:false}).waitFor();
      await noOutput();
      results.push({case:'silence-does-not-complete-onboarding',passed:true});
      // A stop for the lock that brings its own reason says it in setup too.
      await loadTest();
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.waitForFunction(()=>window.ack===4);
      const unseen='VOCO stopped listening because the snap can no longer see whether the screen is locked.';
      await page.evaluate(detail=>{window.calls=[];window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop',detail}});},unseen);
      await page.waitForFunction(()=>window.store.getState().status==='idle');
      assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification')),[['showNotification','Dictation stopped',unseen]]);
      results.push({case:'a-stop-for-the-lock-says-its-reason-in-setup',passed:true});
      await loadTest();
      await page.evaluate(()=>{window.silentFixture=true;window.mutedFixture=true;});
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      // The fixture's second of audio comes at once, but the clock says how long VOCO listened.
      await page.waitForFunction(()=>window.ack===5);await page.waitForTimeout(1000);
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.getByRole('alert').getByText(plainWords.silence,{exact:true}).waitFor();
      assert.equal(await page.getByRole('button',{name:/^(Continue|Done)$/}).count(),0);
      assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='showNotification')),false);
      await noOutput();
      results.push({case:'muted-microphone-is-named-in-the-voice-test',passed:true});
      await loadTest();
      await page.evaluate(()=>window.selectError='server-connect-failed');
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.getByText(plainWords.noServer,{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false);
      assert.equal(await page.getByRole('button',{name:/^(Continue|Done)$/}).count(),0);
      results.push({case:'refused-selection-does-not-record-or-complete',passed:true});
      await page.evaluate(()=>window.selectError=null);
      await page.getByRole('button',{name:'Test again',exact:true}).click();
      await page.waitForFunction(()=>window.ack===4);
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.waitForFunction(()=>window.store.getState().onboardingTestPassed);
      results.push({case:'retry-after-access-failure',passed:true});
      await loadTest();
      await page.evaluate(()=>window.recognitionError=true);
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.getByText('Finish the test, then try again.',{exact:true}).waitFor();
      assert.equal(await page.getByRole('button',{name:/^(Continue|Done)$/}).count(),0);
      assert.ok(!(await page.locator('body').innerText()).includes('[object Object]'));
      await page.getByRole('button',{name:'Finish test',exact:true}).click();
      await page.waitForFunction(()=>window.store.getState().status==='error');
      assert.equal(await page.evaluate(()=>window.config.onboardingCompleted),false);
      await page.evaluate(()=>window.recognitionError=false);
      await page.getByRole('button',{name:'Test again',exact:true}).click();
      await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
      if (await page.getByRole('button',{name:'Finish test',exact:true}).count()) { await page.getByRole('button',{name:'Finish test',exact:true}).click(); await page.waitForFunction(()=>window.store.getState().onboardingTestPassed); }
        await finishSetup();
      await assertOnboardingHidden();
      assert.equal(await page.evaluate(()=>window.stopped&&window.ack===4),true);
      await noOutput();
      results.push({case:'recognition-error-retry-flush-then-explicit-completion',passed:true});
      await loadTest();
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.waitForFunction(()=>window.ack===4);
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']?.({payload:null}));
      await page.waitForFunction(()=>window.store.getState().onboardingTestPassed);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'onboarding');
      await noOutput();
      results.push({case:'alt-d-stops-test-and-keeps-setup-open',passed:true});
      // VOCO's own recorder looks for the microphone before a dictation counts as one. A dictation from
      // setup's last screen that finds none leaves a way to Done, once the microphone is back too.
      await loadTest();
      const passVoiceTest=async()=>{
        await page.getByRole('button',{name:/^(Start test|Test again)$/}).click();
        await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
        await page.getByRole('button',{name:'Finish test',exact:true}).click();
      };
      await passVoiceTest();
      await page.getByRole('button',{name:'Continue',exact:true}).click();
      await page.getByRole('button',{name:'Skip for now',exact:true}).click();
      await page.getByRole('heading',{name:'Your voice, ready.'}).waitFor();
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.store.getState().surface==='hidden');
      await page.evaluate(()=>{
        window.catalogBefore=window.catalog;window.catalog={revision:'unplugged',sources:[],defaultSelectionToken:null};
        window.listeners['voco:toggle-dictation']({payload:null});
      });
      await page.waitForFunction(()=>window.calls.some(c=>c[0]==='showNotification'&&c[1]==='Microphone setup required'));
      await page.evaluate(()=>{window.catalog=window.catalogBefore;window.activationPending=true;window.listeners['voco:activate']({payload:null});});
      await page.getByRole('alert').filter({hasText:'No default microphone is available.'}).waitFor();
      await passVoiceTest();
      await page.getByRole('heading',{name:'Your voice, ready.'}).waitFor();
      await page.getByRole('button',{name:'Done',exact:true}).click();
      await assertOnboardingHidden();
      await noOutput();
      results.push({case:'a-dictation-that-found-no-microphone-leaves-setup-a-way-to-done',passed:true});
      // The test shows "starting" and its microphone isn't open yet. The person's
      // shortcut there finishes the test once it is; the screen lock opens none,
      // and says why only where its stop brings a reason.
      for (const [trigger, begins, detail] of [[null, 1], ['session:locked', 0], ['session:locked', 0, 'One of your desktops was locked.']]) {
        await loadTest();
        await page.evaluate(() => {
          const held=new Promise(resolve=>{window.releaseRecordingAccess=resolve;});
          window.nativeHandlers.recordingAccess=async()=>{await held;return {allowed:true};};
        });
        await page.getByRole('button',{name:'Start test',exact:true}).click();
        await page.waitForFunction(()=>window.store.getState().status==='starting');
        await page.evaluate(stop=>window.listeners['voco:toggle-dictation']({payload:stop}),trigger?{triggerId:trigger,action:'stop',detail}:null);
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        await page.evaluate(()=>window.releaseRecordingAccess());
        await page.waitForFunction(()=>window.store.getState().status==='idle');
        assert.equal(await page.evaluate(()=>window.nativeCommands.filter(c=>c.name==='native_capture_begin').length),begins,
          `A voice test stopped by ${trigger??'the shortcut'} as it starts must open the microphone ${begins} time(s)`);
        if(trigger)await page.getByText(detail??'VOCO stopped listening when the screen locked.',{exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification')),detail?[['showNotification','Dictation stopped',detail]]:[]);
        assert.equal(await page.evaluate(()=>window.store.getState().surface),'onboarding');
        await noOutput();
      }
      await page.getByRole('button',{name:'Test again',exact:true}).waitFor();
      results.push({case:'a-lock-as-the-test-starts-opens-no-microphone',passed:true});
      // The screen locks while the test's microphone is still opening. The
      // start is cancelled where it stands, as a dictation's is: the capture
      // that opens is cancelled, and nothing is recorded or recognized.
      await loadTest();
      await page.evaluate(()=>{
        const previous=window.nativeInvoke;
        window.nativeInvoke=async(name,args)=>{
          if(name==='native_capture_begin')await new Promise(resolve=>{window.openMicrophone=resolve;});
          return previous(name,args);
        };
        window.statuses=[];window.store.subscribe(state=>window.statuses.push(state.status));
      });
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.waitForFunction(()=>typeof window.openMicrophone==='function'&&window.store.getState().status==='starting');
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop'}}));
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      await page.evaluate(()=>window.openMicrophone());
      await page.waitForFunction(()=>window.store.getState().status==='idle');
      await page.waitForTimeout(300);
      assert.deepEqual(await page.evaluate(()=>window.nativeCommands.map(x=>x.name==='speech_stream'?x.args.request.op:x.name)
        .filter(step=>['native_capture_begin','native_capture_cancel','native_capture_drain','native_capture_stop','start','push','finish'].includes(step))),
        ['native_capture_begin','native_capture_cancel']);
      assert.ok(!(await page.evaluate(()=>window.statuses)).includes('recording'));
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'onboarding');
      // Setup says why and offers the test again, and the popover keeps no notice.
      await page.getByRole('button',{name:'Test again',exact:true}).waitFor();
      assert.equal(await page.locator('.voco-setup__status').innerText(),'VOCO stopped listening when the screen locked.');
      assert.equal(await page.evaluate(()=>window.store.getState().captureNotice),null);
      await noOutput();
      results.push({case:'lock-while-the-test-starts-cancels-the-start',passed:true});
      await loadTest();
      await page.evaluate(()=>window.store.getState().setSurface('hidden'));
      // Use the app's actual registered global-shortcut event.
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']?.({payload:null}));
      await page.waitForFunction(()=>window.calls.some(c=>c[0]==='showNotification'&&c[1]==='Dictation setup incomplete'&&c[2]==='Pasting on Wayland requires: wl-copy.'));
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false);
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'hidden');
      results.push({case:'missing-input-helper-notifies-without-capture-or-focus-steal',passed:true});
      await loadTest('off');
      await page.evaluate(()=>{window.config.selectedMic='previous-mic';window.store.getState().setConfig({...window.config});});
      assert.equal(await page.evaluate(()=>window.streamRequests||0),0);
      await page.getByRole('button',{name:'Start test',exact:true}).click();
      await page.waitForFunction(()=>window.captureWorklet?.port.onmessage && window.store.getState().status==='recording');
      await page.evaluate(()=>window.captureWorklet.port.onmessage({data:{type:'samples',data:Float32Array.from({length:16000},(_,i)=>Math.sin(i/20)*.2)}}));
      await page.getByRole('region',{name:'Test transcript'}).getByText('This is my voice test',{exact:true}).waitFor();
      assert.ok(Number(await page.getByRole('meter',{name:'Microphone signal'}).getAttribute('aria-valuenow'))>0);
      if (await page.getByRole('button',{name:'Finish test',exact:true}).count()) { await page.getByRole('button',{name:'Finish test',exact:true}).click(); await page.waitForFunction(()=>window.store.getState().onboardingTestPassed); }
        await finishSetup();
      await assertOnboardingHidden();
      assert.equal(await page.evaluate(()=>window.nativeCommands.some(c=>c.name==='native_capture_begin')),false);
      // A stream that has only just opened is stopped when it is old enough (audioInput.ts).
      await page.waitForFunction(()=>window.tracks.every(t=>t.readyState==='ended'),null,{timeout:2000});
      await noOutput();
      assert.equal(await page.evaluate(()=>window.config.selectedMic),'previous-mic');
      assert.equal(await page.evaluate(()=>window.store.getState().selectedDeviceId),'previous-mic');
      results.push({case:'webkit-onboarding-capture-live-text-flush-and-finish',passed:true});
      assert.deepEqual(errors,[]);assert.deepEqual(consoleWarnings,[]);
      await save('RESULTS.json',{passed:true,results,errors,consoleWarnings,mockedCapture:true,mockedRecognition:true,physicalMicrophone:false});
    } else {
    const expected=['default-off-webkit','pending-no-fallback','capability-error-no-fallback','retry-setup-native-no-capture','native-setup-no-webkit','explicit-source-required','selection-is-session-consent','selection-no-capture','selection-failure-clears-grant','default-resolves-explicit-token','refresh-no-capture','lost-default-asks-for-no-choice','catalog-change-invalidates-grant','catalog-failure-no-fallback'];
    const record=(name)=>results.push({case:name,passed:true});
    const state=()=>page.evaluate(()=>({mode:window.store.getState().captureBackendMode,ready:window.store.getState().microphoneReady,source:window.store.getState().nativeCaptureSource,streams:window.streamRequests||0,enums:window.enumCount||0,commands:window.nativeCommands}));
    const noCapture=async()=>{const s=await state();assert.equal(s.streams,0);assert.equal(s.enums,0);assert.equal(s.commands.filter(x=>/native_capture_(begin|drain|stop|cancel)$/.test(x.name)).length,0);};
    // Each transcription opens with one speech_stream start request.
    const streamStarts=()=>page.evaluate(()=>window.nativeCommands.filter(x=>x.name==='speech_stream'&&x.args.request.op==='start').length);
    const load=async(scenario)=>{
      await page.goto(origin+'/app-microphone-check?scenario='+scenario);
      await page.waitForFunction(()=>window.store && window.nativeCommands.some(x=>x.name==='native_capture_capabilities'));
      await page.evaluate(()=>window.store.getState().setSurface('settings'));
      await page.getByRole('button',{name:'Settings',exact:true}).click();
    };
    await load('off');await page.getByRole('combobox', { name: /Input device/ }).waitFor();
    await page.waitForFunction(()=>window.store.getState().captureBackendMode==='webkit');assert.ok((await state()).enums>0);record(expected[0]);
    await load('pending');await page.getByRole('button',{name:'Retry capture setup'}).waitFor();await noCapture();assert.equal((await state()).mode,'pending');record(expected[1]);
    await load('error');await page.getByText(plainWords.failed,{exact:true}).waitFor();await noCapture();assert.equal((await state()).mode,'pending');record(expected[2]);
    await page.evaluate(()=>window.captureScenario='enabled');await page.getByRole('button',{name:'Retry capture setup'}).click();
    await page.getByRole('combobox', { name: 'Microphone', exact: true }).waitFor();await noCapture();assert.equal((await state()).mode,'native');record(expected[3]);
    await load('enabled');const select=page.getByRole('combobox', { name: 'Microphone', exact: true });await select.waitFor();await page.evaluate(()=>navigator.mediaDevices.dispatchEvent(new Event('devicechange')));await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));await noCapture();assert.equal(await page.getByRole('button',{name:'Retry microphone access',exact:true}).count(),0);record(expected[4]);
    assert.equal(await page.getByRole('checkbox').count(),0);assert.equal(await page.getByRole('button',{name:'Use this microphone',exact:true}).count(),0);assert.equal((await state()).source,null);record(expected[5]);
    await chooseNative('token-1');await page.waitForFunction(()=>window.store.getState().nativeCaptureSource?.selectionToken==='token-1');await noCapture();record(expected[6]);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));await noCapture();
    assert.deepEqual((await state()).commands.filter(x=>x.name==='native_capture_select_source').at(-1).args,{selectionToken:'token-1',acknowledged:true,chosen:true});assert.equal((await state()).ready,true);record(expected[7]);
    await noCapture();
    await page.evaluate(()=>window.selectError='Source selection is stale');await chooseNative('token-1');await page.getByText(plainWords.listChanged,{exact:true}).waitFor();assert.equal((await state()).source,null);await noCapture();assert.equal((await state()).ready,false);record(expected[8]);
    await page.evaluate(()=>window.selectError=null);await chooseNative('system-default');await page.waitForFunction(()=>window.store.getState().nativeCaptureSource?.selectionToken==='token-1');await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));assert.equal((await state()).commands.filter(x=>x.name==='native_capture_select_source').at(-1).args.selectionToken,'token-1');assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceChosen),false);await noCapture();record(expected[9]);
    // A microphone or the default that was chosen, not the choice that failed, settles what the popover would say of a lost one.
    assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='forgetUnshownNotices').map(c=>c[1][0].split('.')[0])),['Microphone changed','Microphone changed']);
    await page.getByRole('button',{name:'Refresh devices'}).click();await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>=2);await noCapture();record(expected[10]);
    // The system default VOCO held was nobody's choice: when it goes, there is nothing to choose again, and the next start takes the default as it is then.
    await page.evaluate(()=>{window.catalogBefore=window.catalog;window.catalog={revision:'r2',sources:[],defaultSelectionToken:null};});await page.getByRole('button',{name:'Refresh devices'}).click();await page.waitForFunction(()=>window.store.getState().nativeCaptureSource===null);assert.equal(await page.getByText('The microphone list changed. Choose a microphone again.',{exact:true}).count(),0);assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceLost),false);await noCapture();record(expected[11]);
    await page.evaluate(()=>window.catalog=window.catalogBefore);await page.getByRole('button',{name:'Refresh devices'}).click();await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>=4);await chooseNative('token-1');await page.waitForFunction(()=>window.store.getState().nativeCaptureSourceChosen===true);
    await page.evaluate(()=>window.catalog={revision:'r3',sources:[],defaultSelectionToken:null});await page.getByRole('button',{name:'Refresh devices'}).click();await page.waitForFunction(()=>window.store.getState().nativeCaptureSource===null);await page.getByText('The microphone list changed. Choose a microphone again.',{exact:true}).waitFor();await noCapture();assert.equal((await state()).ready,false);record(expected[12]);
    await page.evaluate(()=>window.catalogError='Existing per-user Pulse socket unavailable');await page.getByRole('button',{name:'Refresh devices'}).click();await page.getByText(plainWords.noPipeWire,{exact:true}).waitFor();assert.equal((await state()).mode,'native');await noCapture();record(expected[13]);
    // A chosen microphone dropped because the list couldn't be read is a lost choice too, so the next start says that it took another.
    await page.evaluate(()=>{window.catalogError=null;window.catalog=window.catalogBefore;});await page.getByRole('button',{name:'Refresh devices'}).click();await chooseNative('token-1');await page.waitForFunction(()=>window.store.getState().nativeCaptureSourceChosen===true);
    await page.evaluate(()=>window.catalogError='Existing per-user Pulse socket unavailable');await page.getByRole('button',{name:'Refresh devices'}).click();await page.waitForFunction(()=>window.store.getState().nativeCaptureSource===null);
    assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceLost),true);await noCapture();expected.push('chosen-microphone-dropped-with-an-unreadable-list-is-a-lost-choice');record(expected.at(-1));
    // Listening for devices starts WebKitGTK's own monitor of them, which blocks the page while a sound server doesn't answer: never before that server's first list.
    await page.addInitScript(()=>{const add=EventTarget.prototype.addEventListener;window.deviceListeners=0;EventTarget.prototype.addEventListener=function(type,...rest){if(type==='devicechange')window.deviceListeners++;return add.call(this,type,...rest);};});
    await load('enabled&catalogError=Source enumeration unavailable');await page.getByText(plainWords.noServer,{exact:true}).waitFor();assert.equal(await page.evaluate(()=>window.deviceListeners),0);
    await page.evaluate(()=>window.catalogError=null);await page.getByRole('button',{name:'Refresh devices'}).click();await page.waitForFunction(()=>window.deviceListeners>0);
    const listed=(await state()).commands.filter(x=>x.name==='native_capture_list_sources').length;await page.evaluate(()=>navigator.mediaDevices.dispatchEvent(new Event('devicechange')));await page.waitForFunction(listed=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>listed,listed);
    await noCapture();expected.push('no-device-listener-before-the-sound-server-answers');record(expected.at(-1));
    expected.push('native-settings-without-preview');record('native-settings-without-preview');
    const originalExpected=[...expected];
    const readinessCases = [];
    for (const backend of ['native', 'webkit']) {
      for (const failure of ['setup', 'microphone']) {
        await page.goto(origin + '/app-microphone-check?scenario=' + (backend === 'native' ? 'enabled' : 'off'));
        await page.waitForFunction(mode => window.store?.getState().captureBackendMode === mode &&
          window.calls.some(call => call[0] === 'syncRuntimeStatus' && call[1].runtimeInitialized) &&
          window.listeners['voco:toggle-dictation'], backend);
        // Seed previously established readiness. The scenario under test starts
        // at the next dictation request, with every device boundary still mocked.
        await page.evaluate(({ backend, failure }) => {
          const state = window.store.getState();
          if (backend === 'native') state.setNativeCaptureSource(window.source, true);
          else state.setMicrophoneReady(true);
          state.setSurface('hidden');
          const original = window.nativeCall;
          window.nativeCall = async (name, args) => {
            if (name !== 'getDesktopPasteStatus') return original(name, args);
            window.calls.push([name, ...args]);
            return failure === 'microphone' ? { enabled: true, available: true, streamingEnabled: true, detail: 'Desktop input is ready.' } : {
              enabled: true, available: false, streamingEnabled: true, detail: 'Fixture ' + failure + ' unavailable',
            };
          };
          if (failure === 'microphone' && backend === 'webkit') window.failNextStream = true;
        }, { backend, failure });
        assert.equal(await page.evaluate(() => window.store.getState().microphoneReady), true);
        const streamsBefore = await page.evaluate(() => window.streamRequests || 0);
        await page.evaluate(() => window.listeners['voco:toggle-dictation']({ payload: null }));
        await page.waitForFunction(microphoneFailure => {
          const expected = microphoneFailure ? 'error' : 'idle';
          return window.store.getState().status === expected &&
            window.calls.filter(call => call[0] === 'syncRuntimeStatus').at(-1)?.[1].dictationStatus === expected &&
            (microphoneFailure || window.store.getState().captureNotice?.startsWith('Fixture '));
        }, failure === 'microphone');
        const proof = await page.evaluate(() => {
          const state = window.store.getState();
          return {
            ready: state.microphoneReady, selected: state.nativeCaptureSource?.selectionToken ?? null,
            error: state.error, notice: state.captureNotice,
            nativeBegins: window.nativeCommands.filter(call => call.name === 'native_capture_begin').length,
            streamRequests: window.streamRequests || 0,
            snapshot: window.calls.filter(call => call[0] === 'syncRuntimeStatus').at(-1)[1],
          };
        });
        const microphoneFailure = failure === 'microphone';
        assert.equal(proof.nativeBegins, microphoneFailure && backend === 'native' ? 1 : 0);
        assert.equal(proof.streamRequests - streamsBefore, microphoneFailure && backend === 'webkit' ? 1 : 0);
        assert.equal(proof.selected, backend === 'native' && !microphoneFailure ? 'token-1' : null);
        if (microphoneFailure) {
          assert.ok(proof.error.includes(backend === 'native' ? plainWords.disconnected : plainWords.busy));
        } else {
          assert.equal(proof.error, null);
          assert.equal(proof.notice, 'Fixture ' + failure + ' unavailable');
        }
        const name = backend + '-' + failure + '-failure-' + (microphoneFailure ? 'invalidates' : 'preserves') + '-microphone-readiness';
        expected.push(name);
        const passed = proof.ready === !microphoneFailure && proof.snapshot.microphoneReady === !microphoneFailure &&
          proof.snapshot.nativeMicrophoneReady === (backend === 'native' ? !microphoneFailure : null);
        results.push({ case: name, passed });
        readinessCases.push({ case: name, passed, ...proof });
      }
    }
    await save('microphone-readiness-cases.json', readinessCases);
    assert.ok(readinessCases.every(test => test.passed), 'Only microphone acquisition failures may invalidate microphone readiness');
    const browserReadinessCases = [];
    for (const backend of ['webkit', 'native']) {
    for (const failure of ['ownership', 'lease', 'broker', 'microphone', ...(backend === 'webkit' ? ['audio-context'] : [])]) {
      await page.goto(origin + '/app-microphone-check?scenario=' + (backend === 'native' ? 'enabled' : 'off'));
      await page.waitForFunction(backend => window.store?.getState().captureBackendMode === backend &&
        window.calls.some(call => call[0] === 'syncRuntimeStatus' && call[1].runtimeInitialized) &&
        window.listeners['voco:toggle-dictation'], backend);
      await page.evaluate(({ backend, failure }) => {
        if (backend === 'native') {
          window.store.getState().setNativeCaptureSource(window.source, true);
          window.allowBegin = failure !== 'microphone';
        } else window.store.getState().setMicrophoneReady(true);
        window.store.getState().setSurface('hidden');
        const original = window.nativeCall;
        window.nativeCall = async (name, args) => {
          if (name !== 'startBrowserField') return original(name, args);
          window.calls.push([name, ...args]);
          if (failure === 'broker') throw Error('Fixture browser connection unavailable');
          return { sessionId: failure === 'lease' ? null : 901,
            engineActive: true, focusLost: failure === 'ownership', ownershipIntact: failure !== 'ownership' };
        };
        if (failure === 'microphone' && backend === 'webkit') window.failNextStream = true;
        if (failure === 'audio-context') {
          window.contexts.forEach(context => context.close());
          window.AudioContext = class { constructor() { throw Error('Fixture capture context unavailable'); } };
        }
      }, { backend, failure });
      assert.equal(await page.evaluate(() => window.store.getState().microphoneReady), true);
      const streamsBefore = await page.evaluate(() => window.streamRequests || 0);
      await page.evaluate(() => window.listeners['voco:toggle-dictation']({
        payload: { triggerId: 'browser:readiness-fixture', action: 'start' },
      }));
      await page.waitForFunction(() => window.store.getState().status === 'error' &&
        window.calls.filter(call => call[0] === 'syncRuntimeStatus').at(-1)?.[1].dictationStatus === 'error');
      const proof = await page.evaluate(() => ({
        ready: window.store.getState().microphoneReady,
        selected: window.store.getState().nativeCaptureSource?.selectionToken ?? null,
        error: window.store.getState().error,
        streamRequests: window.streamRequests || 0,
        nativeBegins: window.nativeCommands.filter(call => call.name === 'native_capture_begin').length,
        starts: window.calls.filter(call => call[0] === 'startBrowserField'),
        cancels: window.calls.filter(call => call[0] === 'cancelBrowserField'),
        releases: window.calls.filter(call => call[0] === 'releaseBrowserRecording'),
        titles: window.calls.filter(call => call[0] === 'showNotification').map(call => call[1]),
        snapshot: window.calls.filter(call => call[0] === 'syncRuntimeStatus').at(-1)[1],
      }));
      const captureFailure = failure === 'microphone' || failure === 'audio-context';
      const expectedError = { ownership: plainWords.field, lease: plainWords.field, broker: plainWords.field, microphone: backend === 'native' ? plainWords.disconnected : plainWords.busy,
        'audio-context': 'Fixture capture context unavailable' }[failure];
      assert.equal(proof.nativeBegins, failure === 'microphone' && backend === 'native' ? 1 : 0);
      assert.equal(proof.streamRequests - streamsBefore, failure === 'microphone' && backend === 'webkit' ? 1 : 0);
      assert.equal(proof.selected, backend === 'native' && !captureFailure ? 'token-1' : null);
      assert.ok(proof.error.includes(expectedError));
      assert.deepEqual(proof.titles, [captureFailure ? 'Microphone could not start' : 'Dictation could not start']);
      assert.equal(proof.starts.length, 1);
      assert.ok(proof.starts.every(call => call[2] === 'browser:readiness-fixture'));
      assert.ok(proof.releases.some(call => call[1] === 'browser:readiness-fixture'));
      assert.deepEqual(proof.cancels, failure === 'ownership' || captureFailure ? [['cancelBrowserField', 901]] : []);
      const name = backend + '-browser-' + failure + '-failure-' + (captureFailure ? 'invalidates' : 'preserves') + '-microphone-readiness';
      expected.push(name);
      const passed = proof.ready === !captureFailure && proof.snapshot.microphoneReady === !captureFailure &&
        proof.snapshot.nativeMicrophoneReady === (backend === 'native' ? !captureFailure : null);
      results.push({ case: name, passed });
      browserReadinessCases.push({ case: name, passed, ...proof });
    }
    }
    await save('browser-microphone-readiness-cases.json', browserReadinessCases);
    assert.ok(browserReadinessCases.every(test => test.passed), 'Browser destination failures must preserve approved microphone readiness');
    const activate=async(auditEnabled=false)=>{
      await load('enabled');await chooseNative('token-1');
      await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
      await page.evaluate(enabled=>{window.auditEnabled=enabled;window.allowBegin=true;window.store.getState().setSurface('hidden');},auditEnabled);
      await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.nativeCommands.some(x=>x.name==='native_capture_drain'&&x.args.request.ackThroughSequence===4));
    };
    // A Stop that comes after Start began and before it shows "starting" is
    // never dropped. The person's own, here the tray's, is queued: the
    // recording ends as soon as it is live. The screen lock's cancels the
    // start where it stands, so no capture begins behind the lock.
    const holdStart=async()=>{
      await load('enabled');await chooseNative('token-1');
      await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
      await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
      await page.evaluate(()=>{window.allowBegin=true;window.pasteStatusAsked=false;
        const answer=window.nativeHandlers.getDesktopPasteStatus,held=new Promise(resolve=>{window.releasePasteStatus=resolve;});
        window.nativeHandlers.getDesktopPasteStatus=async()=>{window.pasteStatusAsked=true;await held;return answer();};
        window.store.getState().setSurface('hidden');window.listeners['voco:toggle-dictation']({payload:null});});
      await page.waitForFunction(()=>window.pasteStatusAsked===true);
      assert.equal(await page.evaluate(()=>window.store.getState().status),'idle');
    };
    const stopHeldStart=async(triggerId,detail)=>{
      await page.evaluate(payload=>window.listeners['voco:toggle-dictation']({payload}),{triggerId,action:'stop',detail});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').length,0);
      await page.evaluate(()=>window.releasePasteStatus());
    };
    await holdStart();
    await stopHeldStart('tray:stop');
    await page.waitForFunction(()=>window.nativeCommands.some(x=>x.name==='native_capture_stop'));
    // Stopped at once, before any audio went to recognition: the fixture's
    // capture also ends by itself, much later.
    assert.deepEqual(await page.evaluate(()=>{
      const steps=window.nativeCommands.map(x=>x.name==='speech_stream'?x.args.request.op:x.name);
      return steps.slice(steps.indexOf('native_capture_begin'),steps.indexOf('native_capture_stop')).filter(step=>step==='push');
    }),[]);
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    expected.push('stop-before-starting-is-shown-is-queued');record(expected.at(-1));
    // Each press of the shortcut counts while the start is in flight: a second
    // takes it back and a third asks for it again. The tray's Stop, however
    // often, stays a Stop.
    const pressHeldStart=async(...triggers)=>{
      await holdStart();
      for (const payload of triggers) await page.evaluate(payload=>window.listeners['voco:toggle-dictation']({payload}),payload);
      await page.evaluate(()=>window.releasePasteStatus());
      await page.waitForFunction(()=>window.nativeCommands.some(x=>x.name==='native_capture_begin'));await page.waitForTimeout(300);
      return page.evaluate(()=>window.store.getState().status);
    };
    const trayStop={triggerId:'tray:stop',action:'stop'};
    assert.equal(await pressHeldStart(null),'idle');
    assert.equal(await pressHeldStart(null,null),'recording');
    assert.equal(await pressHeldStart(trayStop,trayStop),'idle');
    // With no microphone chosen, VOCO first asks for the system default.
    for (const [presses,begins] of [[2,0],[3,1]]) {
      await load('enabled');await page.getByRole('combobox',{name:'Microphone',exact:true}).waitFor();
      await page.evaluate(()=>{window.allowBegin=true;window.store.getState().setSurface('hidden');
        window.holdCatalog=new Promise(resolve=>{window.releaseCatalog=resolve;});});
      await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
      for (let press=0;press<presses;press+=1) await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.evaluate(()=>window.releaseCatalog());await page.waitForTimeout(800);
      assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').length,begins,`${presses} presses`);
      assert.equal(await page.evaluate(()=>window.store.getState().status),begins?'recording':'idle',`${presses} presses`);
    }
    expected.push('each-press-counts-while-a-start-is-in-flight');record(expected.at(-1));
    await holdStart();
    await stopHeldStart('session:locked');
    await page.waitForFunction(()=>window.store.getState().captureNotice==='VOCO stopped listening when the screen locked.');
    // Longer than a start takes to reach its capture: none ever begins, no
    // typing session opens and nothing goes to recognition.
    await page.waitForTimeout(500);
    assert.deepEqual(await page.evaluate(()=>window.nativeCommands.map(x=>x.name==='speech_stream'?x.args.request.op:x.name)
      .filter(step=>['native_capture_begin','start','push'].includes(step))),[]);
    assert.equal(await page.evaluate(()=>window.calls.filter(c=>c[0]==='beginDesktopTyping').length),0);
    assert.ok(await page.evaluate(()=>window.calls.some(c=>c[0]==='showNotification'&&c[1]==='Dictation stopped'&&c[2]==='VOCO stopped listening when the screen locked.')));
    assert.equal(await page.evaluate(()=>window.store.getState().status),'idle');
    expected.push('lock-before-starting-is-shown-cancels-the-start');record(expected.at(-1));
    // Another desktop's lock can stop it too, and then its own words are shown.
    await holdStart();
    await stopHeldStart('session:locked','One of your desktops was locked.');
    await page.waitForFunction(()=>window.store.getState().captureNotice==='One of your desktops was locked.');
    await page.waitForFunction(()=>window.calls.some(c=>c[0]==='showNotification'));
    assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification')),[['showNotification','Dictation stopped','One of your desktops was locked.']]);
    expected.push('a-lock-that-gives-its-own-reason-is-shown-with-it');record(expected.at(-1));
    // Without a notification service the popover says why the dictation stopped.
    await activate();
    await page.evaluate(()=>{window.nativeHandlers.showNotification=()=>{throw 'desktop_notification_request_failed';};
      window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop'}});});
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    await page.waitForFunction(()=>window.store.getState().captureNotice==='Dictation stopped. VOCO stopped listening when the screen locked.');
    expected.push('lock-without-notifications-is-said-in-the-popover');record(expected.at(-1));
    // It stays there when that Stop then fails.
    await activate();
    await page.evaluate(()=>{window.nativeHandlers.showNotification=()=>{throw 'desktop_notification_request_failed';};window.transcriptionError=true;
      window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop'}});});
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    assert.deepEqual(await page.evaluate(()=>[window.store.getState().captureNotice,window.store.getState().error]),
      ['Dictation stopped. VOCO stopped listening when the screen locked.','Speech engine unavailable for this test.']);
    expected.push('lock-without-notifications-outlasts-a-failed-stop');record(expected.at(-1));
    await activate();
    const panelSession = await page.evaluate(()=>window.captureIdentity.sessionId);
    for (const stopSession of [`2:${panelSession}`, `1:${panelSession+1}`, '', 'malformed']) {
      await page.evaluate(stopSession=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'tray:stop',action:'stop',stopSession}}),stopSession);
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal(await page.evaluate(()=>window.store.getState().status),'recording');
      assert.equal((await state()).commands.filter(x=>x.name==='native_capture_stop').length,0);
    }
    const panelConfig = await page.evaluate(()=>window.store.getState().config);
    await page.evaluate(()=>window.store.setState({config:null}));
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    await page.evaluate(stopSession=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'tray:stop',action:'stop',stopSession}}),`1:${panelSession}`);
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    await page.evaluate(config=>window.store.getState().setConfig(config),panelConfig);
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_stop').length,1);
    assert.equal(await page.evaluate(()=>window.store.getState().transcript),'');
    await page.evaluate(()=>window.store.getState().setSurface('hidden'));
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='recording');
    await page.evaluate(stopSession=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'tray:stop',action:'stop',stopSession}}),`1:${panelSession}`);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await page.evaluate(()=>window.store.getState().status),'recording');
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_stop').length,1);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'tray:stop',action:'stop',stopSession:`1:${window.captureIdentity.sessionId}`}}));
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    expected.push('panel-stop-validates-renderer-and-capture-through-event-delivery');record(expected.at(-1));
    await activate();assert.equal((await state()).streams,0);assert.equal((await state()).enums,0);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='idle'||window.store.getState().recovery);
    assert.ok((await state()).commands.some(x=>x.name==='native_capture_stop'));assert.ok((await state()).commands.some(x=>x.name==='native_capture_drain'&&x.args.request.ackThroughSequence===4));
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().transcript==='');
    assert.equal(await page.evaluate(()=>window.auditUploads.length),0);
    expected.push('native-start-stop-ack-completion');record(expected.at(-1));
    // A press while the last words are still being recognized or typed asks for
    // the next dictation, which starts once they are out. Another press takes it
    // back, the screen lock drops it, and it is refused when VOCO has to say that
    // the words didn't all arrive.
    const press=()=>page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    const begins=async()=>(await state()).commands.filter(x=>x.name==='native_capture_begin').length;
    const stopSlowly=async()=>{
      await activate();
      await page.evaluate(()=>{window.holdFinish=new Promise(resolve=>{window.releaseFinish=resolve;});});
      await press();
      await page.waitForFunction(()=>window.nativeCommands.some(x=>x.name==='speech_stream'&&x.args.request.op==='finish'));
      assert.equal(await page.evaluate(()=>window.store.getState().status),'processing');
    };
    const releaseFinish=()=>page.evaluate(()=>{window.holdFinish=null;window.releaseFinish();});
    await stopSlowly();
    const stoppedSession=await page.evaluate(()=>window.captureIdentity.sessionId);
    await press();
    assert.equal(await page.evaluate(()=>window.store.getState().status),'processing');assert.equal(await begins(),1);
    await releaseFinish();
    await page.waitForFunction(()=>window.store.getState().status==='recording');
    assert.equal(await begins(),2);assert.ok(await page.evaluate(()=>window.captureIdentity.sessionId)>stoppedSession);
    // Rust hears that the first dictation ended before the next one opens its
    // typing session: told so afterwards, it would close that session.
    assert.deepEqual(await page.evaluate(()=>window.calls.flatMap(call=>call[0]==='pasteDesktopText'?[call[1]]
      :call[0]==='syncRuntimeStatus'?[call[1].dictationStatus]:call[0]==='beginDesktopTyping'?[call[0]]:[])
      .filter((step,index,steps)=>step!==steps[index-1]).slice(-6)),['processing','Fixture transcript','idle','beginDesktopTyping','starting','recording']);
    await press();await page.waitForFunction(()=>window.store.getState().status==='idle');
    assert.equal(await page.evaluate(()=>window.calls.filter(call=>call[0]==='pasteDesktopText').length),2);
    expected.push('press-while-a-stop-finishes-starts-the-next-dictation');record(expected.at(-1));
    for (const change of ['another-press','screen-lock']) {
      await stopSlowly();await press();
      if (change==='another-press') await press();
      else await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop'}}));
      await releaseFinish();
      await page.waitForFunction(()=>window.store.getState().status==='idle');await page.waitForTimeout(300);
      assert.equal(await begins(),1);assert.equal(await page.evaluate(()=>window.store.getState().status),'idle');
      expected.push(change+'-drops-the-start-that-waits-for-a-stop');record(expected.at(-1));
    }
    const later="VOCO hasn't started the next dictation: press the shortcut again when you're ready.";
    for (const [end,title,body] of [
      ['words-left-on-the-clipboard','Dictation copied to clipboard',"Some words may already be in the app, so check it first. Then press Shift+Insert or Ctrl+V to paste the rest. VOCO hasn't started the next dictation, which would replace these words: paste them, then press the shortcut again."],
      ['words-kept-in-review','Dictation saved in Review',"VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it. "+later],
      ['an-interruption','Dictation interrupted','Nothing was typed. Speech engine unavailable for this test. '+later],
    ]) {
      await stopSlowly();
      await page.evaluate(end=>{
        if(end==='an-interruption'){window.transcriptionError=true;return;}
        window.nativeHandlers.pasteDesktopText=()=>{throw {outcome:'uncertain',message:'Fixture paste failed',clipboardChanged:true};};
        window.failClipboard=end==='words-kept-in-review';
      },end);
      await press();await releaseFinish();
      await page.waitForFunction(()=>window.store.getState().status==='idle');await page.waitForTimeout(300);
      assert.equal(await begins(),1,end);assert.equal(await page.evaluate(()=>window.store.getState().status),'idle',end);
      if(end==='words-left-on-the-clipboard')assert.equal(await page.evaluate(()=>window.copiedText),'Fixture transcript');
      assert.deepEqual(await page.evaluate(()=>window.calls.filter(call=>call[0]==='showNotification').map(call=>call.slice(1))),[[title,body]],end);
      expected.push(end+'-keeps-the-next-dictation-from-starting');record(expected.at(-1));
    }
    // The snap stops a dictation with no lock to blame when it can no longer
    // see one, and says that instead of that the screen locked.
    await activate();const blind='VOCO stopped listening because the snap can no longer see whether the screen is locked.';
    await page.evaluate(detail=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop',detail}}),blind);
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_stop').length,1);
    assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification')),[['showNotification','Dictation stopped',blind]]);
    expected.push('a-stop-for-the-lock-says-the-reason-it-brings');record(expected.at(-1));
    // GNOME closes the snap's typing session at the lock, before VOCO can read
    // that the screen is locked: the dictation ends at once and the lock, read
    // later, still says why. GNOME's own Stop closes it too, with no lock.
    const stopEvent=triggerId=>page.evaluate(triggerId=>window.listeners['voco:toggle-dictation']({payload:{triggerId,action:'stop'}}),triggerId);
    const stoppedNotices=()=>page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification').map(c=>c.slice(1,3)));
    await activate();await stopEvent('typing:closed');
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_stop').length,1);
    assert.deepEqual(await stoppedNotices(),[]);
    await stopEvent('session:locked');
    await page.waitForFunction(()=>window.calls.some(c=>c[0]==='showNotification'));
    // One lock is one notice, and a person's own Stop before a lock is none.
    await stopEvent('session:locked');await page.waitForTimeout(100);
    assert.deepEqual(await stoppedNotices(),[['Dictation stopped','VOCO stopped listening when the screen locked.']]);
    await activate();await stopEvent('tray:stop');
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    await stopEvent('session:locked');await page.waitForTimeout(100);
    assert.deepEqual(await stoppedNotices(),[]);
    expected.push('a-lock-read-after-gnome-closed-the-typing-session-is-named');record(expected.at(-1));
    await activate();await page.evaluate(()=>window.transcriptionError=true);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    assert.equal(await page.evaluate(()=>window.store.getState().recovery),null);
    assert.equal((await state()).streams,0);assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').length,1);
    expected.push('native-recognition-failure-clears-content-without-review');record(expected.at(-1));
    assert.equal(await page.getByRole('button',{name:'Retry transcription',exact:true}).count(),0);
    await activate();await page.evaluate(()=>window.store.getState().setSurface('settings'));
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await page.getByRole('combobox', { name: 'Microphone', exact: true }).waitFor();assert.equal(await page.getByRole('combobox', { name: 'Microphone', exact: true }).isDisabled(),true);
    assert.equal(await page.getByRole('button',{name:'Refresh devices',exact:true}).isDisabled(),true);
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_select_source').length,1);
    const listsBefore=(await state()).commands.filter(x=>x.name==='native_capture_list_sources').length;
    await page.evaluate(()=>navigator.mediaDevices.dispatchEvent(new Event('devicechange')));await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_list_sources').length,listsBefore);assert.equal((await state()).ready,true);
    expected.push('active-capture-prevents-source-selection');record(expected.at(-1));
    await page.evaluate(()=>window.store.getState().setSurface('hidden'));
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().transcript==='');
    await activate();assert.equal(await streamStarts(),1);await page.evaluate(()=>window.unhealthy=true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,100)));
    assert.equal(await streamStarts(),1,'A tail failure must not start another transcription');
    assert.equal(await page.evaluate(()=>window.calls.filter(c=>c[0]==='syncRuntimeStatus').at(-1)[1].nativeMicrophoneReady),false);
    // The recorder's own name for the failure, stream-failed, stays in the log.
    assert.equal(await page.evaluate(()=>window.store.getState().error),plainWords.disconnected);
    // What came before the failure is recognized, and only copied: the microphone also goes as the screen does.
    const lastWords=['Dictation copied to clipboard',"VOCO didn't type your last words. Press Shift+Insert or Ctrl+V to paste them."];
    assert.deepEqual(await stoppedNotices(),[lastWords,['Dictation interrupted','Some words may be missing. Check your text field before starting again. '+plainWords.disconnected]]);
    assert.equal(await page.evaluate(()=>window.copiedText),'Fixture transcript');assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='pasteDesktopText')),false);
    assert.equal((await state()).streams,0);assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').length,1);
    expected.push('microphone-that-fails-leaves-what-came-before-on-the-clipboard');record(expected.at(-1));
    // Another login or a text console in front takes the sound card as the screen locks, and VOCO hears of the two in either order: the lock is why it stopped.
    for(const first of ['microphone','lock']){
      await activate();await page.evaluate(()=>{window.holdFinish=new Promise(resolve=>{window.releaseFinish=resolve;});window.lock=()=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop',detail:null}});});
      if(first==='microphone'){await page.evaluate(()=>window.unhealthy=true);await page.waitForFunction(()=>window.store.getState().status==='processing');}
      await page.evaluate(()=>{window.lock();window.unhealthy=true;});
      // logind can report one lock twice, as it asks for it and as the screen is locked.
      await page.waitForTimeout(700);assert.equal(await page.evaluate(()=>window.store.getState().status),'processing');await page.evaluate(()=>window.lock());await releaseFinish();
      await page.waitForFunction(()=>window.store.getState().status==='idle');await page.waitForTimeout(100);
      assert.deepEqual((await stoppedNotices()).sort(),[lastWords,['Dictation stopped','VOCO stopped listening when the screen locked.']].sort(),first);
      assert.equal(await page.evaluate(()=>window.copiedText),'Fixture transcript');assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='pasteDesktopText')),false);
      assert.equal(await page.evaluate(()=>window.nativeCommands.filter(x=>x.name==='native_capture_cancel').length),1);
      expected.push('screen-lock-beside-a-microphone-that-fails-names-the-lock-'+first+'-first');record(expected.at(-1));
    }
    // A microphone list that can't be read afterwards, as while the sound server restarts, doesn't make VOCO forget that the choice was lost.
    const listReads=()=>page.evaluate(()=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length);
    const reads=await listReads();await page.evaluate(()=>{window.catalogError='Existing per-user Pulse socket unavailable';navigator.mediaDevices.dispatchEvent(new Event('devicechange'));});
    await page.waitForFunction(n=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>n,reads);await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceLost),true);await page.evaluate(()=>{window.catalogError=null;});
    expected.push('lost-choice-outlasts-an-unreadable-list');record(expected.at(-1));
    // The next start takes the system default in place of the chosen microphone, and says so, once.
    await page.evaluate(()=>{window.unhealthy=false;const other={...window.source,selectionToken:'token-default',name:'built-in',label:'Built-in',index:70,objectSerial:'70'};window.catalog={revision:'r-lost',sources:[other],defaultSelectionToken:'token-default'};window.calls.length=0;});
    const toggleAndSettle=async status=>{await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));await page.waitForFunction(status=>window.store.getState().status===status,status);};
    // Once a press is no longer the Stop of the dictation that the failure ended.
    await page.waitForTimeout(1600);
    await toggleAndSettle('recording');
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').at(-1).args.request.selectionToken,'token-default');
    const changed=()=>page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification').map(c=>c.slice(1)));
    const microphoneChanged=['Microphone changed','VOCO lost its connection to the microphone you chose and is using the system default. To go back to yours, choose it again in Settings.',true];
    assert.deepEqual(await changed(),[microphoneChanged]);
    await toggleAndSettle('idle');await toggleAndSettle('recording');assert.equal((await changed()).length,1);
    expected.push('chosen-microphone-that-failed-is-replaced-with-a-word');record(expected.at(-1));
    // Whatever listens first says it: a start cancelled while the microphone list was read, which took the default all the same, or setup's voice test.
    const loseChoice=()=>page.evaluate(()=>{const state=window.store.getState();state.setNativeCaptureSource(window.source,true);state.loseNativeCaptureSource();window.calls.length=0;});
    await toggleAndSettle('idle');await loseChoice();
    await page.evaluate(()=>{window.holdCatalog=new Promise(resolve=>{window.releaseCatalog=resolve;});window.listeners['voco:toggle-dictation']({payload:null});window.listeners['voco:toggle-dictation']({payload:null});});
    const begun=await begins();
    await page.evaluate(()=>{window.holdCatalog=null;window.releaseCatalog();});
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSource?.selectionToken==='token-default');await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,50)));
    assert.equal(await begins(),begun);assert.equal(await page.evaluate(()=>window.store.getState().status),'idle');
    assert.deepEqual(await changed(),[microphoneChanged]);
    await toggleAndSettle('recording');assert.equal((await changed()).length,1);await toggleAndSettle('idle');
    expected.push('cancelled-start-that-replaced-the-chosen-microphone-says-so');record(expected.at(-1));
    await loseChoice();await page.evaluate(()=>window.store.getState().setSurface('onboarding'));
    await page.getByRole('button',{name:'Start test',exact:true}).click();await page.waitForFunction(()=>window.store.getState().status==='recording');
    assert.deepEqual(await changed(),[microphoneChanged]);
    expected.push('voice-test-that-replaced-the-chosen-microphone-says-so');record(expected.at(-1));
    // System default picked in Settings is the person's own change.
    await load('enabled');await page.getByRole('combobox',{name:'Microphone',exact:true}).waitFor();await loseChoice();
    await chooseNative('system-default');await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
    assert.deepEqual(await changed(),[]);
    expected.push('picking-the-system-default-says-nothing');record(expected.at(-1));
    // The same failure of the system default, which nobody chose: there is nothing to choose again, so the tray keeps its Start and the next one takes the default anew.
    await load('enabled');
    await page.evaluate(()=>{window.allowBegin=true;window.store.getState().setSurface('hidden');window.listeners['voco:toggle-dictation']({payload:null});});
    await page.waitForFunction(()=>window.ack===4);await page.evaluate(()=>window.unhealthy=true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error&&
      window.calls.filter(c=>c[0]==='syncRuntimeStatus').at(-1)[1].dictationStatus==='idle');
    assert.equal((await state()).source,null);
    assert.equal(await page.evaluate(()=>window.calls.filter(c=>c[0]==='syncRuntimeStatus').at(-1)[1].nativeMicrophoneReady),null);
    await page.waitForTimeout(1600);
    await page.evaluate(()=>{window.unhealthy=false;window.listeners['voco:toggle-dictation']({payload:null});});
    await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2&&window.store.getState().status==='recording');
    expected.push('failed-default-microphone-asks-for-no-choice');record(expected.at(-1));
    // A press meant to stop a dictation that VOCO has just ended by itself opens no microphone, and doesn't
    // look for one either. VOCO says so, since it may have been meant to start, and the next press starts.
    await activate();await page.evaluate(()=>window.unhealthy=true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    const searches=await listReads();
    await press();
    await page.waitForFunction(()=>window.calls.some(call=>call[0]==='showNotification'&&call[1]==='Dictation had already stopped'));
    await page.waitForTimeout(200);
    assert.equal(await begins(),1,'A press meant as Stop started a dictation');assert.equal(await page.evaluate(()=>window.store.getState().status),'idle');
    assert.equal(await listReads(),searches);
    await page.evaluate(()=>{window.unhealthy=false;});await press();
    await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2&&window.ack===4);
    await press();await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    expected.push('a-press-just-after-voco-ended-a-dictation-is-its-stop');record(expected.at(-1));
    // So is a press while VOCO still ends it, as when the sound server froze. VOCO answers it at once.
    await activate();
    await page.evaluate(()=>{window.holdStop=new Promise(resolve=>{window.releaseStop=resolve;});window.unhealthy=true;});
    await page.waitForFunction(()=>window.store.getState().status==='processing');
    await press();
    await page.waitForFunction(()=>window.calls.some(call=>call[0]==='showNotification'&&call[1]==='Dictation had already stopped'),null,{timeout:2000});
    assert.equal(await page.evaluate(()=>window.store.getState().status),'processing');
    await page.evaluate(()=>{window.holdStop=null;window.releaseStop();});
    await page.waitForFunction(()=>window.store.getState().status==='idle');await page.waitForTimeout(200);
    assert.equal(await begins(),1,'A press meant as Stop started a dictation');
    await page.evaluate(()=>{window.unhealthy=false;});await press();
    await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2&&window.ack===4);
    await press();await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    expected.push('a-press-while-voco-ends-a-dictation-is-its-stop');record(expected.at(-1));
    // The tray's menu says Start dictation, which can't have been meant as the Stop.
    await activate();await page.evaluate(()=>window.unhealthy=true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    await page.evaluate(()=>{window.unhealthy=false;window.listeners['voco:toggle-dictation']({payload:{triggerId:'tray:start'}});});
    await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2&&window.ack===4);
    assert.equal(await page.evaluate(()=>window.calls.some(call=>call[0]==='showNotification'&&call[1]==='Dictation had already stopped')),false);
    await press();await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    expected.push('the-trays-start-just-after-voco-ended-a-dictation-starts');record(expected.at(-1));
    // Long enough after it, a press is a start again. The dictation the person stopped leaves no such time.
    await activate();await page.evaluate(()=>window.unhealthy=true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    await page.waitForTimeout(1600);await page.evaluate(()=>{window.unhealthy=false;});await press();
    await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2&&window.ack===4);
    await press();await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    await press();await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===3&&window.ack===4);
    await press();await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    assert.equal(await page.evaluate(()=>window.calls.some(call=>call[0]==='showNotification'&&call[1]==='Dictation had already stopped')),false);
    expected.push('a-press-long-after-voco-ended-a-dictation-starts');record(expected.at(-1));
    await load('enabled');await page.getByRole('combobox', { name: 'Microphone', exact: true }).waitFor();
    await page.evaluate(()=>{window.source={...window.source,objectSerial:null};window.catalog={revision:'unsupported',sources:[window.source],defaultSelectionToken:'token-1'};});
    await page.getByRole('button',{name:'Refresh devices'}).click();
    await page.getByRole('combobox', { name: 'Microphone', exact: true }).click();
    await page.waitForFunction(()=>document.querySelector('[role="option"][data-value="system-default"]')?.getAttribute('aria-disabled')==='true');
    await page.getByRole('combobox', { name: 'Microphone', exact: true }).press('Escape');
    assert.equal((await state()).source,null);assert.equal((await state()).ready,false);await noCapture();
    expected.push('unsupported-default-source-cannot-be-approved');record(expected.at(-1));
    const beginAgain=async()=>{
      await page.evaluate(()=>{window.unhealthy=false;window.transcriptionError=false;window.store.getState().setSurface('hidden');});
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2 && window.ack===4);
      const starts=(await state()).commands.filter(x=>x.name==='native_capture_begin');
      assert.ok(starts[1].args.request.sessionId>starts[0].args.request.sessionId);
      assert.ok(starts[1].args.request.generation>starts[0].args.request.generation);
      assert.equal(starts[1].args.request.selectionToken,'token-1');
      assert.equal((await state()).streams,0);
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    };
    await activate();await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    await beginAgain();expected.push('same-app-second-recording-after-healthy-stop');record(expected.at(-1));
    // A muted microphone interrupts nothing, so VOCO says at Stop that it heard only silence.
    await load('enabled');await chooseNative('token-1');await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
    await page.evaluate(()=>{window.mutedFixture=true;window.onboardingFixture=true;window.silentFixture=true;window.allowBegin=true;window.store.getState().setSurface('hidden');window.listeners['voco:toggle-dictation']({payload:null});});
    // The fixture's second of audio comes at once, but the clock says how long VOCO listened.
    await page.waitForFunction(()=>window.ack===5);await page.waitForTimeout(1000);await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification').map(c=>c.slice(1))),[['VOCO heard nothing',plainWords.silence]]);
    assert.equal(await page.evaluate(()=>window.calls.some(c=>c[0]==='pasteDesktopText')),false);assert.equal((await state()).ready,true);
    expected.push('wholly-silent-dictation-names-the-muted-microphone');record(expected.at(-1));
    // The fixture's 0.8 s of audio reaches a limit that short, as 10 minutes reach the real one: the dictation ends by itself, its words are typed and VOCO says why, once.
    const shortLimit=async route=>{const response=await route.fetch();const source=await response.text();assert.ok(source.includes('MAX_RECORDING_SECONDS = 600'));await route.fulfill({response,body:source.replace('MAX_RECORDING_SECONDS = 600','MAX_RECORDING_SECONDS = 0.8')});};
    await page.route(/\/dictationRecovery\.ts/,shortLimit);
    await activate();await page.waitForFunction(()=>window.store.getState().status==='idle');
    assert.ok(await page.evaluate(()=>window.calls.some(c=>c[0]==='pasteDesktopText'&&c[1]==='Fixture transcript')));
    const limitNotices=await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification').map(c=>c.slice(1)));
    assert.equal(limitNotices.length,1);assert.equal(limitNotices[0][0],'Dictation stopped');assert.match(limitNotices[0][1],/^VOCO listens for at most .* minutes at a time\. Start again to carry on\.$/);
    assert.equal((await state()).ready,true);
    // The notice asks to start again. A press that comes too soon to answer it is told why nothing starts.
    await press();await page.waitForFunction(()=>window.calls.filter(c=>c[0]==='showNotification').length===2);
    assert.equal(await page.evaluate(()=>window.calls.filter(c=>c[0]==='showNotification')[1][1]),'Dictation had already stopped');
    assert.equal(await begins(),1);
    await page.unroute(/\/dictationRecovery\.ts/,shortLimit);
    expected.push('dictation-that-reaches-the-time-limit-says-why-it-stopped');record(expected.at(-1));
    await activate();await page.evaluate(()=>window.unhealthy=true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error);
    assert.equal((await state()).source,null);assert.equal((await state()).ready,false);
    await page.evaluate(()=>window.store.getState().setSurface('settings'));
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await page.getByRole('button',{name:'Refresh devices'}).click();
    await chooseNative('token-1');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_select_source').length,2);
    // Nobody does all that in the time for which a press is still the Stop.
    await page.waitForTimeout(1600);
    await beginAgain();expected.push('same-app-second-recording-after-controlled-failure');record(expected.at(-1));
    // With no microphone chosen, each start takes the system default as it is
    // then: a headset that became the default after the first dictation is the
    // one the second records from. A microphone the person chose stays.
    const headset={selectionToken:'token-2',name:'fixture-headset',label:'Public fixture headset',index:63,objectSerial:'63',isMonitor:false};
    const dictateFrom=async(count)=>{
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(n=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===n&&window.ack===4,count);
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
      return (await state()).commands.filter(x=>x.name==='native_capture_begin').at(-1).args.request.selectionToken;
    };
    await load('enabled');await page.getByRole('combobox',{name:'Microphone',exact:true}).waitFor();
    await page.evaluate(()=>{window.allowBegin=true;window.store.getState().setSurface('hidden');});
    await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
    assert.equal(await dictateFrom(1),'token-1');
    await page.evaluate(added=>{window.catalog={revision:'r2',sources:[window.source,added],defaultSelectionToken:'token-2'};},headset);
    assert.equal(await dictateFrom(2),'token-2','A start with no microphone chosen must record from the system default as it is now');
    assert.equal((await state()).source.selectionToken,'token-2');
    assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceChosen),false);
    expected.push('start-follows-a-changed-system-default');record(expected.at(-1));
    await load('enabled');await chooseNative('token-1');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSourceChosen===true);
    await page.evaluate(added=>{window.allowBegin=true;window.catalog={revision:'r2',sources:[window.source,added],defaultSelectionToken:'token-2'};window.store.getState().setSurface('hidden');},headset);
    await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
    assert.equal(await dictateFrom(1),'token-1','A chosen microphone must outlast a change of the system default');
    expected.push('chosen-microphone-outlasts-a-changed-system-default');record(expected.at(-1));
    // A sound service that stops and starts again hangs up, then lists no
    // microphone for a moment, and says so to everyone who listens. A press just
    // then waits for its default.
    const noDefault='No default microphone is available. Connect a microphone or choose one in Microphone settings.';
    const notices=()=>page.evaluate(()=>window.calls.filter(x=>x[0]==='showNotification').map(x=>x.slice(1,3)));
    const loadHidden=async()=>{
      await load('enabled');await page.getByRole('combobox',{name:'Microphone',exact:true}).waitFor();
      await page.evaluate(()=>{
        window.allowBegin=true;window.catalogBefore=window.catalog;window.store.getState().setSurface('hidden');
        window.noDefault=()=>{window.catalogError=null;window.catalog={revision:'restarted',sources:[],defaultSelectionToken:null};};
        window.devicesChanged=()=>navigator.mediaDevices.dispatchEvent(new Event('devicechange'));
        window.serviceBack=()=>{window.catalogError=null;window.catalog=window.catalogBefore;window.devicesChanged();};
      });
      await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
    };
    for(const hangsUp of [false,true]) {
      await loadHidden();
      await page.evaluate(hangsUp=>{
        window.noDefault();if(hangsUp)window.catalogError='audio-server-disconnected';
        window.listeners['voco:toggle-dictation']({payload:null});
        setTimeout(()=>{window.noDefault();window.devicesChanged();},300);
        setTimeout(()=>window.serviceBack(),700);
      },hangsUp);
      await page.waitForFunction(()=>window.store.getState().status==='recording'||window.calls.some(x=>x[0]==='showNotification'));
      assert.deepEqual(await notices(),[],`A press while the sound service restarts must wait for its default microphone, hangs up ${hangsUp}`);
      assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').at(-1).args.request.selectionToken,'token-1');
      await press();
      await page.waitForFunction(()=>window.store.getState().status==='idle');
    }
    expected.push('start-waits-for-a-restarted-sound-service');record(expected.at(-1));
    // Nothing shows that VOCO waits, so a second press then gets the answer and
    // opens nothing, and the next one records. The lock's Stop says nothing.
    await loadHidden();await page.evaluate(()=>window.noDefault());
    let lookups=await listReads();
    await press();await page.waitForFunction(n=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>n,lookups);
    lookups=await page.evaluate(()=>{
      window.listeners['voco:toggle-dictation']({payload:null});
      return window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length;
    });
    await page.waitForFunction(()=>window.calls.some(x=>x[0]==='showNotification'));
    assert.equal(await listReads(),lookups,'A second press must end the wait');
    await page.evaluate(()=>window.serviceBack());await page.waitForTimeout(500);
    assert.deepEqual(await notices(),[['Microphone setup required',noDefault]]);await noCapture();
    await press();await page.waitForFunction(()=>window.store.getState().status==='recording');
    await press();await page.waitForFunction(()=>window.store.getState().status==='idle');
    await loadHidden();await page.evaluate(()=>window.noDefault());
    lookups=await listReads();
    await press();await page.waitForFunction(n=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>n,lookups);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:{triggerId:'session:locked',action:'stop'}}));
    await page.waitForTimeout(2500);assert.deepEqual(await notices(),[]);await noCapture();
    expected.push('a-second-press-while-a-start-waits-gets-the-answer');record(expected.at(-1));
    // With none for longer than a restart takes, each press is answered at once,
    // from one look at the list.
    for(const [failure,message] of [[null,noDefault],['audio-server-disconnected',"VOCO can't reach your system's sound server. Try again in a moment. If that doesn't help, sign out and back in."]]) {
      await loadHidden();
      lookups=await listReads();
      await page.evaluate(failure=>{window.noDefault();window.catalogError=failure;window.devicesChanged();},failure);
      await page.waitForFunction(n=>window.nativeCommands.filter(x=>x.name==='native_capture_list_sources').length>n,lookups);
      await page.waitForTimeout(2100);
      lookups=await listReads();
      for(let count=1;count<=4;count+=1) {
        await press();
        await page.waitForFunction(n=>window.calls.filter(x=>x[0]==='showNotification').length===n,count);
        await page.waitForTimeout(100);
        assert.equal(await listReads(),lookups+count,'A press without a microphone must not wait');
      }
      assert.deepEqual(await notices(),Array(4).fill(['Microphone setup required',message]));await noCapture();
    }
    expected.push('each-press-without-a-microphone-is-answered-at-once');record(expected.at(-1));
    // A snap whose microphone permission is taken away while VOCO runs lists no
    // microphone, however many are connected. The start and the microphone list
    // name the permission, and a chosen microphone is still chosen once it is back.
    const permission='The VOCO snap can\'t use the microphone yet. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:audio-record. Then try again.';
    const withdraw=(detail,allowed=!detail)=>page.evaluate(access=>{
      window.catalogBefore=window.catalog;window.catalog={revision:'none',sources:[],defaultSelectionToken:null};
      window.nativeHandlers.microphoneAccess=()=>access;
    },{allowed,...detail&&{detail}});
    // So does one whose snapd is stopped, though nothing refuses it.
    const silent="Your system's snap service isn't answering, so VOCO can't use the microphone. Restart the computer, then try again.";
    for(const [detail,expectedMessage,allowed] of [[permission,permission,false],[silent,silent,true],[null,noDefault,true]]) {
      await load('enabled');await page.getByRole('combobox',{name:'Microphone',exact:true}).waitFor();
      await withdraw(detail,allowed);
      await page.evaluate(()=>{window.store.getState().setSurface('hidden');});
      await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
      await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
      const said=await (await page.waitForFunction(()=>window.calls.find(x=>x[0]==='showNotification'))).jsonValue();
      assert.deepEqual(said.slice(1,3),['Microphone setup required',expectedMessage]);
      assert.equal(await page.evaluate(()=>window.store.getState().error),expectedMessage);await noCapture();
    }
    expected.push('start-names-a-withdrawn-microphone-permission');record(expected.at(-1));
    for(const [detail,allowed] of [[permission,false],[silent,true]]) {
      await load('enabled');await chooseNative('token-1');
      await page.waitForFunction(()=>window.store.getState().nativeCaptureSourceChosen===true);
      await withdraw(detail,allowed);
      await page.getByRole('button',{name:'Refresh devices'}).click();
      await page.getByText(detail,{exact:true}).waitFor();
      await page.evaluate(()=>{window.catalog=window.catalogBefore;window.nativeHandlers.microphoneAccess=()=>({allowed:true});});
      await page.getByRole('button',{name:'Refresh devices'}).click();
      await page.getByText(detail,{exact:true}).waitFor({state:'detached'});
      assert.equal((await state()).source?.selectionToken,'token-1');
      assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceChosen),true);await noCapture();
    }
    expected.push('settings-name-a-withdrawn-microphone-permission');record(expected.at(-1));
    // The page is replaced, as after a crash of the window: the microphone the
    // person chose in the one before stays, also when the new page can't read
    // its first list.
    const chosenIs=async(token)=>{
      await page.waitForFunction(token=>window.store.getState().nativeCaptureSource?.selectionToken===token&&window.store.getState().nativeCaptureSourceChosen===true,token);
      assert.equal((await state()).ready,true);
    };
    const dictateHidden=async()=>{
      await page.evaluate(()=>{window.allowBegin=true;window.store.getState().setSurface('hidden');});
      await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
      return dictateFrom(1);
    };
    await load('enabled&choice=kept');await chooseNative('token-2');await chosenIs('token-2');
    await load('enabled&choice=kept');
    assert.equal(await dictateHidden(),'token-2','A chosen microphone must outlast the page it was chosen in');
    await chosenIs('token-2');assert.deepEqual(await changed(),[]);
    await load('enabled&choice=kept&catalogError=Source enumeration unavailable');await page.getByText(plainWords.noServer,{exact:true}).waitFor();
    await page.evaluate(()=>{window.catalogError=null;});
    assert.equal(await dictateHidden(),'token-2');await chosenIs('token-2');assert.deepEqual(await changed(),[]);
    expected.push('chosen-microphone-outlasts-a-replaced-page');record(expected.at(-1));
    // Gone by then, it is a lost choice: the new page's next start takes the
    // system default in its place and says so, and the page after it starts
    // from there.
    await load('enabled&choice=unplugged');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSourceLost===true);
    assert.equal((await state()).source,null);assert.equal((await state()).ready,false);
    assert.equal(await dictateHidden(),'token-1');assert.deepEqual(await changed(),[microphoneChanged]);
    await load('enabled&choice=kept');
    assert.equal(await dictateHidden(),'token-1');assert.deepEqual(await changed(),[]);
    expected.push('chosen-microphone-gone-with-the-page-is-replaced-with-a-word');record(expected.at(-1));
    // "System default" chosen over a microphone is what the next page starts from, also where that microphone is the default.
    await load('enabled&choice=kept');await chooseNative('token-1');await chosenIs('token-1');await chooseNative('system-default');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSourceChosen===false&&window.store.getState().nativeCaptureSource!==null);
    await load('enabled&choice=kept');
    assert.equal(await dictateHidden(),'token-1');
    assert.equal(await page.evaluate(()=>window.store.getState().nativeCaptureSourceChosen),false);
    expected.push('system-default-chosen-again-outlasts-a-replaced-page');record(expected.at(-1));
    for(const recoveredMode of ['off','enabled']) {
      await load('error');await page.waitForFunction(()=>window.store.getState().error?.startsWith('Failed to initialize:'));
      assert.equal(await page.evaluate(()=>window.workletLoads||0),0);
      await page.evaluate(mode=>window.captureScenario=mode,recoveredMode);
      await page.getByRole('button',{name:'Retry capture setup'}).click();
      await page.waitForFunction(()=>window.calls.some(x=>x[0]==='syncRuntimeStatus'&&x[1].runtimeInitialized===true));
      assert.equal(await page.evaluate(()=>window.store.getState().error),null);
      if(recoveredMode==='off') {
        assert.ok(await page.evaluate(()=>window.workletLoads>0));assert.equal((await state()).mode,'webkit');
        assert.equal(await page.evaluate(()=>window.calls.filter(x=>x[0]==='syncRuntimeStatus').at(-1)[1].nativeMicrophoneReady),null);
      } else {
        await noCapture();assert.equal(await page.evaluate(()=>window.workletLoads||0),0);
        await chooseNative('token-1');
        await page.waitForFunction(()=>window.store.getState().microphoneReady===true);
        await page.evaluate(()=>window.store.getState().setMicrophonePermission('denied'));
        await page.waitForFunction(()=>window.calls.some(x=>x[0]==='syncRuntimeStatus'&&x[1].nativeMicrophoneReady===true&&x[1].microphonePermission==='denied'));
        assert.equal(await page.evaluate(()=>window.store.getState().microphonePermission),'denied');await noCapture();
      }
      expected.push('failed-setup-retry-'+recoveredMode+'-completes-initialization');record(expected.at(-1));
    }
    await load('enabled');await chooseNative('token-1');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
    await page.evaluate(()=>window.store.getState().setSurface('hidden'));
    await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.nativeCommands.some(x=>x.name==='native_capture_begin')&&window.store.getState().nativeCaptureSource===null);
    assert.equal((await state()).ready,false);assert.equal((await state()).streams,0);assert.equal((await state()).enums,0);
    expected.push('native-start-failure-revokes-grant-without-fallback');record(expected.at(-1));
    await load('enabled');await chooseNative('token-1');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
    await page.evaluate(()=>{window.deferBegin=true;window.store.getState().setSurface('hidden');});
    await page.waitForFunction(()=>window.listeners['voco:toggle-dictation']);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>typeof window.rejectBegin==='function');
    // Ownership fault injection, not an enabled UI selection during startup.
    await page.evaluate(()=>{window.newerSource={...window.source,selectionToken:'token-newer',index:63,objectSerial:'63'};window.store.getState().setNativeCaptureSource(window.newerSource);window.rejectBegin(Error('stream-create-failed'));});
    await page.waitForFunction(words=>window.store.getState().error===words,plainWords.failed);
    assert.equal((await state()).source.selectionToken,'token-newer');assert.equal((await state()).ready,true);
    assert.equal((await state()).streams,0);assert.equal((await state()).enums,0);
    expected.push('late-begin-rejection-preserves-newer-source-ownership-fault');record(expected.at(-1));
    // A Say it check whose microphone fails after the person left the page
    // leaves its error with the store. The next check takes the system default
    // first, which can outlast the hook's first look: it must not report the
    // earlier error, nor let go of the recording it then starts.
    await load('enabled');
    await page.evaluate(()=>{const {config,setConfig}=window.store.getState();setConfig({...config,myWords:['GitHub']});window.deferBegin=true;});
    const settingsPage=name=>page.getByRole('button',{name,exact:true}).click();
    await settingsPage('My words');
    await page.getByRole('button',{name:'Say it: GitHub',exact:true}).click();
    await page.waitForFunction(()=>typeof window.rejectBegin==='function');
    await settingsPage('Settings');
    await page.evaluate(()=>window.rejectBegin(Error('Earlier microphone failure')));
    await page.waitForFunction(()=>window.store.getState().status==='error'&&window.store.getState().dictationPurpose==='words');
    await page.evaluate(()=>{window.deferBegin=false;window.allowBegin=true;window.holdCatalog=new Promise(resolve=>setTimeout(resolve,300));});
    await settingsPage('My words');
    await page.getByRole('button',{name:'Say it: GitHub',exact:true}).click();
    await page.waitForFunction(()=>window.store.getState().status==='recording');
    await page.getByRole('button',{name:'Done saying GitHub',exact:true}).waitFor();
    assert.equal(await page.getByText('Earlier microphone failure',{exact:false}).count(),0);
    await settingsPage('Settings');
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    assert.equal((await state()).commands.filter(x=>x.name==='native_capture_begin').length,2);
    expected.push('say-it-follows-its-own-recording-after-an-unseen-failure');record(expected.at(-1));
    const verifyRetainedWitness=async(outcome)=>{
      await page.waitForFunction(()=>window.auditUploads.length===1);
      const proof=await page.evaluate(()=>{
        const packet=window.auditUploads[0],view=new DataView(packet.buffer),n=view.getUint32(0,true);
        const metadata=JSON.parse(new TextDecoder().decode(packet.slice(4,4+n)));
        const original=window.issuedFixturePcm,source=new DataView(original.buffer,original.byteOffset,original.byteLength);
        let mismatches=0,sum=0;
        for(let i=0;i<original.byteLength/4;i++){
          const actual=view.getFloat32(4+n+i*4,true),expected=(source.getInt16(i*4,true)+source.getInt16(i*4+2,true))/65536;
          if(!Object.is(actual,expected))mismatches++;
          sum+=actual;
        }
        return {metadata,mismatches,mean:sum/(original.byteLength/4),payloadBytes:packet.length-4-n,identity:window.captureIdentity};
      });
      assert.equal(proof.mismatches,0);assert.ok(proof.mean>.1,'DC bias must still be present before preparation');
      assert.equal(proof.payloadBytes,35280*4);assert.equal(proof.metadata.sampleCount,35280);
      assert.equal(proof.metadata.terminalOutcome,outcome);assert.deepEqual(proof.metadata.nativeCaptureIdentity,proof.identity);
      assert.equal(proof.metadata.captureDescriptor.sourceSampleRate,44100);
      assert.equal(proof.metadata.stage,'renderer-retained-source-before-dc-resample');
    };
    // Transport fault injection: a retained prefix followed by one lost Drain reply.
    // Native queue/lease behavior is tested separately; this fixture isolates renderer ownership.
    await activate(true);assert.equal(await streamStarts(),1);
    await page.evaluate(()=>{
      const invoke=window.nativeInvoke,identity={...window.captureIdentity};
      const raw=window.issuedFixturePcm.slice(0,35280);
      const meta=new TextEncoder().encode(JSON.stringify({version:1,...identity,
        blocks:[{sequence:5,frameStart:35280,frames:8820,byteOffset:0,byteLength:35280}],
        receipt:{state:'stopping',producedFrames:44100,lastSequence:5,corkAcknowledged:false,
          barrierAcknowledged:false,limitReached:false,acknowledgedSequence:4,health:{healthy:true,reason:null}}}));
      const packet=new Uint8Array(4+meta.length+raw.length);new DataView(packet.buffer).setUint32(0,meta.length,true);
      packet.set(meta,4);packet.set(raw,4+meta.length);
      window.nativeInvoke=(name,args)=>{
        if(name==='native_capture_drain'&&!window.stallInjected&&args.request.sessionId===identity.sessionId){
          window.stallInjected=true;window.nativeCommands.push({name,args});
          return new Promise(resolve=>{window.resolveOldDrain=()=>{window.oldDrainReleased=true;resolve(packet.buffer);};});
        }
        return invoke(name,args);
      };
    });
    await page.waitForFunction(()=>window.stallInjected===true);
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().error,{},{timeout:12000});
    await verifyRetainedWitness('interrupted');
    assert.equal((await state()).source,null);assert.equal((await state()).ready,false);
    await page.evaluate(()=>window.store.getState().setSurface('popover'));
    assert.equal(await page.getByRole('button',{name:'Discard recovery',exact:true}).count(),0);
    assert.equal(await page.locator('vite-error-overlay').count(),0);
    await save('stall-recovery-view.json',{url:page.url(),title:await page.title(),text:await page.locator('body').innerText(),browser:'Browser plugin not available; regular Playwright',viewport:page.viewportSize()});
    await page.screenshot({path:path.join(out,'stall-recovery.png')});
    assert.equal(await streamStarts(),1,'A drain timeout must not start another transcription');
    // Only the window knows this one, and the person reads what it means, so the window logs it.
    assert.deepEqual(await page.evaluate(()=>window.calls.filter(c=>c[0]==='logDictationFailure').map(c=>c[1])),['Native capture operation timed out']);
    expected.push('drain-timeout-clears-content-without-automatic-output');record(expected.at(-1));
    await page.evaluate(()=>window.store.getState().setSurface('settings'));
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await page.getByRole('button',{name:'Refresh devices'}).click();
    await chooseNative('token-1');
    await page.waitForFunction(()=>window.store.getState().nativeCaptureSource!==null);
    await page.evaluate(()=>window.store.getState().setSurface('hidden'));
    await page.waitForTimeout(1600);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.nativeCommands.filter(x=>x.name==='native_capture_begin').length===2&&window.ack===4);
    await page.evaluate(()=>window.resolveOldDrain());
    await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,60)));
    assert.equal((await state()).ready,true);assert.ok((await state()).source);
    assert.equal(await page.evaluate(()=>window.store.getState().recovery),null);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().transcript===''&&window.store.getState().status==='idle');
    const lateProof=await page.evaluate(()=>({released:window.oldDrainReleased,
      streamSamples:window.nativeCommands.filter(x=>x.name==='speech_stream'&&x.args.request.op==='push'&&x.args.request.dictation_session_id===window.captureIdentity.sessionId).reduce((s,x)=>s+atob(x.args.request.audio_f32).length/4,0),
      starts:window.nativeCommands.filter(x=>x.name==='native_capture_begin').map(x=>x.args.request),
      uploads:window.auditUploads.length,cancels:window.nativeCommands.filter(x=>x.name==='native_capture_cancel').map(x=>x.args.request)}));
    assert.equal(lateProof.released,true);assert.equal(lateProof.streamSamples,35280);
    assert.ok(lateProof.starts[1].sessionId>lateProof.starts[0].sessionId);
    assert.ok(lateProof.starts[1].generation>lateProof.starts[0].generation);
    assert.equal(lateProof.uploads,1);assert.equal(lateProof.cancels.length,1);
    assert.equal(lateProof.cancels[0].sessionId,lateProof.starts[0].sessionId);
    await save('late-drain-proof.json',lateProof);
    expected.push('late-timed-out-drain-cannot-contaminate-fresh-recording');record(expected.at(-1));
    await activate(true);
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await verifyRetainedWitness('healthy-stop');
    await page.waitForFunction(()=>window.store.getState().status==='idle'&&window.store.getState().transcript==='');
    expected.push('opt-in-audit-retains-exact-source-before-dc-and-resampling');record(expected.at(-1));
    // Real App observation wiring at actual desktop panel sizes. No native capture begins.
    await load('enabled');
    await page.evaluate(() => {
      window.source.label = 'Remapped voco_test_sink_8dacc27a8e4a4c8f.monitor';
      window.store.getState().setNativeCaptureSource({ ...window.source });
      window.shortcutObservation = { hotkey: 'Alt+D', route: null, state: 'unavailable', detail: 'No readable keyboard. Select VOCO Dictation explicitly in Input Sources.' };
      const originalCall = window.nativeCall;
      window.nativeCall = async (name, args) => {
        if (name !== 'getRuntimeDiagnostics') return originalCall(name, args);
        window.diagnosticRequests = (window.diagnosticRequests || 0) + 1;
        const base = await originalCall(name, args);
        if (window.deferDiagnostics) return new Promise(resolve => { window.resolveDiagnostics = () => resolve({ ...base, shortcut: { hotkey: 'Alt+D', route: 'evdev', state: 'available', detail: 'Old observation' } }); });
        return { ...base, shortcut: { ...window.shortcutObservation } };
      };
      window.store.getState().setSurface('popover');
    });
    await page.setViewportSize({ width: 420, height: 520 });
    await page.waitForFunction(() => (window.diagnosticRequests || 0) > 0);
    await page.getByText('Check shortcut setup in Help.', { exact: true }).waitFor();
    const footer = page.getByRole('button', { name: 'Microphone: Remapped voco_test_sink_8dacc27a8e4a4c8f.monitor', exact: true });
    await captureStyledPanel('shortcut-unavailable-popover-420x520', footer, { width: 420, height: 520 });
    await noCapture();
    expected.push('unavailable-shortcut-and-approved-native-footer-at-popover-size'); record(expected.at(-1));

    await page.setViewportSize({ width: 760, height: 560 });
    await page.getByRole('button', { name: 'Settings', exact: true }).click();
    await page.getByRole('button', { name: 'Shortcut', exact: true }).click();
        await page.getByRole('button', { name: 'Change shortcut', exact: true }).click();
    await page.getByText('Shortcut help',{exact:true}).click();
    await page.getByText('No readable keyboard.', { exact: false }).waitFor();
    await captureStyledPanel('shortcut-settings-760x560', page.getByRole('button', { name: 'Record keys', exact: true }), { width: 760, height: 560 });
    await captureStyledPanel('shortcut-settings-instructions-760x560', page.getByText('To dictate into other apps, start dictation from the tray or assign the command voco --toggle to a shortcut in your desktop\'s keyboard settings.', { exact: true }), { width: 760, height: 560 });
    await page.evaluate(() => { window.shortcutObservation = { hotkey: 'Alt+D', route: 'ibus', state: 'focus-required', detail: 'Focus a supported input field.' }; });
    await page.getByText('The optional VOCO Dictation input source handles this shortcut only in supported text fields. To dictate into other apps, start dictation from the tray or assign the command voco --toggle to a shortcut in your desktop\'s keyboard settings.', { exact: true }).waitFor();
    expected.push('settings-shows-current-focus-required-ibus-instructions'); record(expected.at(-1));

    await page.evaluate(() => { window.deferDiagnostics = true; });
    await page.waitForFunction(() => typeof window.resolveDiagnostics === 'function');
    await page.evaluate(() => {
      window.store.getState().setConfig({ ...window.store.getState().config, hotkey: 'Alt+X' });
      window.resolveDiagnostics();
      window.deferDiagnostics = false;
    });
    await page.getByText('Shortcut configured: Alt+X. Start dictation from the tray.', { exact: false }).waitFor();
    assert.equal(await page.getByText('Click where you want the text, then use your shortcut.', { exact: true }).count(), 0);
    await noCapture();
    expected.push('late-old-key-diagnostic-cannot-advertise-new-configuration'); record(expected.at(-1));
    const prepareDeferredDiagnostics = async () => {
      await load('enabled');
      await page.evaluate(() => {
        const originalCall = window.nativeCall;
        window.observerCalls = 0;
        window.holdObserver = false;
        window.nativeCall = async (name, args) => {
          if (name === 'saveConfigPatch') {
            window.savePending = true;
            return new Promise(resolve => { window.finishSave = () => resolve({ revision: 2, config: { ...window.config, ...args[0] } }); });
          }
          if (name !== 'getRuntimeDiagnostics') return originalCall(name, args);
          window.observerCalls += 1;
          const base = await originalCall(name, args);
          const reply = { ...base, shortcut: { hotkey: 'Alt+D', route: 'global-shortcut', state: 'available', detail: 'Verified mock registration' } };
          if (window.holdObserver) return new Promise(resolve => {
            // Accepting this late reply would flip desktop setup to ready.
            window.finishObserver = () => resolve({ ...reply,
              desktopInput: { available: true, detail: 'Desktop input is ready.' },
              desktopPaste: { enabled: true, available: true, detail: 'Desktop paste is ready.' } });
          });
          return reply;
        };
        window.store.getState().setSurface('popover');
      });
      await page.getByText('Click where you want the text, then use your shortcut.', { exact: true }).waitFor();
      await page.evaluate(() => { window.holdObserver = true; });
      await page.waitForFunction(() => typeof window.finishObserver === 'function');
    };

    await prepareDeferredDiagnostics();
    const pendingCalls = await page.evaluate(() => window.observerCalls);
    await page.getByText('Click where you want the text, then start dictation.', { exact: true }).waitFor({ timeout: 3000 });
    const openStarted = performance.now();
    await page.getByRole('button', { name: 'Settings', exact: true }).click();
    await page.getByRole('button', { name: 'Shortcut', exact: true }).waitFor({ timeout: 3000 });
    assert.ok(performance.now() - openStarted < 3000, 'Pending observer must not block Settings');
    await page.waitForTimeout(2500); // Cross two poll intervals while the same backend call remains pending.
    assert.equal(await page.evaluate(() => window.observerCalls), pendingCalls);
    expected.push('available-status-expires-and-permanent-pending-observer-does-not-accumulate'); record(expected.at(-1));

    for (const transition of ['hide', 'save', 'unmount']) {
      await prepareDeferredDiagnostics();
      if (transition === 'save') {
        await page.getByRole('button', { name: 'Settings', exact: true }).click();
        await page.getByRole('button', { name: 'Shortcut', exact: true }).click();
        await page.getByRole('button', { name: 'Change shortcut', exact: true }).click();
        // The editor opens recording; Escape leaves that for the field.
        await page.getByLabel('Start and stop dictation', { exact: true }).press('Escape');
        await page.getByLabel('Start and stop dictation', { exact: true }).fill('Alt+X');
        await page.getByRole('button', { name: 'Apply shortcut', exact: true }).click();
        await page.waitForFunction(() => window.savePending === true);
      } else if (transition === 'hide') {
        await page.evaluate(() => window.store.getState().setSurface('hidden'));
        await page.waitForFunction(() => !document.querySelector('.voco-panel'));
      } else {
        await page.evaluate(() => window.reactRoot.unmount());
      }
      const syncedSetupStates = () => page.evaluate(() =>
        window.calls.filter(call => call[0] === 'syncRuntimeStatus').map(call => call[1].cursorSetupState));
      // Unmounted, the App has no effect left to sync from; a late reply
      // could only publish through the shared store or a native call.
      const published = () => page.evaluate(() =>
        ({ calls: window.calls.length, commands: window.nativeCommands.length, store: JSON.stringify(window.store.getState()) }));
      const setupBefore = await syncedSetupStates();
      const publishedBefore = await published();
      assert.equal(setupBefore.at(-1), 'not-enabled');
      await page.evaluate(async () => {
        window.finishObserver();
        await new Promise(resolve => setTimeout(resolve, 50));
      });
      if (transition !== 'unmount') {
        assert.ok((await syncedSetupStates()).slice(setupBefore.length).every(state => state === setupBefore.at(-1)),
          'Rejected late observer must not publish any diagnostics');
      } else {
        assert.deepEqual(await published(), publishedBefore, 'Rejected late observer must not publish after unmount');
      }
      assert.equal(await page.getByText('Click where you want the text, then use your shortcut.', { exact: true }).count(), 0);
      if (transition === 'save') await page.evaluate(() => window.finishSave());
      await noCapture();
      expected.push('late-observer-after-' + transition + '-cannot-publish'); record(expected.at(-1));
    }
    // Review is an explicit action, independent of current recording state.
    await page.setViewportSize({ width: 820, height: 680 });
    await activate();
    await page.evaluate(() => window.listeners['voco:toggle-dictation']({ payload: null }));
    await page.waitForFunction(() => window.store.getState().status === 'idle');
    assert.equal(await page.evaluate(()=>window.store.getState().transcript),'');
    assert.equal(await page.evaluate(()=>window.nativeCommands.filter(x=>x.name==='list_crash_recovery').length),0);
    await page.evaluate(() => {
      window.crashEntries=[{id:'11111111-1111-1111-1111-111111111111',text:'Synthetic interrupted dictation.',createdAt:1790625600000}];
      window.listeners['voco:open-review']({payload:{}});
    });
    await page.getByRole('textbox',{name:'Recovered transcript'}).waitFor();
    assert.equal(await page.getByRole('textbox',{name:'Recovered transcript'}).inputValue(),'Synthetic interrupted dictation.');
    await page.evaluate(()=>{window.failClipboard=true;});
    await page.getByRole('button',{name:'Copy transcript',exact:true}).click();
    await page.getByText('Copy failed. Your text is still available.',{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.crashEntries.length),1);
    // A control disabled while focused can drop keyboard focus, so a keyboard
    // copy keeps Copy focused and enabled while it runs and after it finishes.
    await page.evaluate(()=>{window.failClipboard=false;window.holdCopy=new Promise(resolve=>{window.releaseCopy=resolve;});});
    const focused=()=>page.evaluate(()=>({label:document.activeElement?.textContent,disabled:document.activeElement?.disabled}));
    await page.getByRole('button',{name:'Copy transcript',exact:true}).focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(button=>button.textContent==='Discard'&&button.disabled));
    assert.deepEqual(await focused(),{label:'Copy transcript',disabled:false});
    await page.evaluate(()=>{window.holdCopy=null;window.releaseCopy();});
    await page.getByText('Copied.',{exact:true}).waitFor();
    assert.deepEqual(await focused(),{label:'Copy transcript',disabled:false});
    assert.equal(await page.evaluate(()=>window.copiedText),'Synthetic interrupted dictation.');
    // The desktop command sets CLIPBOARD and PRIMARY.
    assert.equal(await page.evaluate(()=>window.calls.filter(call=>call[0]==='copyDesktopText').at(-1)?.[1]),'Synthetic interrupted dictation.');
    await page.getByRole('button',{name:'Hide to tray',exact:true}).click();
    await page.waitForFunction(()=>window.store.getState().surface==='hidden');
    assert.equal(await page.evaluate(()=>window.crashEntries.length),1);
    await page.evaluate(()=>window.listeners['voco:open-review']({payload:{}}));
    await page.getByRole('button',{name:'Discard',exact:true}).click();
    await page.getByRole('button',{name:'Discard transcript',exact:true}).click();
    await page.getByText('No interrupted dictation.',{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.crashEntries.length),0);
    assert.equal(await page.evaluate(()=>window.nativeCommands.filter(x=>x.name==='dismiss_crash_recovery').length),1);
    expected.push('explicit-tray-review-copies-hides-and-discards-only-prior-crash-text');record(expected.at(-1));
    // Where a desktop shows neither VOCO's tray menu nor its panel, a click on
    // its launcher is the only way in, so each page it can open on offers
    // Review: only while words wait there, and without reading them.
    const transcript=page.getByRole('textbox',{name:'Recovered transcript',exact:true});
    const reviewButton=page.getByRole('button',{name:'Review',exact:true});
    const wordsRead=()=>page.evaluate(()=>window.nativeCommands.filter(call=>call.name==='list_crash_recovery').length);
    const looksForWords=()=>page.evaluate(()=>window.nativeCommands.filter(call=>call.name==='has_crash_recovery').length);
    const launch=async()=>{
      await page.evaluate(()=>{window.store.getState().setSurface('hidden');window.activationPending=true;window.listeners['voco:activate']({payload:null});});
      await page.waitForFunction(()=>window.store.getState().surface!=='hidden');
    };
    const opensReview=async(description,button=reviewButton)=>{
      assert.equal(await wordsRead(),0,description+' read the words before the person asked');
      await button.focus();
      await page.keyboard.press('Enter');
      await transcript.waitFor();
      assert.equal(await transcript.inputValue(),'Synthetic interrupted dictation.');
      assert.equal(await page.evaluate(()=>window.store.getState().surface),'review');
    };
    for (const [name,address,ready] of [
      ['popover','enabled&onboarded=1',()=>page.getByRole('button',{name:'Help',exact:true})],
      ['settings','enabled&onboarded=1',()=>page.getByRole('heading',{name:'Settings',exact:true})],
      ['help','enabled&onboarded=1',()=>page.getByText('My words are not appearing',{exact:true})],
      ['setup','enabled',()=>page.getByRole('button',{name:'Hide to tray',exact:true})],
      ['settings-recovery','config-error',()=>page.getByRole('heading',{name:'VOCO settings need attention',exact:true})],
    ]) {
      await page.goto(origin+'/app-microphone-check?scenario='+address);
      await page.waitForFunction(()=>window.store&&window.listeners['voco:activate']&&window.listeners['voco:open-review']);
      const show=async()=>{
        await launch();
        if(name==='settings')await page.getByRole('button',{name:'Settings',exact:true}).click();
        if(name==='help')await page.getByRole('button',{name:'Help',exact:true}).click();
        await ready().waitFor();
      };
      const before=await looksForWords();
      await show();
      await page.waitForFunction(count=>window.nativeCommands.filter(call=>call.name==='has_crash_recovery').length>count,before);
      assert.equal(await reviewButton.count(),0,name+' offers Review with nothing in it');
      await page.evaluate(()=>{window.crashEntries=[{id:'11111111-1111-1111-1111-111111111111',text:'Synthetic interrupted dictation.',createdAt:1790625600000}];});
      await show();
      await reviewButton.waitFor();
      if(name==='help') {
        // Help names Review where words are missing, so it opens it whatever waits.
        await ready().click();
        await opensReview(name,page.getByRole('button',{name:'Open Review',exact:true}));
      } else await opensReview(name);
      expected.push('review-opens-from-voco-s-window-'+name);record(expected.at(-1));
    }
    // A typed shortcut that isn't saved yet keeps the window open, and the
    // question about it only offers to hide VOCO, so Review waits for its answer.
    await page.goto(origin+'/app-microphone-check?scenario=enabled&onboarded=1');
    await page.waitForFunction(()=>window.store&&window.listeners['voco:activate']&&window.listeners['voco:open-review']);
    await page.evaluate(()=>{window.crashEntries=[{id:'11111111-1111-1111-1111-111111111111',text:'Synthetic interrupted dictation.',createdAt:1790625600000}];});
    await launch();
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await page.getByRole('button',{name:'Shortcut',exact:true}).click();
    await page.getByRole('button',{name:'Change shortcut',exact:true}).click();
    const typedShortcut=page.getByLabel('Start and stop dictation',{exact:true});
    await typedShortcut.press('Escape');
    await typedShortcut.fill('Ctrl+Alt+K');
    assert.equal(await reviewButton.isDisabled(),true,'Review asks about hiding VOCO instead of opening');
    await page.getByRole('button',{name:'Help',exact:true}).click();
    await page.getByText('My words are not appearing',{exact:true}).click();
    assert.equal(await page.getByRole('button',{name:'Open Review',exact:true}).isDisabled(),true);
    await page.getByRole('button',{name:'Shortcut',exact:true}).click();
    await page.getByRole('button',{name:'Cancel',exact:true}).click();
    await opensReview('settings after an unsaved shortcut');
    expected.push('review-waits-for-an-unsaved-shortcut');record(expected.at(-1));
    // The list can arrive between a render and that render's effect, which then
    // took the focus meant for a transcript still to come. React leaves the gap
    // where a render takes 5 ms, so the clock jumps with each one, and the list
    // comes with the first after Review asked for it.
    await page.addInitScript(()=>{window.__REACT_DEVTOOLS_GLOBAL_HOOK__={renderers:new Map(),supportsFiber:true,inject:()=>1,
      onCommitFiberRoot:()=>window.rendered?.(),onCommitFiberUnmount:()=>{}};});
    await page.goto(origin+'/app-microphone-check?scenario=enabled&onboarded=1');
    await page.waitForFunction(()=>Boolean(window.listeners['voco:open-review']));
    await page.evaluate(()=>{
      const now=performance.now.bind(performance);let ahead=0;
      performance.now=()=>now()+ahead;
      window.holdReview=()=>new Promise(resolve=>{window.answerReview=resolve;});
      window.rendered=()=>{ahead+=10;window.answerReview?.();};
      window.crashEntries=[{id:'11111111-1111-1111-1111-111111111111',text:'Synthetic interrupted dictation.',createdAt:1790625600000}];
      window.listeners['voco:open-review']({payload:{}});
    });
    await transcript.waitFor();
    await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Recovered transcript',null,{timeout:5000});
    expected.push('review-focuses-its-transcript-whenever-the-list-arrives');record(expected.at(-1));
    const reviewFocused=()=>page.waitForFunction(()=>window.store.getState().surface==='review'&&document.activeElement?.getAttribute('aria-label')==='Recovered transcript');
    const escapeHides=async()=>{await page.keyboard.press('Escape');await page.waitForFunction(()=>window.store.getState().surface==='hidden');};
    await page.setViewportSize({width:420,height:380});
    await page.goto(origin+'/app-microphone-check?scenario=enabled&onboarded=1');
    await page.waitForFunction(()=>window.listeners['voco:activate']&&window.store?.getState().captureBackendMode==='native');
    const openFromLauncher=async(surface='popover')=>{
      const asked=await page.evaluate(()=>{
        const count=window.nativeCommands.filter(call=>call.name==='has_crash_recovery').length;
        window.activationPending=true;window.listeners['voco:activate']({payload:null});return count;
      });
      await page.waitForFunction(count=>window.nativeCommands.filter(call=>call.name==='has_crash_recovery').length>count,asked);
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal(await page.evaluate(()=>window.store.getState().surface),surface);
    };
    await openFromLauncher();
    assert.equal(await reviewButton.count(),0,'An empty Review adds nothing to the popover');
    await escapeHides();
    await page.evaluate(()=>{window.crashEntries=[{id:'33333333-3333-3333-3333-333333333333',text:'Synthetic words VOCO could not deliver.',createdAt:1790625600000}];});
    await openFromLauncher();
    await reviewButton.focus();await page.keyboard.press('Enter');
    await reviewFocused();
    await escapeHides();
    await openFromLauncher();
    await reviewButton.click();
    await page.getByRole('button',{name:'Discard',exact:true}).click();
    await page.getByRole('button',{name:'Discard transcript',exact:true}).click();
    await page.getByText('No interrupted dictation.',{exact:true}).waitFor();
    await escapeHides();
    await openFromLauncher();
    assert.equal(await reviewButton.count(),0,'The popover offers Review only while it holds something');
    expected.push('popover-offers-review-only-while-it-holds-something');record(expected.at(-1));
    await page.setViewportSize({width:760,height:560});
    const openReview=page.getByRole('button',{name:'Open Review',exact:true});
    const helpWithWords=async()=>{
      await page.getByRole('button',{name:'Help',exact:true}).click();
      await page.getByText('My words are not appearing',{exact:true}).focus();await page.keyboard.press('Enter');
      await openReview.waitFor();
    };
    await helpWithWords();
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.activeElement?.textContent),'Open Review');
    await page.keyboard.press('Enter');
    await page.getByText('No interrupted dictation.',{exact:true}).waitFor();
    await page.waitForFunction(()=>document.activeElement?.textContent==='No interrupted dictation.');
    await escapeHides();
    // While a dictation runs, neither Help nor the menus open Review.
    await activate();await page.evaluate(()=>window.store.getState().setSurface('settings'));
    await helpWithWords();
    assert.equal(await openReview.isDisabled(),true);
    await page.evaluate(()=>window.listeners['voco:open-review']({payload:{}}));
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.deepEqual(await page.evaluate(()=>[window.store.getState().surface,window.store.getState().status]),['settings','recording']);
    await page.evaluate(()=>window.store.getState().setSurface('hidden'));
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    expected.push('help-opens-review-as-the-menus-do');record(expected.at(-1));
    // Dictation works before setup is finished, and until then the launcher opens setup instead of the popover.
    await page.goto(origin+'/app-microphone-check?scenario=enabled');
    await page.waitForFunction(()=>window.listeners['voco:activate']&&window.store?.getState().captureBackendMode==='native'&&window.store.getState().surface==='onboarding');
    await page.getByRole('button',{name:'Start test',exact:true}).waitFor();
    assert.equal(await reviewButton.count(),0,'An empty Review adds nothing to setup');
    await page.getByRole('button',{name:'Hide to tray',exact:true}).click();
    await page.waitForFunction(()=>window.store.getState().surface==='hidden');
    await page.evaluate(()=>{window.allowBegin=true;window.listeners['voco:toggle-dictation']({payload:null});});
    await page.waitForFunction(()=>window.store.getState().status==='recording');
    await page.evaluate(()=>window.listeners['voco:toggle-dictation']({payload:null}));
    await page.waitForFunction(()=>window.store.getState().status==='idle');
    await page.evaluate(()=>{window.crashEntries=[{id:'44444444-4444-4444-4444-444444444444',text:'Synthetic words from before setup was finished.',createdAt:1790625600000}];});
    await openFromLauncher('onboarding');
    await reviewButton.focus();await page.keyboard.press('Enter');
    await reviewFocused();
    await escapeHides();
    await openFromLauncher('onboarding');
    await page.getByRole('button',{name:'Start test',exact:true}).click();
    await page.waitForFunction(()=>window.store.getState().status==='recording');
    assert.equal(await reviewButton.isDisabled(),true);
    expected.push('unfinished-setup-offers-review-only-while-it-holds-something');record(expected.at(-1));
    await page.goto(origin+'/app-microphone-check?scenario=config-error');
    await page.getByRole('heading',{name:'VOCO settings need attention',exact:true}).waitFor();
    await page.waitForFunction(()=>Boolean(window.listeners['voco:open-review']) &&
      window.calls.filter(call=>call[0]==='syncRuntimeStatus').at(-1)?.[1].configurationError===true);
    assert.equal(await page.evaluate(()=>window.store.getState().config),null);
    assert.equal(await page.evaluate(()=>window.nativeCommands.filter(call=>call.name==='list_crash_recovery').length),0);
    await noCapture();
    await page.evaluate(()=>{
      window.crashEntries=[{id:'22222222-2222-2222-2222-222222222222',text:'Synthetic crash text remains available without settings.',createdAt:1790625600000}];
      window.listeners['voco:open-review']({payload:{}});
    });
    await page.getByRole('textbox',{name:'Recovered transcript',exact:true}).waitFor();
    assert.equal(await page.getByRole('textbox',{name:'Recovered transcript',exact:true}).inputValue(),'Synthetic crash text remains available without settings.');
    assert.equal(await page.evaluate(()=>window.store.getState().surface),'review');
    assert.equal(await page.evaluate(()=>window.store.getState().config),null);
    assert.equal(await page.getByRole('heading',{name:'VOCO settings need attention',exact:true}).count(),0);
    await noCapture();
    const hidesBefore=await page.evaluate(()=>window.calls.filter(call=>call[0]==='hideStatusOverlay').length);
    await page.getByRole('button',{name:'Hide to tray',exact:true}).click();
    await page.waitForFunction(count=>window.store.getState().surface==='hidden'&&
      window.calls.filter(call=>call[0]==='hideStatusOverlay').length>count,hidesBefore);
    assert.equal(await page.getByRole('textbox',{name:'Recovered transcript',exact:true}).count(),0);
    assert.equal(await page.evaluate(()=>window.crashEntries.length),1);
    await noCapture();
    expected.push('malformed-settings-cannot-block-explicit-crash-review-or-hide');record(expected.at(-1));
    await save('CONSOLE.json', { consoleWarnings, note: 'All native and media boundaries are mocked; warnings are retained verbatim for review, not automatically classified as harmless.' });
    assert.deepEqual(results.slice(0,originalExpected.length).map(x=>x.case),originalExpected);
    assert.deepEqual(results.map(x=>x.case),expected);assert.deepEqual(errors,[]);assert.deepEqual(consoleWarnings,[]);
    await save('RESULTS.json',{passed:true,results,errors,consoleWarnings,mockedCapture:true,physicalMicrophone:false,scope:'Actual App setup, native start/stop binary ACK, recovery and Cancel with mocked native/media boundaries'});
    }
} catch(error) {
    await page?.screenshot({ path: path.join(out, 'failure.png') }).catch(() => {});
    await save('FAILURE.json',{error:String(error),stack:error.stack,results,errors,consoleWarnings,diagnostics:await page?.evaluate(()=>({text:document.body.innerText,calls:window.nativeCommands,state:window.store?.getState()})).catch(()=>null)});throw error;
} finally {await browser?.close();await server?.close();}
