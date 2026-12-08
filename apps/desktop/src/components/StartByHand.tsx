import type { LoginStartByHand } from "@/lib/tauri";

/** Sway and Hyprland run no startup apps, so VOCO's login entry starts nothing
 *  there: the person adds VOCO to the compositor's configuration themselves. */
export function StartByHand({ compositor }: { compositor: LoginStartByHand }) {
  return compositor === "sway"
    ? <>Sway runs no startup apps, so VOCO won't start when you sign in. To have it ready then, add <code>exec voco</code> to Sway's configuration.</>
    : <>Hyprland runs no startup apps, so VOCO won't start when you sign in. To have it ready then, add <code>exec-once = voco</code> to hyprland.conf, or <code>{'hl.on("hyprland.start", function () hl.exec_cmd("voco") end)'}</code> to hyprland.lua.</>;
}
