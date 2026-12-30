// Reproduce the original failure on the full renderer, with controlled native timing.
// One run begins with evdev. The other has a desktop binding even before Settings.
import assert from 'node:assert/strict';
import {
    installRendererMocks, openRenderer, prepareEvidence, productionShell,
    routeAppShell, routeTauriModules,
} from '../../../scripts/renderer-fixture.mjs';

const route = process.argv[2] ?? 'desktop-binding';
assert.ok(['evdev', 'desktop-binding'].includes(route));
const { out, save } = await prepareEvidence(import.meta.url, [
    'src/App.tsx', 'src/components/ControlPanel.tsx', 'src/lib/shortcutPresentation.ts',
]);
const shell = await productionShell(out);
const errors = [];
const { server, browser, page, origin } = await openRenderer(errors);
try {
    page.setDefaultTimeout(25000);
    await routeTauriModules(page, `
        export async function invoke(name) {
            if (name === 'native_capture_capabilities') return { enabled: false };
            if (name === 'get_crash_journal_epoch') return 1;
            if (name.endsWith('_crash_journal')) return;
            if (name === 'update_install_availability') return { available: false };
            if (name === 'update_install_status') return null;
            throw new Error('Unexpected command: ' + name);
        }
    `);
    await routeAppShell(page, shell);
    await installRendererMocks(page);
    await page.addInitScript(initial => {
        Object.assign(window.config, {
            hotkey: 'Super+X', onboardingCompleted: true, automaticUpdateChecks: false,
        });
        window.nativeHandlers.saveConfigPatch = ([patch]) => {
            Object.assign(window.config, patch);
            return { revision: 3, config: window.config };
        };
        window.keyTargets = [];
        window.addEventListener('keydown', e => window.keyTargets.push([e.target.tagName, e.key]), true);
        window.nativeHandlers.getRuntimeDiagnostics = async () => {
            const mode = window.mode ?? initial;
            if (mode === 'stall') return new Promise(() => {});
            if (mode === 'defer') await new Promise(resolve => { window.release = resolve; });
            const route = mode === 'defer' ? 'desktop-binding' : mode;
            return {
                sessionType: 'wayland',
                typeSimulation: { available: true, missingCommands: [] },
                clipboard: { available: true, missingCommands: [] },
                ibusShortcut: { setupState: 'not-installed', available: false },
                shortcut: {
                    hotkey: window.config.hotkey, route, detail: 'fixture',
                    state: initial === 'evdev' && mode === 'defer' ? 'unavailable' : 'available',
                },
            };
        };
    }, route);
    await page.goto(origin + '/app-microphone-check');
    await page.waitForFunction(() => window.calls.some(([name, event]) =>
        name === 'traceHotkeyEvent' && event === 'frontend_init_complete'));
    const snapshots = [];
    const record = async test => {
        const row = await page.evaluate(test => ({
            test, focus: document.activeElement.tagName, events: window.keyTargets,
            value: document.querySelector('.voco-preferences__shortcut-editor input')?.value,
            saves: window.calls.filter(([name]) => name === 'saveConfigPatch'),
        }), test);
        snapshots.push(row);
        console.log(JSON.stringify(row));
        return row;
    };
    const click = name => page.getByRole('button', { name, exact: true }).click();
    await page.evaluate(() => {
        window.mode = 'defer';
        window.store.getState().setSurface('settings');
    });
    await click('Shortcut');
    await click('Change shortcut');
    await page.waitForFunction(() => document.activeElement.tagName === 'INPUT' && !!window.release);
    await record('opened');
    await page.evaluate(() => {
        window.mode = 'stall';
        window.release();
    });
    await page.waitForFunction(() =>
        document.querySelector('.voco-preferences__shortcut-summary')?.innerText.includes('desktop'));
    await record('reports-desktop');
    await page.locator('.voco-preferences__shortcut-editor input').waitFor();
    await record('expired');
    await page.keyboard.press('Control+Alt+k');
    const first = await record('typed');
    assert.equal(first.focus, 'BODY');
    assert.deepEqual(first.events, [['BODY', 'Control'], ['BODY', 'Alt'], ['BODY', 'k']]);
    assert.deepEqual(first.saves, []);
    await click('Record keys');
    await page.keyboard.press('Control+Alt+k');
    await page.waitForFunction(() => window.calls.some(([name]) => name === 'saveConfigPatch'));
    const retry = await record('retry');
    await save('recorder.json', snapshots);
    assert.deepEqual(retry.events.slice(-3), [['INPUT', 'Control'], ['INPUT', 'Alt'], ['INPUT', 'k']]);
    assert.deepEqual(retry.saves, [['saveConfigPatch', { hotkey: 'Ctrl+Alt+K' }]]);
    assert.deepEqual(errors, []);
} finally {
    await browser.close();
    await server.close();
}
