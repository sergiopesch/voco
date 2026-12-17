# Plan: rebuild the snap for the Snap Store security notice

This is a working plan for one task: replace the `voco` snap revision that the
Snap Store's security review flagged as containing outdated Ubuntu packages.
It is written for a coding agent working on the maintainer's Linux computer.
Delete this file once the task is done.

## Goal

On 17 December 2026 the Snap Store's security review reported that `voco`
revision 17 (amd64), on `stable`, `candidate`, `beta` and `edge`, contains
outdated Ubuntu packages:

| Package | Notice | Fixed version |
| --- | --- | --- |
| `libgdk-pixbuf2.0-common` | [USN-9842-1](https://ubuntu.com/security/notices/USN-9842-1/) | `2.42.10+dfsg-3ubuntu3.4` |
| `python3.12-minimal` | [USN-9851-1](https://ubuntu.com/security/notices/USN-9851-1/) | `3.12.3-1ubuntu0.19` |

Rebuilding the snap pulls in the updated packages. The fix is a new revision of
the same version, 2026.0.82, built from the signed tag `voco.2026.0.82`. The
GitHub release, its tag and its assets don't change: a published asset is never
replaced ([release process](release-process.md)).

## Rules for the agent

- Uploading to the Snap Store, releasing or promoting a revision, and any
  `sudo` command each need the maintainer's explicit approval of that exact
  command. Stop at each approval gate below and show the command first.
- Never print credentials or put them, or personal paths, in the repository.
- Don't push, tag, or change the GitHub release.
- Don't install host packages or change system settings without approval.
- If a check fails or something looks unexpected, stop and report the exact
  output instead of trying another route.

## Already done

These steps were completed on the maintainer's Linux computer. Don't redo them
unless a later check fails.

- `~/code/voco` is checked out at the signed tag `voco.2026.0.82`
  (`d82ac00c`), with a clean tree, in detached HEAD.
- `scripts/assemble-release.sh` can't run on that computer's host: the host
  lacks `rpm`, and it runs a newer Ubuntu than the Ubuntu 24.04 the packages are
  built on. The snap was built instead in the existing Ubuntu 24.04 release
  container, with the same steps the assembler uses for the snap:
  1. `apt-get update` in the container. Its package lists dated from
     11 December and still offered the outdated versions.
  2. `npm ci` and `bash scripts/build-desktop.sh`, with
     `CARGO_TARGET_DIR=~/.cache/voco-release-target`, which produced the Tauri
     base package.
  3. `VOCO_SNAP_BUILD=destructive python3 scripts/package-nvidia.py <base.deb> <output.deb> --snap <output.snap>`.
- The rebuilt snap is
  `~/voco-snap-rebuild-2026.0.82/snap/voco_2026.0.82_amd64.snap`:
  750,034,944 bytes, SHA-256
  `743e8d5d9b9d214cb33086f0c6e48fd93e76d5ba5d77771153f4df421a443dbc`.
  Revision 17 is 750,026,752 bytes, SHA-256
  `92f35dea7a910315b6c23f271924aa327897487c36cb3df4b5649e5083bb1453`.
  The Debian package built beside it,
  `~/voco-snap-rebuild-2026.0.82/assets/voco_2026.0.82_amd64.deb`, has the same
  unpacked contents as the released 2026.0.82 package.
- `snap/manifest.yaml` in the rebuilt snap:

  | Package | Revision 17 | Rebuilt |
  | --- | --- | --- |
  | `python3.12-minimal` | `3.12.3-1ubuntu0.18` | `3.12.3-1ubuntu0.19` |
  | `libpython3.12-minimal` | `3.12.3-1ubuntu0.18` | `3.12.3-1ubuntu0.19` |
  | `libpython3.12-stdlib` | `3.12.3-1ubuntu0.18` | `3.12.3-1ubuntu0.19` |
  | `libgdk-pixbuf2.0-common` | `2.42.10+dfsg-3ubuntu3.3` | `2.42.10+dfsg-3ubuntu3.4` |
  | `libgdk-pixbuf-2.0-0` | `2.42.10+dfsg-3ubuntu3.3` | `2.42.10+dfsg-3ubuntu3.4` |
  | `libgfortran5` | `14.2.0-4ubuntu2~24.04.1` | `14.2.0-4ubuntu2~24.04.2` |

  No other package version changed.
- Comparing the unpacked snaps, revision 17 and the rebuilt snap differ only in
  `snap/manifest.yaml` and files under `usr/lib/voco/snap/python/` and
  `usr/lib/voco/snap/helpers/`. Nothing differs under `meta/` or
  `snap/command-chain/`.
- `scripts/verify-snap-package.sh` passed in the container, against the Debian
  package built beside the snap. `scripts/verify-deb-package.sh` passed. The
  worker protocol test on the snap's own Python passed 26 of 26 checks.
- Skipped compared with a full `assemble-release.sh` run: signing the checksum
  manifests, the RPM, and the provenance and validation records. The Snap Store
  doesn't read those records, and they belong to the unchanged GitHub release.
- A read-only review by Claude Opus 5.5 found the rebuild sound, provided the
  store's review tool and a confined smoke test pass (steps 1 and 2).

Before starting, confirm the rebuilt snap is unchanged:

```bash
sha256sum ~/voco-snap-rebuild-2026.0.82/snap/voco_2026.0.82_amd64.snap
unsquashfs -cat ~/voco-snap-rebuild-2026.0.82/snap/voco_2026.0.82_amd64.snap snap/manifest.yaml \
  | grep -E 'python3\.12-minimal|libpython3\.12-(minimal|stdlib)|gdk-pixbuf'
```

The hash must be `743e8d5d…43dbc`, and the versions must be those in the table.

## Steps

### 1. Run the store's review tool

Run `snap-review` from the `review-tools` snap on the rebuilt snap, as the
[release process](release-process.md#9-upload-the-snap) describes. The
maintainer's computer has a local wrapper for it.

Pass: every finding is the `panel` slot, which the store's declaration for
`voco` allows and `snap-review` can't see. Any other finding stops the plan.

### 2. Smoke-test the snap under confinement

Try the rebuilt snap on Ubuntu 24.04 and on the latest Ubuntu, in the
maintainer's desktop test VMs, as release step 6 describes: install it with
`sudo snap install --dangerous`, connect `audio-record` and
`login-session-observe`, and run the voice test and a dictation. The
maintainer's VM rig scripts do this for an existing installation.

Pass: on both systems the snap installs, reports version 2026.0.82, dictates
the test clips, follows the screen lock, and keeps the existing settings.

### 3. Upload to edge (approval gate)

With steps 1 and 2 passed, show the maintainer the upload command and wait for
approval:

```bash
snapcraft upload --release=edge ~/voco-snap-rebuild-2026.0.82/snap/voco_2026.0.82_amd64.snap
```

Use the maintainer's existing Snap Store credentials the way the previous
upload did; never print them. Then wait for the store's automatic review. Don't
reject a revision by hand: the store then rejects the next revision with the
same finding too.

Pass: the upload is accepted and released to `edge` as a new revision.

Then check the store's copy in fresh Ubuntu 24.04 and latest-Ubuntu guests, as
a new user and as an update from `stable`:
`sudo snap install voco --edge`, with the VOCO panel from
extensions.gnome.org, then the voice test and a dictation.

### 4. Promote to candidate, beta and stable (approval gate)

The release process promotes `edge` to `candidate`, then `stable`. The notice
covers all four channels, so `beta` needs the new revision too. Show the
maintainer the command and wait for approval:

```bash
snapcraft release voco <revision> candidate,beta,stable
```

Then check every channel:

```bash
curl -s -H "Snap-Device-Series: 16" https://api.snapcraft.io/v2/snaps/info/voco
```

Pass: `stable`, `candidate`, `beta` and `edge` all serve the new revision on
amd64.

### 5. Repository and cleanup

- Return the local checkout to `master`:
  `git -C ~/code/voco status --porcelain`, then
  `git -C ~/code/voco switch master`.
- Once `stable` serves the new revision, remove the temporary copies under
  `/tmp` from the checks, with the maintainer's approval.
- Keep the rebuilt snap and a short record of its hash, manifest and checks
  until then.

### 6. Prevent a repeat

Two follow-ups, each as its own pull request or change for the maintainer:

- The release container should refresh its package lists (`apt-get update`)
  before a snap build, so a rebuild doesn't stage outdated packages again. The
  maintainer's release helper script runs `apt-get update` only during setup.
- Describe this snap-only rebuild path in
  [the release process](release-process.md): rebuilding the published version's
  snap from its tag, in the Ubuntu 24.04 build environment, after refreshing the
  package lists, without changing the GitHub release.
