import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ClipboardFixSwitch, TextSharingSwitch } from "@/components/TextSharing";

const render = (props: Partial<Parameters<typeof TextSharingSwitch>[0]>) => renderToStaticMarkup(
  <TextSharingSwitch sharing={{ on: false, screenReader: false }} wanted={null} changed={false} error={null} onChoose={() => {}} {...props} />);
const control = (markup: string) => /<input[^>]*>/.exec(markup)?.[0] ?? "";

describe("Fix text in more apps", () => {
  it("is off as the desktop is, and says what turning it on does", () => {
    const markup = render({});
    expect(control(markup)).toContain('role="switch"');
    expect(control(markup)).not.toContain("checked");
    expect(control(markup)).not.toContain("disabled");
    expect(markup).toContain("This turns on your desktop&#x27;s accessibility support");
    expect(markup).not.toContain("open it again");
  });

  it("asks for a restart of open apps once moved, and can be moved back", () => {
    const markup = render({ sharing: { on: true, screenReader: false }, changed: true });
    expect(control(markup)).toContain('checked=""');
    expect(control(markup)).not.toContain("disabled");
    expect(markup).toContain("close the app and open it again");
    const off = render({ changed: true });
    expect(off).toContain("still share their text until you close them");
    // Together they would stand below the window's edge.
    for (const shown of [markup, off]) expect(shown.match(/voco-preferences__helper/g)).toHaveLength(1);
  });

  it("waits for the desktop's answer", () => {
    expect(control(render({ wanted: true }))).toContain('checked=""');
    expect(control(render({ wanted: true }))).toContain('disabled=""');
  });

  it("can't be turned off under a screen reader, and can be turned on for one", () => {
    const on = render({ sharing: { on: true, screenReader: true } });
    expect(control(on)).toContain('disabled=""');
    expect(on).toContain("your screen reader needs it");
    expect(control(render({ sharing: { on: false, screenReader: true } }))).not.toContain("disabled");
  });
});

describe("Fix text with the clipboard", () => {
  it("says what it does and what may keep the text, and shows a failed save", () => {
    const off = renderToStaticMarkup(<ClipboardFixSwitch on={false} error={null} onChoose={() => {}} />);
    expect(control(off)).toContain('role="switch"');
    expect(control(off)).not.toContain("checked");
    expect(off).toContain("up to 16 pages");
    expect(off).toContain("A clipboard history may keep that text");
    const failed = renderToStaticMarkup(<ClipboardFixSwitch on error="Disk full" onChoose={() => {}} />);
    expect(control(failed)).toContain('checked=""');
    expect(failed).toContain("Disk full");
  });
});
