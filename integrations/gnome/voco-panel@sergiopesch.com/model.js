// Shared with node tests; no shell imports or independent recording state.
export function presentation(state) {
    if (!state || state.version !== 1 || typeof state.token !== 'string')
        throw new Error('Unsupported VOCO panel state');
    const labels = {idle: '', initializing: 'Starting VOCO', starting: '', recording: '',
        processing: '', recovery: '', attention: 'Check setup'};
    if (!Object.hasOwn(labels, state.status)) throw new Error('Unknown VOCO state');
    return {
        ...state,
        // VOCO's own words for the pill, as beside its tray icon; an earlier VOCO sends none.
        label: typeof state.label === 'string' && state.label.length <= 40 ? state.label : labels[state.status],
        active: ['starting', 'recording', 'processing'].includes(state.status),
        // Stop names the session it ends; VOCO has none to name until capture starts.
        canStop: state.canStop === true && typeof state.stopSession === 'string' &&
            ['starting', 'recording'].includes(state.status),
        canOpen: state.canOpen === true && !['starting', 'recording', 'processing'].includes(state.status),
        // A VOCO that sends no canQuit can't quit from the menu, so it gets no Quit item.
        quitOffered: typeof state.canQuit === 'boolean',
        canQuit: state.canQuit === true && !['starting', 'recording', 'processing'].includes(state.status),
        level: state.status === 'recording' && Number.isFinite(state.level)
            ? Math.max(0, Math.min(1, state.level)) : 0,
        // Grabbed at every status; only chords passive evdev also observes.
        shortcutAccelerator: ['<Super>x', '<Alt>d', '<Alt><Shift>d'].includes(state.shortcutAccelerator)
            ? state.shortcutAccelerator : null,
    };
}
export function barScales(level) {
    return [0.35, 0.65, 0.9, 1, 0.8, 0.55, 0.3].map(weight => 0.15 + 0.85 * level * weight);
}
