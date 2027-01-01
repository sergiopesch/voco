import test from 'node:test';
import assert from 'node:assert/strict';
import {presentation, barScales} from '../integrations/gnome/voco-panel@sergiopesch.com/model.js';
const state = {version: 1, token: '1:1', stopSession: '1:1', status: 'idle', canStop: true, canOpen: true, level: 0.8};
test('idle cannot accidentally offer Stop or a live meter', () => {
    const p = presentation(state);
    assert.equal(p.canStop, false);
    assert.equal(p.level, 0);
    assert.equal(p.label, '');
});
test('active states block opening settings and processing blocks Stop', () => {
    for (const status of ['starting', 'recording', 'processing']) {
        const p = presentation({...state, status});
        assert.equal(p.canOpen, false);
        assert.equal(p.canStop, status !== 'processing');
        assert.equal(p.label, '');
    }
});
test('Stop is offered only with a session to stop', () => {
    for (const stopSession of [null, undefined, 3])
        assert.equal(presentation({...state, status: 'starting', stopSession}).canStop, false);
    assert.equal(presentation({...state, status: 'starting'}).canStop, true);
});
test('meter is finite and bounded even for malformed inputs', () => {
    for (const [level, expected] of [[Infinity, 0], [NaN, 0], [-1, 0], [4, 1], [0.3, 0.3]]) {
        const p = presentation({...state, status: 'recording', level});
        assert.equal(p.level, expected);
        assert.ok(barScales(p.level).every(value => value >= 0.15 && value <= 1));
    }
});
test('the shortcut stays grabbable at every status and unsupported chords fail closed', () => {
    for (const shortcutAccelerator of ['<Super>x', '<Alt>d', '<Alt><Shift>d'])
        for (const status of ['idle', 'initializing', 'starting', 'recording', 'processing', 'recovery', 'attention'])
            assert.equal(presentation({...state, status, shortcutAccelerator}).shortcutAccelerator, shortcutAccelerator);
    for (const shortcutAccelerator of [undefined, null, '', '<Control>v', '<alt>d', '<Super>d', '<Alt>x', '<super>x', ['<Alt>d'], 1])
        assert.equal(presentation({...state, shortcutAccelerator}).shortcutAccelerator, null);
});
test('unknown protocol fails closed and recovery never adds panel text', () => {
    assert.throws(() => presentation({...state, version: 2}));
    assert.throws(() => presentation({...state, status: 'unknown'}));
    assert.equal(presentation({...state, status: 'recovery'}).label, '');
});
test('the label is the one VOCO sends, and the status names one for a VOCO that sends none', () => {
    const attention = {...state, status: 'attention', canStop: false, canOpen: false, canQuit: true};
    assert.equal(presentation({...attention, label: 'Quit and reopen VOCO'}).label, 'Quit and reopen VOCO');
    for (const label of [undefined, null, 7, 'x'.repeat(41)])
        assert.equal(presentation({...attention, label}).label, 'Check setup');
    assert.equal(presentation({...state, label: ''}).label, '');
});
test('Quit is offered only by a VOCO that can quit, and never while it dictates', () => {
    assert.equal(presentation(state).quitOffered, false);
    assert.equal(presentation(state).canQuit, false);
    assert.equal(presentation({...state, canQuit: 'yes'}).quitOffered, false);
    const offered = presentation({...state, canQuit: true});
    assert.equal(offered.quitOffered, true);
    assert.equal(offered.canQuit, true);
    for (const status of ['starting', 'recording', 'processing']) {
        const p = presentation({...state, status, canQuit: true});
        assert.equal(p.quitOffered, true);
        assert.equal(p.canQuit, false);
    }
});
