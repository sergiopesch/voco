export interface PhysicalMonitorBounds {
  x: number;
  y: number;
  width: number;
  height: number;
  scaleFactor: number;
}

interface MonitorRectangle {
  position: { x: number; y: number };
  size: { width: number; height: number };
}

/** The monitor a point is on, all in device pixels; tao's own search takes the
 * point for logical ones, and is wrong at any scale but 100%. */
export function monitorAt<M extends MonitorRectangle>(
  point: { x: number; y: number },
  monitors: M[],
): M | undefined {
  return monitors.find(({ position, size }) =>
    point.x >= position.x && point.x < position.x + size.width &&
    point.y >= position.y && point.y < position.y + size.height);
}

interface LogicalPopoverSize {
  width: number;
  height: number;
}

export interface PhysicalPopoverPlacement {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface WorkArea {
  scaleFactor: number;
  left: number;
  top: number;
  right: number;
  bottom: number;
}

const positive = (value: number, fallback: number) =>
  Number.isFinite(value) && value > 0 ? value : fallback;

/** Whole device pixels inside the monitor's work area, whatever the metadata says. */
function workArea(monitor: PhysicalMonitorBounds): WorkArea {
  const monitorX = Number.isFinite(monitor.x) ? monitor.x : 0;
  const monitorY = Number.isFinite(monitor.y) ? monitor.y : 0;
  const left = Math.ceil(monitorX);
  const top = Math.ceil(monitorY);
  return {
    scaleFactor: positive(monitor.scaleFactor, 1),
    left,
    top,
    right: Math.max(left + 1, Math.floor(monitorX + positive(monitor.width, 800))),
    bottom: Math.max(top + 1, Math.floor(monitorY + positive(monitor.height, 600))),
  };
}

/** Centres the popover in the work area: the tray never reports where its icon is. */
export function placeTrayPopover(
  monitor: PhysicalMonitorBounds,
  popover: LogicalPopoverSize,
  marginLogical = 16,
): PhysicalPopoverPlacement {
  const { scaleFactor, left, top, right, bottom } = workArea(monitor);
  const requestedMargin = Math.ceil(Math.max(0, Number.isFinite(marginLogical) ? marginLogical : 16) * scaleFactor);
  // Shrink margins on tiny work areas before shrinking the window to one pixel.
  const marginX = Math.min(requestedMargin, Math.floor((right - left - 1) / 2));
  const marginY = Math.min(requestedMargin, Math.floor((bottom - top - 1) / 2));
  const width = Math.min(Math.max(1, Math.round(positive(popover.width, 420) * scaleFactor)), right - left - 2 * marginX);
  const height = Math.min(Math.max(1, Math.round(positive(popover.height, 660) * scaleFactor)), bottom - top - 2 * marginY);
  // Both sizes fit inside the margins, so the centred window stays within them.
  return {
    x: Math.round(left + (right - left - width) / 2),
    y: Math.round(top + (bottom - top - height) / 2),
    width,
    height,
  };
}

/** Settings' minimum on this screen: the usual one, or four fifths of the work
 * area where that is less, as on a 1920 x 1080 laptop at 200 %. GTK keeps a
 * minimum on any screen, so the window's lower edge was out of reach there. The
 * fifth is for panels: on Wayland GTK names the whole screen as the work area,
 * and the compositor shrinks the window to what its panels leave. */
export function panelMinimum(monitor: PhysicalMonitorBounds, usual: LogicalPopoverSize): LogicalPopoverSize {
  const { scaleFactor, left, top, right, bottom } = workArea(monitor);
  const least = (size: number, available: number) => Math.max(1, Math.min(size, Math.floor(available * 0.8 / scaleFactor)));
  return { width: least(usual.width, right - left), height: least(usual.height, bottom - top) };
}

/** Centres Settings in the work area at the size it asks for: never larger
 * than the work area, where a window manager shrinks it anyway, and never
 * smaller than its minimum, which GTK keeps on any screen. A window larger
 * than the work area starts at its top left, where its header is. The place
 * comes from the size asked for, never from the size the window has: on X11
 * the window still has its old size when it is moved. */
export function placePanel(
  monitor: PhysicalMonitorBounds,
  panel: LogicalPopoverSize,
  minimum: LogicalPopoverSize,
): PhysicalPopoverPlacement {
  const { scaleFactor, left, top, right, bottom } = workArea(monitor);
  const fit = (wanted: number, least: number, available: number) => {
    const smallest = Math.max(1, Math.round(positive(least, 1) * scaleFactor));
    return Math.max(smallest, Math.min(Math.round(positive(wanted, least) * scaleFactor), available));
  };
  const width = fit(panel.width, minimum.width, right - left);
  const height = fit(panel.height, minimum.height, bottom - top);
  return {
    x: Math.max(left, Math.round(left + (right - left - width) / 2)),
    y: Math.max(top, Math.round(top + (bottom - top - height) / 2)),
    width,
    height,
  };
}
