# Raspberry Pi 5 HOME acceptance

On 25 November 2026, the operator completed a clean interactive HOME
installation over Ethernet SSH on a Raspberry Pi 5 with 8 GB RAM, a 64 GB
SD card and an IMX708 Camera Module 3. The card used Raspberry Pi OS Trixie
Full 64-bit dated 6 October 2026 and Raspberry Pi Imager 1.8.5.

## Physical results

| Check | Result | Observation |
|---|---|---|
| Clean installation and catalog | PASS, original installation | HOME offered multiple matching catalogs, excluded AALTO, retained the selection across reboot, and installed equivalent JSON with verified ownership and mode 0600. |
| OS, boot and access | PASS, original installation | Full upgrade, stock v8 kernel transition, 4096-byte pages, I²C/SPI nodes, hostname and key-based SSH survived installation and reboot. NTP synchronized with time.mikes.fi. |
| Scientific and hardware environments | PASS, original installation | Automated Scientific Python verification completed. Hardware Python imported Picamera2 and detected the IMX708. Spyder opened with an IPython console and HTML Help. OpenCV, the Finnish keyboard layout and LXTerminal zoom shortcuts passed. |
| WLAN repair | PASS, corrected installer | The initial global domain was 00, the PHY reported 99, rfkill showed a software block, and NetworkManager Wi-Fi was disabled. Standalone lifecycle repair produced FI in the boot command line and global domain, radio enabled, and both WLAN blocks clear. The driver still reported PHY 99. A second repair and a separate verify succeeded. Ethernet stayed up through the same SSH session. Bluetooth remained unblocked. |
| Locale | PASS, SSH and on-device PTY | With an unavailable forwarded fi_FI.UTF-8 LC_TIME, the corrected command environment ran Perl and reported UTF-8 from locale without backend warnings. This passed over SSH and inside an on-device terminal pair with SSH variables removed. The second check emulated a local terminal. |
| Kernel and WLAN plan | PASS, corrected installer | The HOME plan reported “Ready – stock v8 kernel, 4096 byte pages” for 6.18.60+rpt-rpi-v8 and showed the FI WLAN policy. |
| WLAN after reboot | PENDING | At the operator's request, tr2 kept its active connections. A host-specific, enabled oneshot service will read back the radio and country on the next boot. Its probe and unit validation passed. The result will be stored at the path below. |

The physical retest used a temporary copy of the corrected installer in RAM.
It did not repeat the accepted OS upgrade or reinstall either Python environment.
The one-time readback has no network configuration commands. After the next boot,
retrieve the dated PASS or FAIL result from the workstation with:

```sh
ssh tr2 sudo cat /var/lib/rpi-images/tr2-wlan-20261125/result.txt
```

If the file is missing after startup, inspect `journalctl -b -u tr2-wlan-acceptance.service`
on tr2. The check allows up to one minute for radio initialization. Once the
result exists, systemd skips the unit on subsequent boots.

## Diagnosis and corrections

| Issue | Cause | Correction |
|---|---|---|
| Keyboard setup warnings | The SSH client forwarded an LC_TIME value missing from the target's locale inventory. Keyboard configuration passed this environment to raspi-config and Perl. | Validate locale values before launching children, retain usable categories, and fall back for unavailable overrides. Root keyboard setup can generate an explicitly enabled missing locale. XKB selection is independent of interface language. |
| Staircase output | APT's internal dpkg PTY can put inherited terminal input into raw mode. When input and output share the terminal, this disables output post-processing. The line logger decoded CR/LF and printed LF while the terminal no longer supplied the carriage return. | Disable the inner dpkg PTY and fancy progress for logged APT, retain a single merged stream, handle line endings according to OPOST/ONLCR and restore termios when the command exits or is interrupted. |
| WLAN disabled | Setup configured neither the regulatory country nor the radio. Unset country, software rfkill and disabled NetworkManager Wi-Fi persisted through the accepted install. | Offer an ISO country in all three profiles, preserve existing valid country choices, call Trixie's raspi-config for country changes, enable WLAN, and verify boot settings and live state. Repair uses the same implementation. |
| Stale kernel plan | The plan printed a static approval notice regardless of the running kernel and installed artifacts. | Inspect firmware selection, image, initramfs, modules, running release, page size and outstanding reboot state before displaying the plan. |
| Duplicate mapping and browse failure | Both selection and execution printed the accepted default mapping. The opener was backgrounded with errors discarded. | Show the default mapping and authorization note once, retain confirmation and destination, check for a graphical session and propagate opener failures. |

The APT diagnosis was reproduced on Niobium with a real local fixture package,
isolated APT state and dpkg root, and a shared terminal pair. With the
pre-correction logger the transaction emitted nine LF bytes without a preceding
CR. With the corrected logger it emitted zero. Unpack and configure messages
each appeared once on screen and once in the log. The terminal attributes
matched their original values afterwards. [APT implementation of dpkg PTY setup](https://github.com/Debian/apt/blob/main/apt-pkg/deb/dpkgpm.cc)

## Automated regression and scope

The complete suite on Niobium ran **435 tests: 434 passed and one was skipped**.
The skipped case requires a native ARM64 kernel with 16 KiB pages and a prepared
Spyder environment. Coverage includes all three profile plans, an approved
international country across first-install reboot and resume, existing-machine
repair, read-only preview, stale plans, unavailable hardware, rfkill and
driver-specific reporting. PTY tests exercise merged stdout/stderr, CR and LF,
exit status 17, interruption and terminal restoration. Share tests cover the
default confirmation, absent graphical session, failed opener and successful
dispatch. The suite also passed the actual LibreOffice catalog round trips.

Temporary work used RAM-backed storage. The 32 GiB workstation mount had
30 GiB free before the suite. No production share or credential was required
for these checks.

| Outstanding acceptance | Status |
|---|---|
| Next-boot WLAN persistence on tr2 | Queued for the next operator-selected boot. |
| Matplotlib QtAgg and interactive Plotly on this installation | Pending graphical acceptance. |
| IMX708 capture | Detection passed. Frame capture remains pending. |
| Physical Raspberry Pi 4 | Pending. |
| NAS file access | Blocked externally. Both tr2 and the workstation could not reach the NAS during acceptance. |
| Corrected full OS upgrade on a physical console | Output verified with real APT/dpkg on Niobium. Repeating an upgrade on tr2 was outside the non-destructive retest. |

The installation and repair commands are in the [unified setup guide](unified-setup.md).

## Files in this correction round

Paths below are relative to `trixie/base/`. Earlier staged catalog-discovery
and profile changes are a separate review in the same working tree.

| Area | Files |
|---|---|
| Keyboard and share commands | `bin/rpi-keyboard`, `bin/rpi-share` |
| Installer and maintenance | `install/setup_rpi.py`, `install/preboot.py`, `install/lifecycle.py`, `install/wlan.py` |
| Package output | `install/diagnostics.py`, `install/pre_profile.sh`, `install/install_rpi_base.sh`, `install/create_rpi_env.sh` |
| Regression tests | `tests/test_installer_terminal.py`, `tests/test_os_upgrade.py`, `tests/test_rpi_keyboard.py`, `tests/test_rpi_preboot.py`, `tests/test_rpi_share_backends.py`, `tests/test_wlan.py` |
| Guides and evidence | `docs/unified-setup.md`, `docs/rpi-share.md`, `docs/tr2-home-acceptance.md` |

## 9 December 2026 laboratory follow-up

The existing HOME installation on tr2 used Raspberry Pi 5, Trixie ARM64,
stock v8 with 4096-byte pages, lab314 Python 3.14.10, Spyder 6.1.8,
spyder-kernels 3.1.7, NumPy 2.5.5 and OpenCV 5.1.0 Qt6. The 8 December
AALTO/CHEM laboratory system ran Spyder 6.1.9. The following observations
are from the HOME device unless identified as earlier laboratory evidence.

| Item | Result and scope |
|---|---|
| RPi01 SSHFS | PASS with real SSHFS/FUSE, a local OpenSSH SFTP transport and a terminal pair. Enter, Ctrl+C, repeated interrupts on a busy mount, retry, transport loss, remount, marker cleanup and preservation of a second live mapping were exercised. Fault-injected mount identity, UID, unmount and receipt errors were covered on the workstation. Production gateway, login and Nemo remain PENDING ACCEPTANCE. |
| RPi02 prefix access | PASS. Eight synthetic ownership, group, ACL, ancestor, link and cache tests ran on the Pi. Two independent full receipts agreed on 122,506 entries before package changes. With Spyder 6.1.9, the live menu file was root:root, mode 0644, and listed once in the spyder-base record. The lab's .bak file was absent both before and after the update. |
| RPi03 WebEngine and Spyder | Standalone default-sandbox renderer FAIL, termination code 31. Its diagnostic process returned 4. In the same real desktop session, Spyder 6.1.9 passed the isolated GUI, IPython kernel restart, Variable Explorer and Plots checks. The combined command returned 1 and reported the standalone limitation. Earlier tracing on tr3 identified a seccomp rejection of clone3. The 8 December lab separately passed formatted NumPy Help. |
| RPi04 display access | PASS for an inaccessible display from SSH and for an authenticated desktop via the logged-in user's service manager. The earlier laboratory authorization failure cleared after reboot. Its precise session history is unknown. |
| RPi05 package update | PASS. The managed update upgraded integrated Spyder from 6.1.8 to 6.1.9, the latest stable conda-forge release at test time. Its compatible kernel was 3.1.7. The plan also restored the missing scientific default structlog 26.1.0. Strict collision checking revealed a duplicate menu action in Conda. Using the installer's desktop launcher avoided that duplicate. A second Update found zero package changes and kept the direct PyTorch request. |
| RPi06 CPU workload | PASS with conda-forge PyTorch and libtorch 2.15.0, CPU build 2. A non-root user ran a matrix product, a linear layer, backward propagation with analytical gradients, shared NumPy memory and OpenCV conversion/filtering. The initial CPU PyTorch solve retained OpenCV, Python, NumPy, Spyder, Abseil and protobuf. It changed only two installed builds, OpenMP mutex 4.5 from GNU to LLVM and OpenBLAS 0.3.34 from pthreads to OpenMP. |
| RPi07 persistent journal | PASS. The vendor configuration selected volatile storage. Repair set persistent storage and a 200M cap. A repeated repair preserved the file inode, modification time and journald PID. After one controlled reboot, the marker from the previous boot and an entry from the new boot were readable directly from the disk journal. The 8 December reboot cause remains unknown. |
| RPi08 startup warning | LIMITED. Importing AsyncSSH 2.24.0 with Cryptography 50.0.2 on tr2 did not reproduce the laboratory warning. The installed AsyncSSH crypto module refers to DSA key interfaces. Startup and kernel checks passed. |

In the updated Spyder IPython console, SciPy solved a NumPy linear system,
OpenCV converted a test image, and CPU PyTorch used the NumPy solution for
backpropagation. The gradient matched the expected pixel values. The test
used a temporary Spyder configuration in the logged-in desktop session.
The installer also added pyfiglet 1.0.4 as the only change in a separate
reviewed transaction. Its Python API ran successfully. Removal unlinked only
pyfiglet and left PyTorch as the sole saved optional request.

The original SSHFS cleanup queried the mount path after interruption. A
broken FUSE mount can reject that query while remaining in the kernel mount
table. The access checker treated group-write bits as ordinary-user access.
The package updater rejected an uninstalled PyTorch request before invoking
the solver because it only recognized existing package owners. The repaired
paths use kernel mount identity, effective access checks and explicit
administrator package selections respectively.

The final Niobium suite discovered 502 tests. 500 passed and two were
skipped. The synthetic inode ownership test requiring UID 0 passed on tr2.
The native 16 KiB test was outside this 4 KiB acceptance. Workstation
fixtures covered profile planning, solver conflicts, changed approvals, ACLs,
SSHFS failure paths and preservation of local journal settings across repairs.

After reboot, the Pi ran Python 3.14.10, NumPy 2.5.5, SciPy 1.18.1, OpenCV
5.1.0, CPU PyTorch 2.15.0, Spyder 6.1.9 and spyder-kernels 3.1.7. Hardware
Python 3.13.18 imported Picamera2 and libcamera. SSH and journald were active,
I²C/SPI device nodes were present and 27 GiB remained available. The reboot
activated the 6.18.65 stock v8 kernel already installed on 6 December, with
4096-byte pages. The previous running version was 6.18.60.

Persistent changes on tr2 were confined to the reviewed scientific packages,
the direct PyTorch selection, installation records, and the managed journal
drop-in and logs. The test SFTP mounts, disposable GUI profile, temporary
package and staging directory were cleaned up. The machine was released for
the next development task.

Owner acceptance still covers AALTO/CHEM access, the signed-in user's normal
desktop profile, formatted Help, Chromium and Wolfram. Sustained transfers,
compute load, thermal stability and long-term journal rotation were deferred.

### Changed implementation and regression coverage

Paths are relative to `trixie/base/`. The project README, changelog and
`docs/unified-architecture.md` track the release and its operation.

| Items | Implementation, tests and operator guides |
|---|---|
| RPi01 | `bin/rpi-share`, `tests/test_rpi_share_disconnect.py`, `docs/rpi-share.md`, `docs/rpi-share-advanced.md` |
| RPi02 | `install/environment_access.py`, `install/installation_state.py`, `install/setup_rpi.py`, `install/lifecycle.py`, `install/update_all.py`, `tests/test_environment_access.py`, `docs/lab314-maintenance.md` |
| RPi03–04 | `install/check_spyder_gui.py`, `install/spyder_runtime.py`, `install/lifecycle.py`, `install/setup_rpi.py`, `tests/test_spyder_runtime.py`, `tests/spyder_gui_acceptance.py`, `docs/spyder-lab314.md` |
| RPi05–06 | `install/lab314_selection.py`, `install/lab314_policy.py`, `install/update_lab314.py`, `install/check_lab314.py`, `install/create_lab314_env.sh`, `install/lifecycle.py`, `install/setup_rpi.py`, `install/update_all.py`, `tests/test_lab314_rolling.py`, `tests/test_rpi_lifecycle.py`, `tests/test_update_all.py`, `tests/spyder_gui_acceptance.py`, `docs/lab314-maintenance.md` |
| RPi07 | `install/journal_policy.py`, `install/lifecycle.py`, `install/setup_rpi.py`, `tests/test_journal_policy.py`, `tests/fixtures/installation-plans-v1.json`, `docs/unified-setup.md` |
| RPi08 | `docs/spyder-lab314.md` documents the visible upstream warning. |

## 10 December 2026 · installer 1.0.3

The two test cards share one Raspberry Pi 5. The tr1 card retained an interrupted
first HOME installation. The tr2 card contains an established HOME installation.
Their SSH host keys belong to their respective OS installations.

| Test | Result |
|---|---|
| tr1, before continuing HOME | **PASS.** Calc recovered with one system registry replacement. The complete package inventory remained identical during repair. A second repair preserved the registry inode and modification time. [Package snapshots, controlled failure and recovery](libreoffice-regression.md) |
| tr1, office desktop after installing Voikko | **PASS.** The primary user's seat0 Wayland session showed working Calc and Writer menu entries and windows. Both reopened saved test documents. The GTK3 plugin, English UI and Finnish Voikko spelling were verified. An additional synthetic user passed these checks in a separate labwc session. |
| tr1, keyboard and terminal | **PASS.** Finnish keycodes produced åäö, shifted letters and AltGr symbols in a GTK entry. A new locked test account inherited the terminal shortcuts. After introducing a conflicting GB user layout, provisioning restored Finnish, preserved the test font and background colour and was idempotent. At fixed window size, LXTerminal's 38 × 158 grid changed to 36 × 140 after zooming in and 47 × 180 after zooming out, then returned to 38 × 158 with Ctrl+0. |
| tr1, scientific environment | **PASS.** Python 3.14.10, Spyder 6.1.9 with spyder-kernels 3.1.7, OpenCV 5.1.0 with Qt6, HDF5/netCDF4 read/write (HDF5 1.14.6), compressed HDF5 append and offline PDF/HTML reporting passed in lab314. Hardware Python 3.13.18 used the system OpenCV 4.10.0, Picamera2 and pyserial 3.5. |
| tr1, HOME continuation | **PASS.** All 13 installation stages completed with the saved choices, including hardware Python, Wolfram, WLAN, persistent logging and the selected share configuration. This invocation took 00:17:39. The completion output identified the installed standalone QtWebEngine build limitation and recommended a reboot. |
| tr1, repeat installation and graphical login | **PASS.** A repeat HOME run completed all 13 stages in 00:01:16. A real logout and login on the same boot started a new Wayland session. Finnish letters, punctuation and AltGr symbols reached the GTK test field. Zoom in, zoom out and reset produced the same terminal grid sizes as before logout. |
| tr1, reboot | **PASS.** The Pi booted the stock 6.18.65+rpt-rpi-v8 kernel with 4096-byte pages. The ordinary user's new Wayland session passed the 15-character Finnish keyboard test. Visible Calc and Writer windows saved and reopened the ODS and ODT samples with GTK3, an English interface and working Finnish Voikko. The management menu's full verification passed in 00:01:11, including the two Python environments, rpi-share and Wolfram. |
| tr2, existing HOME baseline | **PASS.** Before the update, the primary account's graphical Calc and Writer showed their windows, saved and reopened both documents, loaded GTK3, used an English UI and passed Finnish Voikko. The existing terminal shortcuts also passed the real-window grid test. |
| tr2, complete Update All preview | **FAIL** after 00:05:36. The rolling solver proposed 117 package changes in lab314, 57 in the hardware prefix and 45 in base Conda. The integrity check found a locally changed `_sysconfigdata__linux_aarch64-linux-gnu.cpython-314.pyc` in base Conda and stopped before issuing a plan ID. Application of the full transaction was **DEFERRED**. The OS-only update and normal installer reconciliation are separate supported operations. |
| tr2, OS-only update | **PASS.** APT upgraded the 44 reviewed Raspberry Pi OS and Debian packages with no additions or removals. LibreOffice packages stayed at the tested versions. Calc saved and read an ODS as the primary user before the installer requested a reboot. The invocation took 00:01:27. |
| tr2, HOME reconciliation | **PASS.** After reboot, normal setup completed 14 stages in 00:01:34. The original HOME choices retained the existing accounts and scientific environments. The saved share selection had no catalog, which the installer reported as deferred. The primary user's LibreOffice, LXTerminal and personal labwc settings survived the update. |
| tr2, primary and additional desktops | **PASS.** Both accounts saved and reopened graphical Calc and Writer documents with GTK3, an English UI and Finnish Voikko. Both passed Finnish letter/symbol input and zoom in/out/reset. The primary user's LXTerminal and labwc files kept their content, ownership, permissions, inode and modification time. The additional account's first LXTerminal file inherited the package defaults and was owned by the account with mode 0600. It inherited the shared labwc layout without a personal override. |
| tr2, repeat HOME run | **PASS.** The next invocation finished in 00:00:56 with zero dpkg changes. All 590 lab314, 180 hardware and 117 base Conda version/build pairs and all 14 tracked user/system settings matched the preceding run. |
| tr2, functional checks after reconciliation | **PASS.** Calc 26.8.3.1 round-tripped CSV through ODS. CPU PyTorch 2.15.0 gradient calculation, HDF5 1.14.6 and netCDF4 read/write, OpenCV 5.1 Qt6 and Spyder 6.1.9 passed. The separate Python 3.13.18 environment detected the IMX708 camera. SSH, journal, I²C/SPI and SSHFS prerequisites were present. The primary user's running Wayland seat passed the 15-character Finnish input test. A live network share connection was **NOT TESTED**. |
| Workstation and Pi regressions | **PASS.** Niobium ran 528 tests, with 526 passing and two skipped. The root-owned inode case passed separately on tr1. The native ARM64 16 KiB test was **NOT TESTED** on these 4 KiB systems. |
| Complete second clean installation | **NOT TESTED.** The tr1 card was already upgraded and rebooted by the operator. No additional disposable image or medium was supplied. Both assigned cards were preserved. |

Keyboard input used the running seat's XKB keymap and a synthetic GTK text field.
The terminal test loaded the account's keyboard shortcuts into a separate labwc
session and measured a real LXTerminal window. After reboot, zoom in, zoom out
and reset again reproduced the three grid sizes. No physical keystrokes or
personal documents were required for these checks.

An intermediate workstation run timed out during the SSHFS transport-loss
fixture and rejected a temporary directory in the scientific app reinstall
fixture. Both passed in two subsequent full runs. The final run took 11.8 s.
