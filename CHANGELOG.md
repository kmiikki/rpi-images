# Changelog

## v1.0.3 · Raspberry Pi OS Trixie · 2026-12-10

- **RPi11** Check Calc after the OS upgrade and during system provisioning. Recover the verified unmodified image registry that aborts the updated LibreOffice executable. Preserve the old system file and verify the replacement with an isolated Calc document. Add targeted LibreOffice repair and verification to maintenance.
- **RPi09–10** Report the standalone QtWebEngine limitation for the affected installed build. Show installation stages, package resolution and elapsed time for the current invocation. Keep developer acceptance instructions in the test documentation.
- **RPi12–13** Apply the selected keyboard layout consistently in the desktop and console. Provision LXTerminal zoom shortcuts for supported desktop accounts and preserve unrelated terminal preferences.

## v1.0.2 · Raspberry Pi OS Trixie · 2026-12-09

- Disconnect installer-managed SSHFS mappings through the same verified normal unmount on Enter and Ctrl+C. Busy mappings support retry.
- Audit shared Python prefixes using ownership, effective group membership, POSIX ACLs, parent directories and link targets.
- Report the standalone QtWebEngine renderer and Spyder GUI/console results separately. Give desktop session guidance when X11 authorization fails.
- Manage optional native lab314 packages through a reviewed conda-forge transaction and retain direct package selections. Include ARM64 CPU PyTorch. Lab314 updates resolve stable Spyder and its kernel against Python 3.14 and OpenCV 5.1.0.
- Reconcile bounded persistent journald storage and verify a current-boot entry on disk across GENERAL, HOME and AALTO.

## v1.0.1 · Raspberry Pi OS Trixie · 2026-12-08

- Align lab314 with the Scientific Python 0.9.6 conda-forge defaults on ARM64. Add structlog and explicitly request CPU Arrow, GPL FFmpeg and HDF5.
- Keep Spyder in lab314 and OpenCV in the 5.1 Qt6 series. Resolve HDF5 through the compatible package builds. Ordinary maintenance retains installed builds when adding defaults.
- Isolate Python startup in the lab314 prefix and verify actual import paths, HDF5 append and compression, PySerial loopback, structured JSON logging, Qt and scientific kernels.
- Record ARM64 compatibility results and the remaining Raspberry Pi 5 owner checks in the lab314 maintenance guide.

## v1.0.0 · Raspberry Pi OS Trixie · 2026-11-27

- Add ReportLab, pypdf and Jinja2 to all lab314 profiles, with offline PDF and HTML generation in functional verification. Existing installations can reconcile missing defaults in place.
- Keep targeted Conda repairs from reinstalling unchanged packages used only to constrain the solve.
- Recommend a final manual reboot after successful installation in each profile.

- **A01–A03** Prompt for the hostname before approval, identify accounts before password entry and resume with approved WLAN and installation settings after reboot.
- **A04** Show Wolfram package size, free disk space and license terms before installation. Accept the Raspberry Pi package's fractional installed size and require explicit approval for package changes covered by the terms.
- **A05** Document how to load FI/SE LXTerminal zoom bindings in a separate window during the current desktop login.
- **A06** Offer personal and shared Chromium policies in every profile. Shared mode keeps the regular browser profile and uses the keyring-free backend with password saving disabled. AALTO defaults to shared. GENERAL and HOME default to personal.
- **A07** Use vendor desktop entry IDs and icons for the Mathematica GUI and Wolfram CLI. Hide additional package and Raspberry Pi entries for the same launch commands.
- **A08** Report SSH policy, service state, startup state and socket activation separately. Default HOME to keeping its current SSH settings.
- **A09** Enable and generate required regional locales and supported SSH-forwarded locales while preserving language and numeric defaults. Provide targeted repair and verification for existing installations.
- Document the scope of Raspberry Pi CSI camera acceptance, the Scientific Imaging integration and the standalone QtWebEngine limitation.
