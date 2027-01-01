import { describe, expect, it } from "vitest";
import { monitorAt, panelMinimum, placePanel, placeTrayPopover } from "@/lib/popoverPlacement";

describe("the monitor a point is on", () => {
  const left = { position: { x: 0, y: 0 }, size: { width: 1920, height: 1080 } };
  const right = { position: { x: 1920, y: 0 }, size: { width: 2560, height: 1440 } };
  const above = { position: { x: 0, y: -1080 }, size: { width: 1920, height: 1080 } };

  it("is the one whose rectangle holds it, wherever the monitor stands", () => {
    const monitors = [above, left, right];
    expect(monitorAt({ x: 1919, y: 1079 }, monitors)).toBe(left);
    expect(monitorAt({ x: 1920, y: 1200 }, monitors)).toBe(right);
    expect(monitorAt({ x: 40, y: -1 }, monitors)).toBe(above);
  });

  it("is none beyond every monitor and without monitors", () => {
    expect(monitorAt({ x: 100, y: 1200 }, [left, right])).toBeUndefined();
    expect(monitorAt({ x: 0, y: 0 }, [])).toBeUndefined();
  });
});

describe("tray popover placement", () => {
  it("scales the logical popover on HiDPI monitors and centres it in the work area", () => {
    expect(
      placeTrayPopover(
        { x: 1920, y: 0, width: 2560, height: 1440, scaleFactor: 2 },
        { width: 420, height: 520 },
      ),
    ).toEqual({ x: 2780, y: 200, width: 840, height: 1040 });
  });

  it("centres within a negative-position monitor", () => {
    expect(
      placeTrayPopover(
        { x: -1280, y: 0, width: 1280, height: 1080, scaleFactor: 1 },
        { width: 420, height: 520 },
      ),
    ).toEqual({ x: -850, y: 280, width: 420, height: 520 });
  });

  it("uses a safe 1x scale for invalid monitor metadata", () => {
    const placement = placeTrayPopover(
      { x: 0, y: 0, width: 800, height: 600, scaleFactor: 0 },
      { width: 420, height: 520 },
    );
    expect(placement.width).toBe(420);
    expect(placement.height).toBe(520);
    expect(placement.x).toBeGreaterThanOrEqual(16);
    expect(placement.y).toBeGreaterThanOrEqual(16);
  });
});

describe("bounded recovery placement", () => {
  it("centers the requested recovery dimensions rather than a previous GTK overlay size", () => {
    expect(placeTrayPopover(
      { x: 0, y: 0, width: 1280, height: 900, scaleFactor: 1 },
      { width: 420, height: 660 },
    )).toEqual({ x: 430, y: 120, width: 420, height: 660 });
  });

  it("caps recovery to a small usable desktop instead of placing actions offscreen", () => {
    expect(placeTrayPopover(
      { x: 0, y: 40, width: 800, height: 560, scaleFactor: 1 },
      { width: 420, height: 660 },
    )).toEqual({ x: 190, y: 56, width: 420, height: 528 });
  });

  it.each([1, 1.25, 1.5, 2, 2.5])("contains every edge with negative monitor origins and scale %s", (scaleFactor) => {
    const area = { x: -1280, y: -360, width: 1280, height: 720, scaleFactor };
    const placed = placeTrayPopover(area, { width: 420, height: 660 });
    expect(placed.x).toBeGreaterThanOrEqual(area.x);
    expect(placed.y).toBeGreaterThanOrEqual(area.y);
    expect(placed.x + placed.width).toBeLessThanOrEqual(area.x + area.width);
    expect(placed.y + placed.height).toBeLessThanOrEqual(area.y + area.height);
    Object.values(placed).forEach((value) => expect(Number.isInteger(value)).toBe(true));
  });

  it("produces finite bounded fallback geometry when monitor metadata is unavailable", () => {
    const placed = placeTrayPopover(
      { x: NaN, y: Infinity, width: NaN, height: 0, scaleFactor: -1 },
      { width: NaN, height: Infinity },
    );
    expect(placed).toEqual({ x: 190, y: 16, width: 420, height: 568 });
  });

  it("reduces margins safely when a work area is smaller than both margins", () => {
    const placed = placeTrayPopover({ x: -2, y: 3, width: 20, height: 10, scaleFactor: 2 }, { width: 420, height: 660 });
    expect(placed.x).toBeGreaterThanOrEqual(-2);
    expect(placed.y).toBeGreaterThanOrEqual(3);
    expect(placed.x + placed.width).toBeLessThanOrEqual(18);
    expect(placed.y + placed.height).toBeLessThanOrEqual(13);
    expect(placed.width).toBeGreaterThan(0);
    expect(placed.height).toBeGreaterThan(0);
  });
});

describe("Settings placement", () => {
  const panel = { width: 1040, height: 760 };
  const minimum = { width: 760, height: 560 };

  it("centres the size Settings asks for in the work area", () => {
    expect(placePanel({ x: 0, y: 0, width: 1920, height: 1036, scaleFactor: 1 }, panel, minimum))
      .toEqual({ x: 440, y: 138, width: 1040, height: 760 });
  });

  it("scales on HiDPI monitors and keeps to the monitor's own origin", () => {
    expect(placePanel({ x: 1920, y: 64, width: 3840, height: 2096, scaleFactor: 2 }, panel, minimum))
      .toEqual({ x: 2800, y: 352, width: 2080, height: 1520 });
  });

  it("is never larger than the work area", () => {
    expect(placePanel({ x: 0, y: 32, width: 1366, height: 736, scaleFactor: 1 }, panel, minimum))
      .toEqual({ x: 163, y: 32, width: 1040, height: 736 });
  });

  // Screen, scale and the panels' height, as people have them.
  it.each([
    ["a 1080p laptop at 200 % under Xfce", 1920, 1080, 2, 54],
    ["a 1080p laptop at 200 % under GNOME", 1920, 1080, 2, 64],
    ["a 1080p laptop at 175 %, GTK's scale 2", 2194, 1234, 2, 64],
    ["a 1366 x 768 laptop at 125 %", 2186, 1228, 2, 88],
    ["a 1366 x 768 laptop at 200 %", 1366, 768, 2, 64],
    ["a 1024 x 600 netbook", 1024, 600, 1, 32],
  ])("fits %s, whole", (_name, width, height, scaleFactor, panels) => {
    const area = { x: 0, y: panels, width, height: height - panels, scaleFactor };
    const placed = placePanel(area, panel, panelMinimum(area, minimum));
    expect(placed.x).toBeGreaterThanOrEqual(0);
    expect(placed.y).toBe(panels);
    expect(placed.x + placed.width).toBeLessThanOrEqual(width);
    expect(placed.y + placed.height).toBeLessThanOrEqual(height);
    // On Wayland GTK names the whole screen, and the compositor shrinks the window
    // to what its panels leave, down to the minimum.
    const smallest = panelMinimum({ ...area, y: 0, height }, minimum);
    expect(smallest.width * scaleFactor).toBeLessThanOrEqual(width);
    expect(smallest.height * scaleFactor).toBeLessThanOrEqual(height - panels);
  });

  it.each([
    [1366, 768, 1, 560], [1280, 720, 1, 560], [1920, 1080, 1.5, 560], [3840, 2160, 2, 560],
    // Four fifths of the work area can be less where 760 x 560 still has room.
    [1280, 688, 1, 550], [1366, 693, 1, 554],
  ])("has its usual minimum, or four fifths of the work area where that is less: %s x %s at %s", (width, height, scaleFactor, least) => {
    expect(panelMinimum({ x: 0, y: 0, width, height, scaleFactor }, minimum)).toEqual({ width: 760, height: least });
  });

  it("places a size the person chose", () => {
    expect(placePanel({ x: 0, y: 0, width: 1920, height: 1036, scaleFactor: 1 }, { width: 900, height: 600 }, minimum))
      .toEqual({ x: 510, y: 218, width: 900, height: 600 });
  });

  it("produces whole, finite geometry when monitor metadata is unavailable", () => {
    const placed = placePanel(
      { x: NaN, y: Infinity, width: NaN, height: 0, scaleFactor: -1 },
      { width: NaN, height: Infinity },
      minimum,
    );
    expect(placed).toEqual({ x: 20, y: 20, width: 760, height: 560 });
  });
});
