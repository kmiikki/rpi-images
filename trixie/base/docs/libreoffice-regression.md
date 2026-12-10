# LibreOffice on Raspberry Pi OS Full

## The initial upgrade on tr1, 2026-12-10

Calc worked on the original image. The operator observed that even the version command
aborted after the initial full OS upgrade, before reboot and before scientific installation.
The failure persisted after booting the 4 KiB kernel.

The pre-upgrade and still-broken post-upgrade `dpkg -l | grep libreoffice` snapshots
have 38 and 39 installed rows respectively. Their SHA-256 digests are
`b1791a5b057bceb780ba3cea27c5b0e583144b7e863870f028168fc69d4857bd` and
`1ceb9cfcac54929a5847daf3b23dfd0dfd7cf5b661dcd7aae12b0be004dbdea2`.
The original `~/lo-before.txt` and the pre-repair `~/lo-after.txt` remain on tr1.
The protected investigation log is `/var/lib/rpi-images/logs/rpi11-stage-a-20261210.log`.
The unified diff, APT history, installed package metadata and dpkg log establish the following.

| Packages | Original | After the full upgrade |
| --- | --- | --- |
| Debian core, common, Calc, Writer, GTK3, en-GB, URE and UNO libraries | 4:25.2.3-2+deb13u2 | 4:26.8.3.1-0+deb13u1 from trixie-security |
| NLPSolver and Wiki Publisher | Extension versions tied to 25.2.3 | Corresponding versions tied to 26.8.3.1 |
| libreoffice-jsuno | Absent | Added as an exact-version dependency of libreoffice-script-provider-js |
| libreoffice-pi | 1:7.0.4-3+rpt1 | 4:25.2.3-2+rpt1+deb13u3 from archive.raspberrypi.com |
| libreoffice-voikko | Absent | Still absent at the time of failure |

APT history records a full-upgrade with `--force-confold` at 01:58–02:05 local time.
The terminal log contains only its start/end timestamps. dpkg recorded replacement
of core/common at 02:01 and their configuration at 02:04. The Pi metapackage depends
on LibreOffice, GTK3 and the PiGambas icon theme. Its installed payload is documentation
and it has no postinst. The core/GTK3 packages depend on matching UNO libraries. The
APT check, package verification of core/common/GTK3/URE/Pi and dynamic linker resolution
showed no missing dependency or altered packaged file in those checks. Registration files
were readable. A fresh ordinary-user profile with a clean environment still exited 134.

The `libreoffice-common` postinst calls `ucf --three-way` for `/etc/libreoffice/registry/main.xcd`.
UCF 3.0052 honors dpkg's `confold` flag. Its old hash record matched the active
registry. Its new hash record, the saved `main.xcd.ucf-dist` and the package's
distributed `share/.registry/main.xcd` all matched the new package default. LibreOffice
opens its installed `share/registry/main.xcd` symlink to the retained old file.
The Debian maintainer documents this arrangement in [Debian bug 1109692](https://bugs.debian.org/1109692).
The Debian packaging changelog also records an explicit UTF-8 output setting for main.xcd
in 25.8.0~alpha1-2. No matching upstream report was confirmed for this exact transition.
[Debian source changelog](https://sources.debian.org/src/libreoffice/4%3A26.2.4.2-1~bpo13%2B1/debian/changelog)

## Controlled isolation

strace showed the abort directly after opening main.xcd. GDB caught a UNO RuntimeException
with the message `cannot convert from UTF-8` in `xmlreader::Span::convertFromUtf8()`
during configuration loading for `getProductName()`. Both registries passed normal XML
and UTF-8 validation. All comparisons below used the same upgraded ARM64 executable.
A private mount namespace substituted only this file, leaving the host's broken state available.

| Registry seen by test process | Observation |
| --- | --- |
| Active image default, SHA-256 `df0c5e83a021384e50f845cab31acdd019c82eb8a79ed8a8f2e5f8d65da1217b` | Version aborted, exit 134 |
| Installed distribution default, SHA-256 `a2b502ba606366b1f8183f9ed7ab1abd4251f524b75259631f627c84f3e61a4a` | Version 26.8.3.1 and CSV to ODS to identical CSV passed |
| Original registry after exiting the private mount namespace | Same exit 134 |
| Old registry with its 3,238 hexadecimal character references expanded to equivalent literal UTF-8 | Version command succeeded but reported the stale configuration version 25.2.3.2 |
| New package default with one literal U+30B4 replaced by its equivalent XML reference `&#x30B4;` | Version aborted, exit 134 |

The old configuration uses numeric references in CJK font defaults. One such reference
in the new registry sufficed to reproduce the exception. Keeping the old registry and
transcoding it would retain obsolete schema and product settings. The evidence supports
using the current package registry while retaining the installer-wide conffile policy.

## Installer recovery and verification

An unprivileged process checks the version, initializes headless Calc, converts a
synthetic CSV to ODS and reads the saved ODS type and test cell. It uses a fresh temporary
home, runtime directory and profile, a time limit and disabled core dumps. Diagnostic
verification only reads system files. The full round trip also reopens the ODS in Calc
and converts it to CSV. Run `/usr/bin/python3 -IB libreoffice_health.py --roundtrip`
from the installer directory as an ordinary user. GTK, menu launch, graphical editing
and Voikko require separate graphical or UNO verification.

Recovery requires the observed version-command UNO abort, the exact unchanged old
image registry SHA-256 and a distribution replacement matching the installed package's
dpkg manifest. Custom content, extended attributes and unsafe paths require review.
The installer backs up the old system file in its private content-addressed original
store, atomically installs the distribution version with the previous ownership and
mode, then runs the full lightweight check again. A failed check restores the old file.
Healthy runs only exercise Calc. This recovery requires no APT changes or purge and
does not open user profiles, alter the Pi integration, or change security updates.

On tr1 the installer module exercised the real failing version command, saved and
verified the original in `/var/lib/rpi-images/original/` under its SHA-256 digest,
and installed the package registry. The ordinary `kim` account passed the ODS check.
A second invocation preserved the active file's inode and modification time. The
complete `dpkg -l` inventory remained byte-identical across the repair. The extended
Calc round trip then passed on 26.8.3.1 before main installation resumed.

On the same card before system package provisioning, the normal desktop user's
Wayland session showed both Calc and Writer menu entries and opened visible
document windows. Both applications saved and reopened the expected test text.
The process loaded the GTK3 VCL plugin and selected an English UI. The Finnish
spelling test failed at this point because the original image had no Voikko
package. The separate desktop test is `tests/libreoffice_gui_acceptance.py`;
run it using the distribution's `/usr/bin/python3 -IB` inside the desktop session.

After the standard system stage installed `libreoffice-voikko` 5.0-4+b1 and
`voikko-fi` 2.5-2, the same desktop test passed all checks with exit status 0.
The configured Finnish Voikko service accepted “kissa” and rejected “kizzzsa”.

The supported package list now explicitly requests `libreoffice-calc`,
`libreoffice-writer`, `libreoffice-gtk3` and `libreoffice-l10n-en-gb`.
This makes the applications, GTK integration and English interface available
when a previous installation lacks one of them. The existing Voikko packages
remain selected. Recovery of the UCF registry itself needs no package change.
