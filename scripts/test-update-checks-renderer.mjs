import assert from 'node:assert/strict';
import { prepareEvidence, productionShell, openRenderer, routeTauriModules, routeAppShell, installRendererMocks } from './renderer-fixture.mjs';
// The startup update check's off switch in the actual App. With "Only when I
// choose", VOCO asks GitHub nothing at startup or when the channel changes;
// turning automatic checks back on asks at once, and Check for updates always
// asks. The snap asks nothing: the Snap Store updates it. The switch for
// starting at login shows only where Rust says VOCO can, and saves only when
// used. Install update starts only from its button, and its window follows the
// stages Rust reports. Every native boundary is mocked; nothing leaves the test.
const { out, save } = await prepareEvidence(import.meta.url, [
    'src/App.tsx', 'src/lib/updates.ts', 'src/lib/updateCheckCoordinator.ts', 'src/components/ControlPanel.tsx',
    'src/lib/updateInstall.ts', 'src/components/UpdateInstall.tsx',
]);
const shell = await productionShell(out);
const results = [], errors = [], requests = [];
let releases = [], offline = false;
let server, browser, page, origin;
try {
    ({ server, browser, page, origin } = await openRenderer(errors));
    // Install update's commands are recorded in window.updateCalls; availability
    // follows window.updateAvailable.
    await routeTauriModules(page, 'export async function invoke(name, args) { if (name === "native_capture_capabilities") return {enabled:false}; if(name === "get_crash_journal_epoch") return 1; if(name.endsWith("_crash_journal")) return; if (name === "update_install_availability") return window.updateAvailable ? {available:true} : {available:false, reason:"The Snap Store keeps VOCO up to date."}; if (name === "update_install_status") return window.updateStatus ?? null; if (name === "install_update" || name === "cancel_update_install" || name === "dismiss_update_install") { (window.updateCalls ||= []).push([name, args ?? null]); if (name === "dismiss_update_install") window.updateStatus = null; return name === "cancel_update_install" ? true : undefined; } throw new Error("Unexpected native command: " + name); }');
    await routeAppShell(page, shell);
    await installRendererMocks(page);
    // Registered last, so it answers before the fixture's own GitHub route.
    await page.route('https://api.github.com/**', route => {
        requests.push(route.request().url());
        return offline ? route.abort('internetdisconnected') : route.fulfill({ json: releases });
    });
    await page.addInitScript(() => {
        window.config = { ...window.config, ...JSON.parse(new URLSearchParams(location.search).get('config') || '{}') };
        if (new URLSearchParams(location.search).get('store') === '1') window.nativeHandlers.storeUpdates = () => true;
        window.updateAvailable = new URLSearchParams(location.search).get('install') === '1';
        // Rust says whether this VOCO can start at login: a package or the snap.
        if (new URLSearchParams(location.search).get('login') === '1') window.nativeHandlers.loginStartAvailable = () => true;
        window.nativeHandlers.saveConfigPatch = ([patch]) => {
            // A refused save rejects with Rust's reason and changes nothing.
            if (window.refuseSave) throw window.refuseSave;
            window.config = { ...window.config, ...patch };
            return { revision: 3, config: window.config };
        };
    });
    const load = async (config, store = false, install = false, login = false) => {
        await page.goto(origin + '/app-microphone-check?' + (store ? 'store=1&' : '') + (install ? 'install=1&' : '') + (login ? 'login=1&' : '') + 'config=' + encodeURIComponent(JSON.stringify(config)));
        await page.waitForFunction(() => window.calls.some(([name, event]) => name === 'traceHotkeyEvent' && event === 'frontend_init_complete'));
    };
    const patch = config => page.evaluate(config => {
        const { config: current, setConfig } = window.store.getState();
        setConfig({ ...current, ...config });
    }, config);
    // Long enough for a check the App would make on its own.
    const settle = () => page.waitForTimeout(1500);

    await load({ onboardingCompleted: true, automaticUpdateChecks: false, updateChannel: 'stable' });
    await settle();
    assert.deepEqual(requests, [], 'No request at startup with "Only when I choose"');
    await patch({ updateChannel: 'beta' });
    await settle();
    assert.deepEqual(requests, [], 'No request when the channel changes with "Only when I choose"');
    results.push({ case: 'only-when-i-choose-asks-nothing', passed: true });

    await patch({ automaticUpdateChecks: true });
    await settle();
    assert.equal(requests.length, 1, 'Turning automatic checks back on asks once');
    results.push({ case: 'turning-automatic-checks-on-asks-once', passed: true, requests: requests.length });

    // Startup asks once, even with nothing cached.
    await load({ onboardingCompleted: true, automaticUpdateChecks: true, updateChannel: 'stable' });
    await settle();
    assert.equal(requests.length, 2, 'The default asks once at startup');
    results.push({ case: 'when-voco-starts-asks-at-startup', passed: true, requests: requests.length });

    // The snap: automatic checks on, yet it asks nothing, and Updates shows no controls.
    const asked = requests.length;
    await load({ onboardingCompleted: true, automaticUpdateChecks: true, updateChannel: 'stable' }, true);
    await settle();
    assert.equal(requests.length, asked, 'The snap never asks GitHub');
    await page.evaluate(() => window.store.getState().setSurface('settings'));
    await page.getByRole('button', { name: 'Updates', exact: true }).click();
    await page.getByText('The Snap Store keeps VOCO up to date.').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Check for updates' }).count(), 0, 'No check button in the snap');
    assert.equal(await page.getByText('Update settings').count(), 0, 'No update settings in the snap');
    results.push({ case: 'the-snap-asks-nothing-and-shows-no-update-controls', passed: true, requests: requests.length });

    // The snap's shortcut lives in GNOME's keyboard shortcuts, and Settings
    // changes it: Change shortcut, then the keys. The save moves GNOME's
    // shortcut first, with no GNOME dialog, and GNOME refusing the keys
    // refuses the save.
    await load({ onboardingCompleted: true, automaticUpdateChecks: true, hotkey: 'Super+X' }, true);
    await page.evaluate(() => {
        window.portal = { applies: true, typingAllowed: true, panelAttached: false, panelHoldsShortcut: false, shortcutAvailable: true, shortcutBound: true };
        window.nativeHandlers.getPortalSetupStatus = () => ({ ...window.portal });
        window.hotkeysSaved = [];
        window.nativeHandlers.saveConfigPatch = ([patch]) => {
            if (patch.hotkey) {
                window.hotkeysSaved.push(patch.hotkey);
                if (patch.hotkey === 'Alt+F4') throw new Error('Alt+F4 is already GNOME\'s close shortcut. Choose another shortcut, or free Alt+F4 in GNOME Settings, under Keyboard.');
            }
            const config = { ...window.store.getState().config, ...patch };
            return { revision: 10 + window.hotkeysSaved.length, config };
        };
        window.store.getState().setSurface('settings');
    });
    await page.getByRole('button', { name: 'Shortcut', exact: true }).click();
    const shortcutPage = page.locator('.voco-preferences__page');
    await shortcutPage.getByText('starts and stops dictation.', { exact: false }).waitFor();
    assert.equal(await shortcutPage.getByText('open GNOME Settings', { exact: false }).count(), 0, 'Settings sends nobody to GNOME Settings');
    assert.equal(await shortcutPage.locator('.voco-preferences__shortcut-summary kbd').innerText(), 'Super+X');
    await shortcutPage.getByText('GNOME keeps this shortcut for VOCO', { exact: false }).waitFor();
    // Two steps: Change shortcut, then the keys. No Record, Apply or GNOME dialog.
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).click();
    const shortcutField = shortcutPage.getByLabel('Start and stop dictation', { exact: true });
    await shortcutPage.getByText('Press a modifier and key. Escape cancels.', { exact: true }).waitFor();
    assert.equal(await shortcutField.inputValue(), 'Press your shortcut…');
    assert.equal(await shortcutField.evaluate(el => document.activeElement === el), true);
    await page.screenshot({ path: out + '/snap-shortcut-recording.png' });
    await shortcutField.press('Control+Alt+k');
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).waitFor();
    assert.equal(await shortcutPage.locator('.voco-preferences__shortcut-summary kbd').innerText(), 'Ctrl+Alt+K');
    assert.equal(await shortcutPage.locator('.voco-portal-setup strong').last().textContent(), 'Ctrl+Alt+K');
    assert.equal(await shortcutPage.getByText('GNOME’s dialog', { exact: false }).count(), 0, 'GNOME asks nobody');
    // Again, and a third time: each change is the same two steps.
    for (const [keys, label] of [['Alt+Shift+d', 'Alt+Shift+D'], ['Control+Alt+k', 'Ctrl+Alt+K'], ['Alt+s', 'Alt+S']]) {
        await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).click();
        await shortcutField.press(keys);
        await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).waitFor();
        assert.equal(await shortcutPage.locator('.voco-preferences__shortcut-summary kbd').innerText(), label);
    }
    assert.deepEqual(await page.evaluate(() => window.hotkeysSaved), ['Ctrl+Alt+K', 'Alt+Shift+D', 'Ctrl+Alt+K', 'Alt+S']);
    await page.screenshot({ path: out + '/snap-shortcut-changed.png' });
    // Keys something else in GNOME uses: Settings says what, keeps the earlier
    // shortcut and stays in the editor, where other keys can be recorded.
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).click();
    await shortcutField.press('Alt+F4');
    await shortcutPage.getByText('Alt+F4 is already GNOME\'s close shortcut.', { exact: false }).waitFor();
    assert.equal(await page.evaluate(() => window.store.getState().config.hotkey), 'Alt+S');
    assert.equal(await shortcutField.inputValue(), 'Alt+F4');
    await page.screenshot({ path: out + '/snap-shortcut-taken.png' });
    await shortcutPage.getByRole('button', { name: 'Record keys', exact: true }).click();
    await shortcutField.press('Meta+x');
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).waitFor();
    assert.equal(await shortcutPage.locator('.voco-preferences__shortcut-summary kbd').innerText(), 'Super+X');
    // Escape leaves recording for the field, where a shortcut can be typed
    // and applied; Cancel closes the editor with nothing changed.
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).click();
    await shortcutField.press('Escape');
    assert.equal(await shortcutField.inputValue(), 'Super+X');
    await shortcutField.fill('Ctrl+Alt+J');
    await shortcutPage.getByRole('button', { name: 'Apply shortcut', exact: true }).click();
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).waitFor();
    assert.equal(await shortcutPage.locator('.voco-preferences__shortcut-summary kbd').innerText(), 'Ctrl+Alt+J');
    await shortcutPage.getByRole('button', { name: 'Change shortcut', exact: true }).click();
    await shortcutPage.getByRole('button', { name: 'Cancel', exact: true }).click();
    assert.equal(await page.evaluate(() => window.hotkeysSaved.length), 7);
    results.push({ case: 'the-snap-changes-its-shortcut-in-two-steps', passed: true });

    // Removed in GNOME Settings, VOCO's shortcut reaches nothing: Settings
    // says so and adds it again from one button, with no dialog.
    await load({ onboardingCompleted: true, automaticUpdateChecks: true, hotkey: 'Super+X' }, true);
    await page.evaluate(() => {
        window.portal = { applies: true, typingAllowed: true, panelAttached: false, panelHoldsShortcut: false, shortcutAvailable: true, shortcutBound: false };
        window.nativeHandlers.getPortalSetupStatus = () => ({ ...window.portal });
        window.nativeHandlers.holdGnomeShortcut = () => { window.portal.shortcutBound = true; return { ...window.portal }; };
        window.store.getState().setSurface('settings');
    });
    await page.getByRole('button', { name: 'Shortcut', exact: true }).click();
    await shortcutPage.getByText('isn’t in GNOME’s keyboard shortcuts, so it doesn’t reach VOCO.', { exact: false }).waitFor();
    assert.equal(await page.evaluate(() => window.calls.filter(([name]) => name === 'holdGnomeShortcut').length), 0, 'Settings adds nothing unasked');
    await page.screenshot({ path: out + '/snap-shortcut-missing.png' });
    await shortcutPage.getByRole('button', { name: 'Add Super+X', exact: true }).click();
    await shortcutPage.getByText('starts and stops dictation.', { exact: false }).waitFor();
    await shortcutPage.getByText('GNOME keeps this shortcut for VOCO', { exact: false }).waitFor();
    results.push({ case: 'settings-adds-a-removed-shortcut-from-one-button', passed: true });

    // What the desktop check says about the shortcut's route, as each case sets
    // it: 'hold' keeps every check waiting until the route changes, and any
    // other route answers every check at once, so no answer the App has
    // already stopped waiting for can leave the case without one. The page's Shortcut help names the route VOCO last
    // heard, so a case waits for what VOCO knows, never for a time.
    const settingsWithRoute = async route => {
        await load({ onboardingCompleted: true, automaticUpdateChecks: false, hotkey: 'Super+X' });
        await page.evaluate(route => {
            window.route = route;
            window.nativeHandlers.getRuntimeDiagnostics = async () => {
                while (window.route === 'hold') await new Promise(resolve => { setTimeout(resolve, 20); });
                return {
                    sessionType: 'wayland',
                    typeSimulation: { available: true, missingCommands: [] },
                    clipboard: { available: true, missingCommands: [] },
                    ibusShortcut: { setupState: 'not-installed', available: false },
                    shortcut: { hotkey: window.config.hotkey, route: window.route, detail: `The route is ${window.route}.`, state: 'available' },
                };
            };
            window.store.getState().setSurface('settings');
        }, route);
        await page.getByRole('button', { name: 'Shortcut', exact: true }).click();
        await routeKnown(route);
    };
    const shortcutHelp = page.locator('.voco-preferences__disclosure').filter({ hasText: 'Shortcut help' });
    const routeKnown = route => shortcutHelp.filter({ hasText: route === 'hold' ? 'has not been verified' : `The route is ${route}.` }).waitFor({ state: 'attached' });
    const setRoute = async route => {
        await page.evaluate(route => { window.route = route; }, route);
        await routeKnown(route);
    };
    const recordingField = page.locator('.voco-preferences__shortcut-editor input');
    const recordingHelp = page.locator('#voco-hotkey-feedback');
    const fieldFocused = () => recordingField.evaluate(el => document.activeElement === el);
    const keysSaved = () => page.evaluate(() => window.calls.filter(([name, patch]) => name === 'saveConfigPatch' && patch.hotkey).map(([, patch]) => patch.hotkey));
    const button = name => page.getByRole('button', { name, exact: true });

    // VOCO can learn while the editor is open that only the desktop's own
    // binding reaches it, and then hear nothing (issue 467, Cinnamon Wayland).
    // The field stays, with the keyboard in it, whatever VOCO last knew.
    for (const first of ['evdev', 'hold']) {
        await settingsWithRoute(first);
        await button('Change shortcut').click();
        for (const route of ['desktop-binding', 'hold', 'desktop-binding']) {
            await setRoute(route);
            assert.equal(await recordingField.inputValue(), 'Press your shortcut…', route);
            assert.equal(await fieldFocused(), true, `The keyboard stays in the field: ${route}`);
        }
        await page.screenshot({ path: out + `/shortcut-recording-desktop-binding-${first}.png` });
        await page.keyboard.press('Control+Alt+k');
        // Saved, the page says whose shortcut it is, and the keyboard is on it.
        await page.locator('.voco-preferences__shortcut-summary').filter({ hasText: 'desktop' }).waitFor();
        assert.deepEqual(await keysSaved(), ['Ctrl+Alt+K'], 'The keys pressed are saved once');
        await page.waitForFunction(() => document.activeElement.tagName === 'H2');
        results.push({ case: `the-desktops-binding-leaves-a-recording-alone-${first}`, passed: true });
    }

    // A typed shortcut that isn't saved yet outlives the same news, whether
    // the person hides VOCO, keeps editing, applies it or cancels.
    for (const choice of ['Save and hide', 'Keep editing', 'Apply shortcut', 'Cancel']) {
        await settingsWithRoute('hold');
        await button('Change shortcut').click();
        await recordingField.press('Escape');
        await recordingField.fill('Ctrl+Alt+J');
        const hides = choice === 'Save and hide' || choice === 'Keep editing';
        if (hides) {
            await button('Hide to tray').click();
            await button('Save and hide').waitFor();
        }
        await setRoute('desktop-binding');
        assert.equal(await recordingField.inputValue(), 'Ctrl+Alt+J', choice);
        await button(choice).click();
        if (choice === 'Save and hide') {
            await page.waitForFunction(() => window.store.getState().surface === 'hidden');
        } else if (choice === 'Keep editing') {
            await page.waitForFunction(() => document.activeElement.matches('.voco-preferences__shortcut-editor input'));
            assert.equal(await recordingField.inputValue(), 'Ctrl+Alt+J');
            await recordingField.press('Enter');
        }
        if (choice !== 'Save and hide') await page.locator('.voco-preferences__shortcut-summary').waitFor();
        assert.deepEqual(await keysSaved(), choice === 'Cancel' ? [] : ['Ctrl+Alt+J'], choice);
        assert.equal(await page.getByText('Unsaved shortcut', { exact: false }).count(), 0);
        results.push({ case: `an-unsaved-shortcut-outlives-the-desktops-binding-${choice.toLowerCase().replaceAll(' ', '-')}`, passed: true });
    }

    // It also keeps VOCO's window from hiding when the shortcut is pressed, so nothing starts. On Wayland
    // another window may cover the question VOCO asks there, so a notification says why.
    await settingsWithRoute('evdev');
    await button('Change shortcut').click();
    await recordingField.press('Escape');
    await recordingField.fill('Ctrl+Alt+J');
    await page.waitForTimeout(400);
    await page.evaluate(() => window.listeners['voco:toggle-dictation']({ payload: null }));
    await button('Save and hide').waitFor();
    await page.waitForFunction(() => window.calls.some(([name, title]) => name === 'showNotification' && title === 'Unsaved shortcut'));
    assert.equal(await page.evaluate(() => window.store.getState().surface), 'settings');
    await button('Discard and hide').click();
    await page.waitForFunction(() => window.store.getState().surface === 'hidden');
    results.push({ case: 'a-press-that-an-unsaved-shortcut-holds-up-is-answered', passed: true });

    // Leaving the page ends a recording, and what was typed before it stays.
    await settingsWithRoute('evdev');
    await button('Change shortcut').click();
    await recordingField.press('Escape');
    await recordingField.fill('Ctrl+Alt+J');
    await button('Record keys').click();
    assert.equal(await recordingField.inputValue(), 'Press your shortcut…');
    await page.evaluate(() => window.store.getState().setSurface('popover'));
    await recordingField.waitFor({ state: 'detached' });
    await page.evaluate(() => window.store.getState().setSurface('settings'));
    await button('Shortcut').click();
    assert.equal(await recordingField.inputValue(), 'Ctrl+Alt+J', 'Not still recording, and not lost');
    assert.deepEqual(await keysSaved(), []);
    results.push({ case: 'leaving-the-page-ends-a-recording-and-keeps-the-draft', passed: true });

    // A key VOCO can't use alone says what is missing, and saves nothing. So
    // does one pressed after a refused shortcut, whose reason waits.
    await settingsWithRoute('evdev');
    await page.evaluate(() => {
        window.nativeHandlers.saveConfigPatch = ([patch]) => {
            if (patch.hotkey === 'Alt+F4') throw new Error('Alt+F4 closes windows.');
            window.config = { ...window.config, ...patch };
            return { revision: 3, config: window.config };
        };
    });
    await button('Change shortcut').click();
    const needs = 'Hold Ctrl, Alt or Super and press that key. Escape cancels.';
    await page.keyboard.press('Control');
    assert.equal(await recordingHelp.innerText(), 'Press a modifier and key. Escape cancels.', 'A modifier alone is half a shortcut');
    for (const key of ['F8', 'x']) {
        await page.keyboard.press(key);
        await recordingHelp.filter({ hasText: needs }).waitFor();
    }
    assert.equal(await recordingField.inputValue(), 'Press your shortcut…');
    assert.deepEqual(await keysSaved(), []);
    await page.keyboard.press('Alt+F4');
    await recordingHelp.filter({ hasText: 'Alt+F4 closes windows.' }).waitFor();
    await button('Record keys').click();
    await recordingHelp.filter({ hasText: 'Press a modifier and key. Escape cancels.' }).waitFor();
    assert.equal(await recordingField.getAttribute('aria-invalid'), 'false');
    await page.keyboard.press('F8');
    await recordingHelp.filter({ hasText: needs }).waitFor();
    await page.keyboard.press('Escape');
    await recordingHelp.filter({ hasText: 'Alt+F4 closes windows.' }).waitFor();
    assert.equal(await recordingField.getAttribute('aria-invalid'), 'true');
    await button('Record keys').click();
    await page.keyboard.press('Control+F8');
    await button('Change shortcut').waitFor();
    assert.deepEqual(await keysSaved(), ['Alt+F4', 'Ctrl+F8']);
    results.push({ case: 'a-key-alone-says-it-needs-a-modifier', passed: true });

    // A recording covers the typed draft, so nothing can apply that draft
    // unseen: Apply does nothing until the recording has ended.
    await button('Change shortcut').click();
    await page.keyboard.press('Escape');
    await recordingField.fill('Alt+F4');
    await page.keyboard.press('Enter');
    await recordingHelp.filter({ hasText: 'Alt+F4 closes windows.' }).waitFor();
    await recordingField.fill('Alt+D');
    assert.equal(await recordingField.getAttribute('aria-invalid'), 'false', 'A changed draft is not the refused one');
    assert.equal(await recordingHelp.filter({ hasText: 'Alt+F4' }).count(), 0);
    await button('Record keys').click();
    await page.keyboard.press('F8');
    await recordingHelp.filter({ hasText: needs }).waitFor();
    assert.equal(await button('Apply shortcut').isDisabled(), true);
    const apply = await button('Apply shortcut').boundingBox();
    await page.mouse.click(apply.x + apply.width / 2, apply.y + apply.height / 2);
    assert.deepEqual(await keysSaved(), ['Alt+F4', 'Ctrl+F8', 'Alt+F4'], 'A covered draft is never saved');
    await page.keyboard.press('Escape');
    assert.equal(await recordingField.inputValue(), 'Alt+D');
    await button('Apply shortcut').click();
    await button('Change shortcut').waitFor();
    assert.deepEqual(await keysSaved(), ['Alt+F4', 'Ctrl+F8', 'Alt+F4', 'Alt+D']);
    results.push({ case: 'a-recording-never-applies-the-draft-it-covers', passed: true });

    // A refused shortcut that the person gives up leaves nothing saying that
    // it couldn't be saved: not on this page, on another or in the popover.
    const saveError = page.locator('.voco-panel__error');
    const refused = saveError.filter({ hasText: 'Failed to save settings: Alt+F4 closes windows.' });
    await button('Change shortcut').click();
    await page.keyboard.press('Alt+F4');
    await refused.waitFor();
    await button('Cancel').click();
    await button('Change shortcut').waitFor();
    assert.equal(await saveError.count(), 0, 'Cancel gives the refused shortcut up');
    assert.equal(await page.locator('.voco-preferences__feedback').count(), 0);
    await button('Change shortcut').click();
    await page.keyboard.press('Alt+F4');
    await refused.waitFor();
    await button('My words').click();
    await page.getByRole('heading', { name: 'My words', exact: true }).waitFor();
    assert.equal(await saveError.count(), 0, 'Another page has its own errors');
    // The refused keys are still in the field, with their reason under it.
    await button('Shortcut').click();
    await page.locator('#voco-hotkey-feedback').filter({ hasText: 'Alt+F4 closes windows.' }).waitFor();
    await button('Record keys').click();
    await page.keyboard.press('Alt+F4');
    await refused.waitFor();
    await button('Hide to tray').click();
    await button('Discard and hide').click();
    await page.waitForFunction(() => window.store.getState().surface === 'hidden');
    await page.evaluate(() => window.store.getState().setSurface('popover'));
    await button('Help').waitFor();
    assert.equal(await saveError.count(), 0, 'The popover opens without it');
    results.push({ case: 'a-refused-save-goes-with-what-was-given-up', passed: true });

    // Where only the desktop's own binding reaches VOCO, the saved Super+X does
    // nothing: Help, the notice after Hide to tray and setup's last screen say
    // to press the key the person binds, as Settings and the popover do.
    const boundKey = 'press the key you bind to voco --toggle.';
    const notices = () => page.evaluate(() => window.calls.filter(([name, summary]) => name === 'showNotification' && summary === 'Ready to try dictation').map(([, , body]) => body));
    const howToDictate = page.locator('details').filter({ hasText: 'How to dictate' }).locator('p').first();
    for (const [route, keys] of [['desktop-binding', boundKey], ['evdev', 'press Super+X.']]) {
        await settingsWithRoute(route);
        await button('Help').click();
        assert.ok((await howToDictate.textContent()).startsWith(`Click where you want your words and ${keys}`), await howToDictate.textContent());
        await page.evaluate(() => window.store.getState().setSurface('popover'));
        await button('Hide to tray').click();
        await page.waitForFunction(() => window.calls.some(([name]) => name === 'showNotification'));
        assert.deepEqual(await notices(), [`Click where you want the text, then ${keys} VOCO's bars move once it is listening.`]);
        await load({ onboardingCompleted: false, automaticUpdateChecks: false, hotkey: 'Super+X' });
        await page.evaluate(route => {
            const input = { available: true, detail: 'ready' };
            window.nativeHandlers.getDesktopInputStatus = () => input;
            window.nativeHandlers.getRuntimeDiagnostics = () => ({
                sessionType: 'wayland', desktopInput: input,
                typeSimulation: { available: true, missingCommands: [] }, clipboard: { available: true, missingCommands: [] },
                ibusShortcut: { setupState: 'not-installed', available: false },
                shortcut: { hotkey: 'Super+X', route, detail: 'Fixture', state: 'available' },
            });
            const { setSurface, confirmOnboardingSpelling, confirmOnboardingWords } = window.store.getState();
            setSurface('onboarding');
            confirmOnboardingSpelling();
            window.store.setState({ onboardingTestPassed: true });
            confirmOnboardingWords(true);
        }, route);
        const lastScreen = page.locator('.voco-setup__handoff');
        await lastScreen.filter({ hasText: `Choose Done, click where you want the text and ${keys} Press again to finish.` }).waitFor();
        if (route === 'desktop-binding') assert.equal(await lastScreen.getByText('Super', { exact: false }).count(), 0);
        await page.screenshot({ path: out + `/setup-last-screen-${route}.png` });
    }
    results.push({ case: 'the-desktops-binding-is-never-called-by-the-saved-keys', passed: true });

    // A fresh package install on Debian or Fedora GNOME: no tray, and Super+X
    // waits for the sign-in that loads the panel. Nothing sends the person to
    // a tray, Hide to tray calls nothing ready, and the notice still comes
    // once Super+X works.
    await load({ onboardingCompleted: true, automaticUpdateChecks: false, hotkey: 'Super+X' });
    await page.evaluate(() => {
        window.works = false;
        window.nativeHandlers.getRuntimeDiagnostics = () => ({
            sessionType: 'wayland',
            typeSimulation: { available: true, missingCommands: [] }, clipboard: { available: true, missingCommands: [] },
            ibusShortcut: { setupState: 'not-installed', available: false },
            desktopInput: window.works ? { available: true, detail: 'ready' }
                : { available: true, detail: "Super+X doesn't reach VOCO yet. Sign out and back in.", setupArea: 'panel', shortcutWaitsFor: 'login' },
            shortcut: { hotkey: 'Super+X', detail: 'Fixture', trayStart: false,
                ...(window.works ? { route: 'gnome-panel', state: 'available' } : { route: null, state: 'unavailable' }) },
        });
        window.store.getState().setSurface('popover');
    });
    await page.getByText('Check shortcut setup in Help.', { exact: true }).waitFor();
    await button('Hide to tray').click();
    await page.waitForFunction(() => window.store.getState().surface === 'hidden');
    await page.evaluate(() => window.store.getState().setSurface('settings'));
    await button('Shortcut').click();
    assert.equal(await recordingHelp.innerText(), 'Shortcut configured: Super+X. Shortcut help says how to start dictation.');
    await page.getByText('Shortcut help', { exact: true }).click();
    await page.screenshot({ path: out + '/shortcut-without-a-tray.png' });
    await button('Help').click();
    const notWorking = page.locator('details').filter({ hasText: 'My shortcut is not working' });
    assert.ok((await notWorking.textContent()).includes("Sign out and back in. Until then, you can assign the command voco --toggle"), await notWorking.textContent());
    assert.equal(await page.locator('.voco-preferences__page').getByText(/from the tray|tray menu/).count(), 0);
    await page.evaluate(() => { window.works = true; window.store.getState().setSurface('popover'); });
    await page.getByText('Click where you want the text, then use your shortcut.', { exact: true }).waitFor();
    await button('Hide to tray').click();
    await page.waitForFunction(() => window.calls.some(([name]) => name === 'showNotification'));
    assert.deepEqual(await notices(), ["Click where you want the text, then press Super+X. VOCO's bars move once it is listening."]);
    results.push({ case: 'nothing-sends-the-person-to-a-missing-tray', passed: true });

    // The same desktop, its panel now attached. Opening a window or saving a
    // shortcut asks Rust again, and until it answers VOCO still knows there
    // is no tray, and calls nothing ready that it hasn't just checked.
    await load({ onboardingCompleted: true, automaticUpdateChecks: false, hotkey: 'Super+X' });
    await page.evaluate(() => {
        window.answers = true;
        window.nativeHandlers.getRuntimeDiagnostics = async () => {
            while (!window.answers) await new Promise(resolve => { setTimeout(resolve, 20); });
            return {
                sessionType: 'wayland',
                typeSimulation: { available: true, missingCommands: [] }, clipboard: { available: true, missingCommands: [] },
                ibusShortcut: { setupState: 'not-installed', available: false }, desktopInput: { available: true, detail: 'ready' },
                shortcut: { hotkey: 'Super+X', detail: 'Fixture', trayStart: false, route: 'gnome-panel', state: 'available' },
            };
        };
        window.store.getState().setSurface('popover');
    });
    await page.getByText('Click where you want the text, then use your shortcut.', { exact: true }).waitFor();
    await page.evaluate(() => { window.answers = false; window.store.getState().setSurface('settings'); });
    await button('Shortcut').click();
    await shortcutHelp.filter({ hasText: 'has not been verified' }).waitFor({ state: 'attached' });
    assert.equal(await recordingHelp.innerText(), 'Shortcut configured: Super+X. Shortcut help says how to start dictation.');
    assert.equal(await page.locator('.voco-preferences__page').getByText(/from the tray|tray menu/).count(), 0);
    await page.evaluate(() => window.store.getState().setSurface('popover'));
    await button('Hide to tray').click();
    await page.waitForFunction(() => window.store.getState().surface === 'hidden');
    await page.evaluate(() => { window.answers = true; window.store.getState().setSurface('popover'); });
    await page.getByText('Click where you want the text, then use your shortcut.', { exact: true }).waitFor();
    await button('Hide to tray').click();
    await page.waitForFunction(() => window.calls.some(([name]) => name === 'showNotification'));
    assert.deepEqual(await notices(), ["Click where you want the text, then press Super+X. VOCO's bars move once it is listening."]);
    results.push({ case: 'a-missing-tray-stays-missing-while-voco-asks-again', passed: true });

    // Start at login: a switch in Settings where Rust says VOCO can, saved by
    // its own patch. A refused save puts the saved setting back and says why.
    const patches = () => page.evaluate(() => window.calls.filter(([name]) => name === 'saveConfigPatch').map(([, patch]) => patch));
    const loginSwitch = page.getByRole('switch', { name: 'Start VOCO when you sign in' });
    await load({ onboardingCompleted: true, startAtLogin: true });
    await page.evaluate(() => window.store.getState().setSurface('settings'));
    await page.getByRole('heading', { name: 'Settings', exact: true }).waitFor();
    assert.equal(await loginSwitch.count(), 0, 'A source build has no switch');
    results.push({ case: 'login-start-hidden-where-unavailable', passed: true });

    // Help's Report a problem opens VOCO's bug form through Rust, which
    // builds the address; the window passes nothing.
    await page.getByRole('button', { name: 'Help', exact: true }).click();
    await page.getByRole('button', { name: 'Report a problem', exact: true }).click();
    assert.deepEqual(await page.evaluate(() => window.calls.filter(([name]) => name === 'openProblemReport')), [['openProblemReport']]);
    assert.equal(await page.evaluate(() => window.calls.some(([name]) => name === 'openExternalUrl')), false);
    results.push({ case: 'help-reports-a-problem-through-rust', passed: true });

    // A page the browser can't be opened for, as without xdg-open, is said
    // where the button is, with its address: such a button did nothing.
    const refuseBrowser = () => page.evaluate(() => {
        window.nativeHandlers.openExternalUrl = ([url]) => { throw `VOCO couldn't open this page in your browser: ${url}`; };
        window.nativeHandlers.getPanelSetupStatus = () => ({ status: 'missing', canEnable: false, detail: 'Install the VOCO panel.', url: 'https://panel.example/' });
    });
    const guide = 'https://github.com/sergiopesch/voco/blob/master/docs/platform/README.md#wayland-paste-keys';
    const notOpened = url => page.getByText(`VOCO couldn't open this page in your browser: ${url}`, { exact: true });
    const selectable = text => text.evaluate(element => getComputedStyle(element).userSelect);
    // An unsaved shortcut has its reminder in the line that says it.
    const unsaved = page.getByText('Unsaved shortcut — apply or cancel it.', { exact: true });
    const draftShortcut = async () => {
        await button('Shortcut').click();
        await button('Change shortcut').click();
        await recordingField.press('Escape');
        await recordingField.fill('Ctrl+Alt+J');
        await unsaved.waitFor();
    };
    await refuseBrowser();
    await page.setViewportSize({ width: 760, height: 560 }); // VOCO's smallest window.
    await page.getByText('My words are not appearing', { exact: true }).click();
    // On a slow computer a frame can come before React has the line on the page.
    await page.evaluate(() => {
        const nextFrame = window.requestAnimationFrame;
        let drawing = false;
        window.requestAnimationFrame = draw => {
            if (drawing) return nextFrame(draw);
            drawing = true;
            try { draw(performance.now()); } finally { drawing = false; }
            return 0;
        };
    });
    // Help is longer than VOCO's window: the line comes into sight by itself,
    // also when the same page can't be opened a second time.
    for (let click = 0; click < 2; click++) {
        await page.locator('.voco-preferences__content').evaluate(content => { content.scrollTop = 0; });
        await page.getByRole('button', { name: 'Open setup instructions', exact: true }).click();
        await notOpened(guide).waitFor();
        await page.waitForFunction(() => {
            const line = document.querySelector('.voco-preferences__feedback').getBoundingClientRect();
            const { top, bottom } = document.querySelector('.voco-preferences__content').getBoundingClientRect();
            return line.top >= top && line.bottom <= bottom + 1;
        });
    }
    assert.equal(await selectable(notOpened(guide)), 'text', 'The address can be copied');
    await page.getByRole('button', { name: 'Updates', exact: true }).click();
    assert.equal(await notOpened(guide).count(), 0, 'It goes with its page');
    // Someone whose shortcut doesn't work may well have an unsaved one.
    await draftShortcut();
    await button('Help').click();
    await page.getByText('My words are not appearing', { exact: true }).click();
    await button('Open setup instructions').click();
    await notOpened(guide).waitFor();
    await page.evaluate(() => { window.nativeHandlers.openProblemReport = () => { throw "VOCO couldn't open the form in your browser."; }; });
    await button('Report a problem').click();
    await page.getByText("VOCO couldn't open the form in your browser.", { exact: true }).waitFor();
    await button('Updates').click();
    await unsaved.waitFor();
    await page.getByRole('button', { name: 'Help', exact: true }).click();
    await page.getByRole('button', { name: 'Get the VOCO panel', exact: true }).click();
    await notOpened('https://panel.example/').waitFor();
    await page.evaluate(() => { window.nativeHandlers.openExternalUrl = () => undefined; });
    await page.getByRole('button', { name: 'Get the VOCO panel', exact: true }).click();
    await notOpened('https://panel.example/').waitFor({ state: 'detached' });
    await load({ onboardingCompleted: false });
    await refuseBrowser();
    await page.evaluate(() => {
        window.nativeHandlers.getDesktopInputStatus = () => ({ available: false, detail: 'VOCO needs ydotool.' });
        window.store.getState().setSurface('onboarding');
        // Setup checks the desktop once its voice test has passed.
        window.store.getState().setOnboardingTestPassed(true);
    });
    await page.getByRole('button', { name: 'Open setup instructions', exact: true }).click();
    await notOpened(guide).waitFor();
    assert.equal(await selectable(notOpened(guide)), 'text', 'The address can be copied');
    await page.waitForTimeout(400); // Let the page's entrance settle.
    await page.screenshot({ path: out + '/setup-browser-not-opened.png' });
    await page.setViewportSize({ width: 1100, height: 800 });
    results.push({ case: 'a-page-the-browser-cant-be-opened-for-is-said', passed: true });

    await load({ onboardingCompleted: true, startAtLogin: true }, false, false, true);
    await page.evaluate(() => window.store.getState().setSurface('settings'));
    await loginSwitch.waitFor();
    assert.equal(await loginSwitch.isChecked(), true, 'On until the user turns it off');
    await page.getByText('VOCO starts without opening a window, ready for your shortcut.').waitFor();
    assert.deepEqual(await patches(), [], 'Opening Settings saves nothing');
    await loginSwitch.scrollIntoViewIfNeeded();
    await page.waitForTimeout(400); // Let the page's entrance settle.
    await page.screenshot({ path: out + '/login-start-on.png' });
    await loginSwitch.click();
    await page.getByText('After you sign in, open VOCO from your app launcher before you dictate.').waitFor();
    assert.equal(await loginSwitch.isChecked(), false);
    assert.deepEqual(await patches(), [{ startAtLogin: false }]);
    assert.equal(await page.evaluate(() => window.store.getState().config.startAtLogin), false);
    await loginSwitch.click();
    await page.getByText('VOCO starts without opening a window, ready for your shortcut.').waitFor();
    assert.deepEqual((await patches()).at(-1), { startAtLogin: true });
    results.push({ case: 'login-start-switch-saves-the-setting', passed: true, patches: await patches() });

    const refusal = "VOCO couldn't stop itself from starting when you sign in: /home/u/.config/autostart/voco-login.desktop must be a regular file";
    await page.evaluate(refusal => { window.refuseSave = refusal; }, refusal);
    await loginSwitch.click();
    await page.getByRole('alert').filter({ hasText: refusal }).waitFor();
    assert.equal(await loginSwitch.isChecked(), true, 'A refused save keeps the saved setting');
    assert.equal(await page.evaluate(() => window.store.getState().config.startAtLogin), true);
    await page.getByRole('alert').filter({ hasText: refusal }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: out + '/login-start-refused.png' });
    await page.evaluate(() => { window.refuseSave = null; });
    await loginSwitch.click();
    await page.getByText('After you sign in, open VOCO from your app launcher before you dictate.').waitFor();
    assert.equal(await page.getByRole('alert').filter({ hasText: refusal }).count(), 0, 'A saved choice clears the reason');
    results.push({ case: 'login-start-refused-save-keeps-the-setting', passed: true });

    // Why a choice here wasn't saved doesn't come back with the page, nor show
    // in the popover, which the tray opens over Settings.
    const notSaved = page.getByText('No space left on device', { exact: false });
    const chooseUnsaved = async () => {
        await page.evaluate(() => { window.refuseSave = new Error('No space left on device (os error 28)'); });
        await page.getByRole('combobox', { name: 'Input device', exact: true }).click();
        await page.getByRole('option', { name: 'Mic A' }).click();
        await page.getByText('American English', { exact: true }).click();
        await loginSwitch.click();
        await page.waitForFunction(() => document.querySelectorAll('[role="alert"]').length === 3);
    };
    await chooseUnsaved();
    await button('Shortcut').click();
    await button('Settings').click();
    await loginSwitch.waitFor();
    assert.equal(await notSaved.count(), 0, 'Settings comes back without the old errors');
    await chooseUnsaved();
    await page.evaluate(() => window.store.getState().setSurface('popover'));
    await button('Hide to tray').waitFor();
    assert.equal(await notSaved.count(), 0, 'The popover opens without them');
    results.push({ case: 'a-choice-not-saved-says-so-only-where-it-was-made', passed: true });

    // Install update: offered only for a newer release where Rust says it can
    // run, started only by its button, and its window follows Rust's stages.
    releases = [{ draft: false, prerelease: false, html_url: 'https://github.com/sergiopesch/voco/releases/tag/voco.2026.0.66', name: 'VOCO 2026.0.66', published_at: '2026-11-05T00:00:00Z', tag_name: 'voco.2026.0.66' }];
    const openUpdates = async () => {
        await page.evaluate(() => window.store.getState().setSurface('settings'));
        await page.getByRole('button', { name: 'Updates', exact: true }).click();
        await page.getByText('VOCO 2026.0.66 is available on the stable channel.').waitFor();
    };
    await load({ onboardingCompleted: true, automaticUpdateChecks: true, updateChannel: 'stable' });
    await openUpdates();
    await settle();
    assert.equal(await page.getByRole('button', { name: 'Install update' }).count(), 0, 'No Install update where Rust says it cannot run');
    results.push({ case: 'install-update-hidden-where-unavailable', passed: true });

    await load({ onboardingCompleted: true, automaticUpdateChecks: true, updateChannel: 'stable' }, false, true);
    await openUpdates();
    const install = page.getByRole('button', { name: 'Install update' });
    await install.waitFor();
    assert.deepEqual(await page.evaluate(() => window.updateCalls ?? []), [], 'Nothing installs until the button is chosen');
    await install.click();
    assert.deepEqual(await page.evaluate(() => window.updateCalls), [['install_update', { version: '2026.0.66' }]]);
    // Rust remembers the last stage it reported, as update_install_status does.
    const report = payload => page.evaluate(payload => { window.updateStatus = payload; window.listeners['voco:update-install']({ payload }); }, payload);
    await report({ stage: 'downloading', version: '2026.0.66', file: 3, files: 3, received: 350000000, total: 700000000 });
    await page.getByText('350 MB of 700 MB').waitFor();
    assert.equal(await page.getByRole('progressbar', { name: 'Download' }).getAttribute('aria-valuenow'), '50');
    // The install outlives the page: leaving Updates and coming back shows it still.
    await page.getByRole('button', { name: 'Help', exact: true }).click();
    await page.getByRole('button', { name: 'Updates', exact: true }).click();
    await page.getByText('350 MB of 700 MB').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Install update' }).count(), 0, 'No second Install update while one runs');
    await page.getByRole('button', { name: 'Cancel' }).click();
    assert.deepEqual((await page.evaluate(() => window.updateCalls)).at(-1), ['cancel_update_install', null]);
    await report({ stage: 'verifying', version: '2026.0.66' });
    // A dictation under way holds the prompt back, and Cancel still counts.
    await report({ stage: 'waiting', version: '2026.0.66' });
    await page.getByText('VOCO 2026.0.66 is ready. VOCO installs it when dictation ends.').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Cancel' }).count(), 1, 'Cancel while the install waits for dictation');
    await report({ stage: 'authorizing', version: '2026.0.66' });
    await page.getByText('Enter your password to install it.').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Cancel' }).count(), 0, 'No Cancel once the password prompt is up');
    await report({ stage: 'failed', version: '2026.0.66', message: 'The password prompt was dismissed, so nothing was installed. You can still update with the installer command on the release page.' });
    await page.getByText('The update didn’t install').waitFor();
    await page.getByText('The password prompt was dismissed').waitFor();
    // The release page a failed update sends to, and the latest release's.
    await refuseBrowser();
    const releasePage = notOpened('https://github.com/sergiopesch/voco/releases/tag/voco.2026.0.66');
    for (const draft of [false, true]) {
        if (draft) await draftShortcut();
        for (const name of ['Open release page', 'Open latest release']) {
            await page.getByRole('button', { name: 'Help', exact: true }).click();
            await page.getByRole('button', { name: 'Updates', exact: true }).click();
            await page.getByRole('button', { name, exact: true }).click();
            await releasePage.waitFor();
            if (!draft && name === 'Open release page') await page.screenshot({ path: out + '/release-page-not-opened.png' });
        }
    }
    await button('Shortcut').click();
    await button('Cancel').click();
    await button('Updates').click();
    // A save takes the line over, and says it if it fails, however the two meet.
    await button('Open release page').click();
    await releasePage.waitFor();
    await page.evaluate(() => { window.nativeHandlers.saveConfigPatch = () => new Promise((_, reject) => { window.refuseNow = () => reject('Refused'); }); });
    await page.getByText('Update settings', { exact: true }).click();
    await page.getByLabel('Update channel').selectOption('beta');
    await page.getByText('Saving…', { exact: true }).waitFor();
    await button('Open release page').click();
    await releasePage.waitFor();
    await page.evaluate(() => window.refuseNow());
    await page.getByText('Changes could not be saved. Review the error and try again.', { exact: true }).waitFor();
    results.push({ case: 'a-release-page-the-browser-cant-be-opened-for-is-said', passed: true });
    // A failure that ended while the page was away is still there on return.
    await page.getByRole('button', { name: 'Help', exact: true }).click();
    await page.getByRole('button', { name: 'Updates', exact: true }).click();
    await page.getByText('The password prompt was dismissed').waitFor();
    await page.getByRole('button', { name: 'Try again' }).click();
    assert.deepEqual((await page.evaluate(() => window.updateCalls)).at(-1), ['install_update', { version: '2026.0.66' }]);
    await report({ stage: 'installed', version: '2026.0.66' });
    await page.getByText('VOCO 2026.0.66 is installed. VOCO restarts when dictation ends.').waitFor();
    await report({ stage: 'restarting', version: '2026.0.66' });
    await page.getByText('Restarting into VOCO 2026.0.66…').waitFor();
    await page.waitForTimeout(400); // Let the step transitions settle.
    await page.screenshot({ path: out + '/install-update-window.png' });
    results.push({ case: 'install-update-follows-rusts-stages', passed: true, calls: await page.evaluate(() => window.updateCalls) });

    // Started with the session, VOCO can be there before the network. An
    // automatic check that got no answer is asked again until one comes.
    await page.clock.install();
    offline = true;
    requests.length = 0;
    await load({ onboardingCompleted: true, automaticUpdateChecks: true, updateChannel: 'stable' });
    const checkEnds = status => page.waitForFunction(status => window.store.getState().updateState.status === status, status);
    const announced = () => page.evaluate(() => window.calls.filter(([name, title]) => name === 'showNotification' && title === 'Update available').length);
    await checkEnds('error');
    assert.equal(requests.length, 1);
    await page.clock.fastForward('09:30');
    await settle();
    assert.equal(requests.length, 1, 'No second question within ten minutes');
    // Not while automatic checks are off.
    await patch({ automaticUpdateChecks: false });
    await page.clock.fastForward('30:00');
    await settle();
    assert.equal(requests.length, 1, 'No question with "Only when I choose"');
    await patch({ automaticUpdateChecks: true });
    await page.waitForFunction(() => window.store.getState().updateState.status === 'error');
    await settle();
    assert.equal(requests.length, 2, 'Turning automatic checks back on asks at once');
    await page.clock.fastForward('10:30');
    await settle();
    assert.equal(requests.length, 3, 'The next question comes after ten minutes');
    offline = false;
    releases = [{ tag_name: 'voco.2099.0.1', name: null, draft: false, prerelease: false, published_at: null }];
    await page.clock.fastForward('10:30');
    await checkEnds('available');
    assert.equal(await announced(), 1, 'The release is announced once the network is there');
    await page.clock.fastForward('10:30');
    await settle();
    assert.equal(requests.length, 4, 'An answer ends it');
    results.push({ case: 'a-check-without-an-answer-is-asked-again', passed: true, requests: requests.length });

    assert.deepEqual(errors, []);
    await save('RESULTS.json', { passed: true, results, errors, requests, mockedPlatform: true });
}
catch (error) {
    await save('FAILURE.json', {
        error: String(error), stack: error.stack, results, errors, requests,
        diagnostics: await page?.evaluate(() => ({ text: document.body.innerText, calls: window.calls })).catch(() => null),
    });
    throw error;
}
finally {
    await browser?.close();
    await server?.close();
}
