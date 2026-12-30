// Run from the VOCO root. The only output is the synthetic renderer trace on stdout.
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const fixture = await import(pathToFileURL(resolve(process.cwd(), 'scripts/renderer-fixture.mjs')));
const tmp = await mkdtemp(resolve(tmpdir(), 'voco-shortcut-'));
const errors = [];
const trace = [];
let passed = false;
let browser, server, page, origin;
try {
    ({ browser, server, page, origin } = await fixture.openRenderer(errors));
    page.setDefaultTimeout(30000);
    await fixture.routeAppShell(page, await fixture.productionShell(tmp));
    await fixture.routeTauriModules(page, `export async function invoke(name) {
        if (name === 'native_capture_capabilities') return { enabled: false };
        if (name === 'get_crash_journal_epoch') return 1;
        if (name.endsWith('_crash_journal')) return;
        if (name === 'update_install_availability') return { available: false };
        if (name === 'update_install_status') return null;
        throw Error('Unexpected command ' + name);
    }`);
    await fixture.installRendererMocks(page);
    await page.addInitScript(() => {
        Object.assign(window.config, { onboardingCompleted: true, automaticUpdateChecks: false, hotkey: 'Super+X' });
        let revision = 1;
        window.nativeHandlers.saveConfigPatch = ([patch]) => {
            if (patch.hotkey === 'Alt+F4') throw Error('Alt+F4 is reserved.');
            window.config = { ...window.config, ...patch };
            return { revision: ++revision, config: { ...window.config } };
        };
    });

    const button = name => page.getByRole('button', { name, exact: true });
    const field = page.locator('.voco-preferences__shortcut-editor input');
    const hint = page.locator('#voco-hotkey-feedback');
    const details = page.locator('details').filter({ hasText: 'Shortcut help' });
    const focused = () => page.waitForFunction(() => document.activeElement.matches('.voco-preferences__shortcut-editor input'));
    const expectRoute = route => details.filter({ hasText: route === 'pending' ? 'has not been verified' : 'Synthetic ' + route }).waitFor({ state: 'attached' });
    async function route(next) {
        await page.evaluate(next => window.chooseRoute(next), next);
        await expectRoute(next);
    }
    async function start(initial) {
        await page.goto(origin + '/app-microphone-check');
        await page.waitForFunction(() => window.calls.some(([name, event]) => name === 'traceHotkeyEvent' && event === 'frontend_init_complete'));
        await page.evaluate(initial => {
            let current = initial;
            let pending;
            window.chooseRoute = next => {
                current = next;
                pending?.();
            };
            // Leave the real App poll and expiry timers intact. Only the native reply is controlled.
            window.nativeHandlers.getRuntimeDiagnostics = async () => {
                while (current === 'pending') await new Promise(resolve => { pending = resolve; });
                const desktop = current !== 'evdev';
                return {
                    sessionType: 'wayland',
                    typeSimulation: { available: true, missingCommands: [] },
                    clipboard: { available: true, missingCommands: [] },
                    ibusShortcut: { setupState: 'not-installed', available: false },
                    shortcut: {
                        hotkey: window.config.hotkey, route: desktop ? 'desktop-binding' : 'evdev',
                        state: current === 'unbound' ? 'unavailable' : 'available', detail: 'Synthetic ' + current,
                    },
                };
            };
            window.store.getState().setSurface('settings');
        }, initial);
        await button('Shortcut').click();
        await expectRoute(initial);
        await button('Change shortcut').click();
        await focused();
    }
    async function record(step) {
        const state = await page.evaluate(() => {
            const input = document.querySelector('.voco-preferences__shortcut-editor input');
            return {
                focus: document.activeElement.tagName,
                value: input?.value,
                invalid: input?.getAttribute('aria-invalid'),
                hint: document.querySelector('#voco-hotkey-feedback')?.textContent,
                summary: document.querySelector('.voco-preferences__shortcut-summary')?.innerText.replaceAll('\n', ' '),
                apply: [...document.querySelectorAll('button')].some(b => b.innerText === 'Apply shortcut' && !b.disabled),
                requests: window.calls.filter(([name, patch]) => name === 'saveConfigPatch' && patch.hotkey).map(([, patch]) => patch.hotkey),
                stored: window.store.getState().config.hotkey,
                surface: window.store.getState().surface,
            };
        });
        trace.push({ step, ...state });
        return state;
    }

    // Regression from f96254d1. Accepting an existing prompt must write exactly the typed draft.
    await start('pending');
    await page.keyboard.press('Escape');
    await field.fill('Ctrl+Alt+J');
    await button('Hide to tray').click();
    await button('Save and hide').waitFor();
    await route('bound');
    await record('desktop reported while confirmation open');
    await button('Save and hide').click();
    await page.waitForFunction(() => window.store.getState().surface === 'hidden');
    const hidden = await record('save and hide');
    assert.deepEqual(hidden.requests, ['Ctrl+Alt+J']);
    assert.equal(hidden.stored, 'Ctrl+Alt+J');

    // The active editor must survive both status values and expiration. Press keys on the page
    // so Playwright does not focus an input for us. An accepted patch says nothing about activation.
    await start('evdev');
    for (const next of ['bound', 'pending', 'unbound']) {
        await route(next);
        const state = await record('recording, ' + next);
        assert.equal(state.focus, 'INPUT');
        assert.equal(state.value, 'Press your shortcut…');
        assert.deepEqual(state.requests, []);
    }
    await page.keyboard.press('Control+Alt+k');
    await expectRoute('unbound');
    await page.locator('.voco-preferences__shortcut-summary').waitFor();
    await page.waitForFunction(() => document.activeElement.tagName === 'H2');
    const result = await record('accepted patch without a confirmed desktop binding');
    assert.deepEqual(result.requests, ['Ctrl+Alt+K']);
    assert.equal(result.stored, 'Ctrl+Alt+K');

    // A refusal waits while another shortcut is recorded, then returns on Escape.
    await start('evdev');
    await page.keyboard.press('Alt+F4');
    await hint.filter({ hasText: 'Alt+F4 is reserved.' }).waitFor();
    await record('refused');
    await button('Record keys').click();
    await focused();
    await page.keyboard.press('F8');
    await hint.filter({ hasText: 'Hold Ctrl, Alt or Super' }).waitFor();
    const retry = await record('bare key during retry');
    assert.equal(retry.invalid, 'false');
    assert.deepEqual(retry.requests, ['Alt+F4']);
    await page.keyboard.press('Escape');
    await hint.filter({ hasText: 'Alt+F4 is reserved.' }).waitFor();
    assert.equal((await record('cancel retry')).invalid, 'true');
    await field.fill('Ctrl+Alt+N');
    await record('corrected by typing, before save');
    await page.keyboard.press('Enter');
    await button('Change shortcut').waitFor();
    const corrected = await record('accepted after typing');
    assert.deepEqual(corrected.requests, ['Alt+F4', 'Ctrl+Alt+N']);
    assert.equal(corrected.stored, 'Ctrl+Alt+N');

    // Leaving the section cancels capture without losing a typed draft.
    await start('evdev');
    await page.keyboard.press('Escape');
    await field.fill('Alt+D');
    await button('Record keys').click();
    await focused();
    await record('recording over a draft');
    await button('Help').click();
    await field.waitFor({ state: 'detached' });
    await button('Shortcut').click();
    await field.waitFor();
    const back = await record('return from Help');
    assert.equal(back.value, 'Alt+D');
    assert.deepEqual(back.requests, []);
    // Observe what Apply does if it remains enabled while the draft itself is hidden.
    // This is an observation, not a requirement that Apply remain visible.
    await button('Record keys').click();
    await focused();
    await page.keyboard.press('F8');
    await hint.filter({ hasText: 'Hold Ctrl, Alt or Super' }).waitFor();
    if ((await record('retry over Alt+D after F8')).apply) {
        await button('Apply shortcut').click();
        await button('Change shortcut').waitFor();
        await record('applied while the recorder showed its prompt');
    }
    assert.deepEqual(errors, []);
    passed = true;
} finally {
    // A partial trace on failure lets the same probe show the earlier draft regression.
    if (browser) console.log(JSON.stringify({ browser: browser.version(), mockNative: true, passed, trace }, null, 2));
    await browser?.close();
    await server?.close();
    await rm(tmp, { recursive: true, force: true });
}
