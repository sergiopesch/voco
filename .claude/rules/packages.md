---
paths:
  - "install"
  - "KEYS"
  - "packaging/**"
  - "vendor/**"
  - "apps/desktop/src-tauri/src/update_*.rs"
  - "apps/desktop/src-tauri/src/bin/voco-update-helper.rs"
  - "apps/desktop/src/lib/update*.ts"
  - "apps/desktop/src/components/UpdateInstall*.tsx"
  - "scripts/{package-nvidia,rpm_package,debian_maintainer,distro-dependencies,stage-speech-worker}.py"
  - "scripts/{assemble-release,rehearse-release,sign-release-checksums,verify-release,verify-deb-package,verify-rpm-package,setup}.sh"
  - "scripts/test-install-*"
  - "apps/desktop/src-tauri/Cargo.toml"
  - ".github/workflows/**"
---

# Installer and packages

The installer, Install update, the `.deb` and RPM, vendored crates and releases.
The snap has [its own rules](snap.md). The
[release process](../../docs/release-process.md) is the procedure.

## The installer

- The guided installer installs only the verified local package: the `.deb` with
  APT when `apt-get` and `dpkg-query` exist, otherwise the RPM with DNF (`dnf`
  and `rpm`). Both are checked against the same signed `voco_checksums.txt`, and
  the package manager must then report exactly that release, once. Then it runs
  `voco --check-desktop-input`. A successful install alone is not desktop
  readiness.
- After setup succeeds, request one detached launch as the invoking desktop
  user; never launch a GUI from root or package hooks. Distinguish a launch
  request from readiness and keep the manual guidance when launching fails. The
  installer checks `/usr/bin/voco`, not an earlier PATH entry.

## Install update

- **Install update** follows the installer's verification, in VOCO's own code:
  download the release's `voco_checksums.txt`, its signature and the one package
  for this system (the `.deb` where `apt-get` and `dpkg-query` exist, otherwise
  the RPM), only from that release's GitHub assets, into an owner-only folder;
  check the signature with `gpgv` against the release key VOCO carries and its
  fingerprint, then the package's SHA-256 and its name, version and
  architecture. A failure installs nothing, deletes the download and says why.
  - Only `pkexec` runs the packaged helper `/usr/libexec/voco-update-helper`,
    with its own polkit action that always asks for an administrator's password:
    it accepts only that folder, owned by the user who asked, and the release
    version, copies the three files the version names where VOCO's user can no
    longer change them, checks the signature and checksum again, refuses a
    release not newer than the installed one, and runs exactly `apt-get install`
    or `dnf install` on that copy, with no other argument from VOCO.
  - The package manager must then report exactly that release.
  - Cancel counts until the password prompt, the checks after the download
    included, and is refused from then on.
  - After an install that succeeded, this VOCO starts no recognition and no
    other install, even when its restart fails.
  - Never install while dictating, a recording is finishing or a Stop's text is
    still being pasted or copied; Review's journal survives the restart.
  - Restart only after the install succeeds, through the same detached launch as
    the installer, and keep the manual upgrade guidance when anything fails.
  - A package manager can fail after it replaced VOCO's files, as when a
    package's script fails: after a failed helper VOCO compares the program that
    runs with the file at its path, and where they differ it starts no
    recognition and no other install, as after an install that succeeded, and
    says to quit and open VOCO again.
  - The source build and the snap have no Install update.

## What the packages carry

- Source excludes model weights and compiled runtime payloads. Follow
  [runtime provisioning](../../docs/linux-packaging.md#runtime-provisioning) and
  never replace missing pinned artifacts with mutable downloads. A base Tauri
  `.deb` is incomplete: assemble and verify the NVIDIA payload before calling it
  installable.
- One staged tree becomes both packages (`package-nvidia.py --rpm`) and the snap
  (`--snap`), so they carry the same files; `verify-rpm-package.sh` proves it
  for the RPM against the `.deb`.
  - Every Debian dependency needs its Fedora name in `DEBIAN_TO_FEDORA`
    (`scripts/rpm_package.py`), and the spec requires exactly those.
  - The RPM's only scriptlet is `packaging/rpm/post.sh`, the same best-effort
    rule application as the Debian `postinst`. It owns only VOCO's folders and
    the shared ones no dependency creates, declares no weak dependencies or
    configuration files, and keeps automatic requires and provides off for the
    private speech runtime.
  - `check-devops.sh` checks the spec and the mapping, and
    `verify-rpm-package.sh` the built package. CI's Debian 13 and Fedora 44 jobs
    install the dependencies by those names (`scripts/distro-dependencies.py`)
    and run the speech runtime there; hosted CI never builds a package.
- VOCO vendors narrow patches ([vendor/README.md](../../vendor/README.md)): glib
  0.18.5 with the exact upstream RUSTSEC-2024-0429 fix
  ([backport](../../vendor/glib/VOCO-PATCH.md)), global-hotkey and tray-icon.
  Keep every GTK/WebKit consumer on the single patched glib; adding glib 0.20
  directly leaves GTK behind. Verify source provenance and the optimized
  iterator regression before accepting a dependency change.

## Releases

- `packaging/published-release.json` records the published version. Keep the
  README install command pinned to it until a new publication is verified, then
  update both.
- New product bytes need a new version and fresh checks. Pass every CI gate,
  including the pinned Nemotron accuracy and continuity checks; no waiver is
  authorized. Keep a clean commit, exact package and source hashes, licenses,
  checksums and release notes.
- CI's `application` job tests the release build of both executables in isolated
  desktops, but hosted CI never packages the NVIDIA runtime or signs anything;
  `check-devops.sh` enforces this.
  - CI's Rust job also runs the worker protocol test from only the worker files
    packages ship (`scripts/stage-speech-worker.py`), as release assembly runs
    the packaged worker.
  - On the maintainer's Linux machine, `scripts/assemble-release.sh` builds,
    verifies and signs a signed tag's release. The assets go to a draft release,
    which is published only after the downloaded assets verify. See the
    [release process](../../docs/release-process.md).
- The signing machine runs Ubuntu 24.04, whose glibc 2.39 and GCC 13 set both
  packages' floors, with `rpmbuild` from the `rpm` package. Each release carries
  the RPM and `voco_latest_x86_64.rpm` with their own checksum lists, signed
  like the Debian ones; `voco_checksums.txt` lists the RPM too, and
  `voco_latest_checksums.txt` stays Debian-only. The RPM itself isn't
  OpenPGP-signed: the signed checksums authenticate it. The validation record
  doesn't cover DNF, so try the RPM on Fedora 44 before publishing.
