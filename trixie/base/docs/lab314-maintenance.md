# lab314 installation, updates and recovery

## Policy and package ownership

**Lab314 is a continuously maintainable, modern Scientific Python environment for research, not a permanently frozen software distribution.**

New unified installations resolve Python 3.14, the scientific libraries,
OpenCV 5.1 Qt6, Spyder and its kernel in one conda-forge lab314 prefix.
Miniforge uses its libmamba-backed `mamba` when available for creation and Conda
for the established maintenance transactions. The direct requests live in
`config/lab314/requirements.json`. The solver selects matching ARM64 builds
of HDF5, h5py and netCDF4. Spyder's installed metadata supplies the
compatibility range for its IPython kernel.

### Scientific Python 0.9.6 comparison

The reference is [Scientific Python commit 10fbcc8, default manifest](https://github.com/kmiikki/scientific-python/blob/10fbcc8b49b4206ccc5ea578c02cf1a57e9132eb/shared/science-release.default.json).
Lab314 already requested h5py and PySerial. v1.0.1 adds structlog and makes
the CPU Arrow and GPL FFmpeg variants explicit. HDF5 is also requested
directly so the native runtime can be checked with both Python bindings.

| Difference | Rationale |
| --- | --- |
| Lab314 also requests tifffile, gmpy2, Rtree, Formulaic, NetworkX and PySimpleGUI | Retains the existing lab314 image, math, GIS, modeling, graph and GUI package defaults. |
| Lab314 explicitly requests packaging, HDF5 and spyder-kernels | Retains the helper and kernel as direct requests and names the HDF5 runtime explicitly. The integrated Spyder metadata constrains the kernel. |
| Science requests the CPython 3.14 ABI by build string. Lab314 requests Python 3.14 with `python-gil`. | Both select the regular CPython ABI. The ARM64 solve selected `python_abi 3.14 9_cp314`. |
| Lab314 keeps OpenCV in the 5.1 Qt6 series. Science requests Qt6 across OpenCV 5.x starting at 5.1. | The Pi acceptance target is OpenCV 5.1. Its Qt6 HighGUI and Spyder's current PyQt5/QtWebEngine bindings coexist in lab314. |
| Lab314 uses Miniforge, standard Conda activation and the Raspberry Pi launcher. | The existing shell, desktop and lifecycle entry points use the same named prefix. |

MI48 USB, pysenxor, pysenxor-lite and Thermal Capture are portable components
outside the default package set. The optional Raspberry Pi hardware prefix
keeps its existing Picamera2, libcamera and system OpenCV integration.

### ARM64 HDF5 compatibility

The December 2026 conda-forge ARM64 solve selected OpenCV 5.1.0 Qt6 build 600,
Qt 6.12.0, Spyder 6.1.9 with QtWebEngine 5.15.15, HDF5 1.14.6, h5py 3.16.0
and netCDF4 1.7.5. The same complete manifest with HDF5 2.x was unsatisfiable.
OpenCV 5.1 Qt6 build 601 solved with HDF5 2.2.0 when the Spyder request was
omitted from the diagnostic solve. The HDF5 2.2.0 case also solved with Spyder
when the OpenCV request was omitted. On ARM64, build 601 pulls a newer
native dependency set that conflicts with the integrated Spyder build's Qt5
stack, including zstd. The omitted-package cases are diagnostic only.

The default keeps the complete integrated environment. HDF5 follows the
packages' ABI requirements and carries no installer version pin. Routine
maintenance refuses a downgrade of the graphics stack or HDF5. A targeted
OpenCV migration still displays and requires approval for the exact transaction.
The ARM64 environment passed the headless data, OpenCV, Spyder and Jupyter
checks in QEMU user-mode emulation with 4 KiB pages.
For exchanging HDF5 data, check the writer's format bounds and the recipient's
runtime. Files written with `libver='latest'` on HDF5 2.x may need 2.x to read.

Run the solver matrix from the repository root with Micromamba available:

```sh
python3 -B trixie/base/tests/check_lab314_arm64_solve.py
```

[Scientific Reporting and Document Generation](scientific-reporting.md) is
part of the maintained manifest. ReportLab, pypdf and Jinja2 use the same
Conda-forge resolution as other direct requirements on native lab314.

Older lab314 environments retain their original ownership. They use Conda for
Python and native dependencies and PyPI/piwheels for the scientific wheels.
When maintained with their legacy IDE workflow, the kernel constraint comes
from the external IDE. The unified installer keeps an existing valid prefix
and reports a missing integrated IDE as deferred. To migrate, create and test a
new integrated environment at a vacant prefix before replacing or retiring an
old environment through an explicit backup and recovery decision.

The November 2026 inputs (`conda-linux-aarch64.txt`, `wheels.txt`, `packages.json`,
`SHA256SUMS`) are **historical snapshot inputs**, retained without modification.
They are not normal requirements. They describe 23 Conda artifacts and 144
wheels, exposing 145 Python distributions; pip is Conda-owned in that snapshot.
Normal verification no longer requires those exact 145 versions. Snapshot
verification still does. A restored historical kernel may require the matching
historical IDE; exact snapshot verification deliberately does not rewrite it
to match a newer selected IDE.

## Installation and verification

From `trixie/base/install`, on a new or already compatible prefix:

```sh
sudo bash create_lab314_env.sh
bash verify_rpi_lab314.sh
```

For ordinary installation, use the unified installer. It keeps valid existing
prefixes and reconciles missing manifest defaults. This operation rejects a
plan that would replace installed packages. Missing h5py, structlog and
PySerial use conda-forge, including on historical mixed prefixes. Legacy
wheel maintenance requires a reviewed plan and explicit `--allow-legacy-wheels`.
The add-only wheel path verifies exact URLs and SHA-256 values. Use separately
reviewed maintenance if installed dependencies must change.

### Shared-prefix write access

Privileged maintenance checks the scientific prefix and the Conda runtime
with the system Python before running the package solver. Root must own the
installed payload and its ancestor directories. Conda packages can contain
root:root files with mode 0664. Group write is accepted when the local NSS
account database establishes that only UID 0 holds GID 0 as a primary or
supplementary group. External or unrecognized identity providers require
administrator review. World write, ownership by another UID, and effective
write access through another group or named ACL entry fail the check. The
audit also examines inherited default ACLs on directories and the effective
ACL mask. Use `namei -l PATH` and `getfacl -p PATH` on the reported path
and its parents to locate the grant.

The audit checks each component of a symbolic link target, including directories
where a name could be replaced. Directory links must refer to an audited
subtree. Hard-linked package cache entries share their installed inode's
permissions and ACL. Maintenance with a private Conda cache can skip the
base cache contents while still checking every installed alias. The audit
reads metadata without changing file permissions, owners or package files.

On the test Pi, the Conda record for `spyder-base` 6.1.9 includes
`Menu/spyder-menu.json` once. The file was root:root, mode 0644. The
installer's desktop reconciliation creates no backup of this menu definition.
The `.bak` seen on the laboratory machine was absent both before and after the
test Pi update. Its origin on the laboratory machine remains unconfirmed.
Inspect the local package record and any administrator changes before deciding
whether to remove a pre-existing backup.

### Python isolation

The prefix-local `pyvenv.cfg` disables the user site before Python reads
startup `.pth` files. Conda activation and `conda run` clear inherited
`PYTHONPATH`, `PYTHONHOME` and `PYTHONUSERBASE`, disable the user site and
give the environment's Jupyter paths priority. Deactivation restores the
caller's variables. The managed Spyder launcher and `envrun lab314` clear
the same inputs in their child processes. A direct `bin/python` invocation
honors explicitly supplied Python environment variables. Invoke it with
`-Es` to ignore them and retain script-local imports.

Installation and updates preserve conflicting administrator files for review.
Verification reports actual resolved module paths and the mapped HDF5
shared library. It exercises Python startup with synthetic shadow modules and
a user-site `.pth` file, launches the integrated Spyder and default Jupyter
kernels, and checks HDF5 default and latest format bounds, dataset append,
gzip, shuffle, Fletcher32, structlog JSON and the PySerial software loopback.

### Raspberry Pi 5 owner acceptance

The 9 December v1.0.2 follow-up passed the scientific stack and isolated
Spyder console on a HOME Raspberry Pi 5. The normal desktop and AALTO/CHEM
checks below remain **PENDING ACCEPTANCE**.
[Physical results](tr2-home-acceptance.md#9-december-2026-laboratory-follow-up)

1. Get the GitHub `main` checkout. In `trixie/base/install`, run
   `bash setup-rpi.sh --version` and `sudo bash setup-rpi.sh` with the usual
   profile. Follow any reported reboot requirement.
2. Run `bash verify_rpi_lab314.sh --science-only --require-spyder --require-opencv-target`. Confirm
   the imports and mapped HDF5 library come from `/opt/lab314` or the
   lab314 prefix selected during installation.
3. Open **Spyder (Scientific Python)** from the desktop. In its IPython
   console run `import site, sys, cv2, h5py, structlog, serial; print(site.ENABLE_USER_SITE, sys.prefix, cv2.__file__, h5py.__file__)`.
   Expect `False` and lab314 paths. Restart the kernel once, open formatted
   Help and check one OpenCV HighGUI window on the desktop.

### Upgrade OpenCV 5.0.0 to 5.1.0

From `trixie/base/install`, preview the transaction, then run the same command
without `--plan` to review and approve it.

```sh
sudo bash setup-rpi.sh --manage --action update --component lab314 --package opencv --plan
sudo bash setup-rpi.sh --manage --action update --component lab314 --package opencv
```

The plan lists every package to be replaced, including an HDF5 downgrade and any
build changes for `h5py` and `netCDF4`. If the package plan changes after approval,
the installer stops before applying it. Verification checks OpenCV 5.1.0 and
Qt6, reads and writes HDF5 and NetCDF files, and checks the Spyder kernel.
The lifecycle record keeps the resulting versions. The update is limited to
`/opt/lab314`.

Before updating an environment that has written files with HDF5 2.2's latest
format, retain an external backup and check representative files read-only with
HDF5 1.14.6. Some newer-format files may require the newer runtime for reading.

### Other maintenance

For direct component maintenance, rerunning `create_lab314_env.sh` updates an
existing environment to the latest compatible packages. A current environment completes without
reinstalling its packages. Neither case recreates the prefix or resets user
configuration. No OS upgrade or unattended action is part of this command.
An incomplete or incorrectly selected prefix is rejected without replacement.
Take the external backup described below before rerunning an existing environment.
Operations that change packages retain records in a `.lab314-update.*` directory
next to the target prefix. Temporary caches are removed. If an update fails after
the package transaction was prepared, the records
remain for diagnosis. This is not an automatic transactional rollback.

The same installer supports targeted maintenance, without a separate normal
update workflow:

```sh
sudo bash create_lab314_env.sh --package numpy --package scipy
# Preview an existing environment's full update without applying it:
bash create_lab314_env.sh --plan
```

Internally these operations reuse `update_lab314.py` for dependency plans,
ownership protection and verification. That helper is also exposed below for
explicit plans, security version requirements and independent IDE maintenance.

To reproduce the old accepted set in a **new vacant prefix**, explicitly select:

```sh
sudo bash create_lab314_env.sh --snapshot --prefix /absolute/new/lab314-snapshot
bash verify_rpi_lab314.sh --snapshot --prefix /absolute/new/lab314-snapshot
```

Snapshot installation verifies the shipped SHA256SUMS, uses the explicit Conda
artifact hashes and pip `--require-hashes --no-deps`, and runs the original exact
contract checks. Merely running the normal installer never restores this snapshot.
A snapshot can contain historical vulnerable versions; select it deliberately
for reproduction/recovery, not as the default response to a security advisory.

Normal verification checks Python series, required distributions, dynamic
Spyder compatibility, imports, isolation, GUI-capable OpenCV and `pip check`.
The native layout also checks an offscreen HighGUI window, Qt/PyQtWebEngine
loading and an actual IPython kernel. The existing scientific/geometry/file/video
functional checks remain. Normal functional verification includes headless
PDF and HTML generation. Legacy wheel builds retain their font checks.
The new update command runs normal functional verification after applying an
update. Display/Spyder GUI interaction still needs the existing manual acceptance.

### 16 KiB kernel verification

Raspberry Pi 5 uses 16 KiB pages with its default kernel. On a Debian ARM64
16 KiB QEMU guest, the original detached Jupyter client reported the kernel had
died while the process was still running. The updated check uses Jupyter's local
kernel manager to check process liveness directly. It captures the kernel's
stderr, stdout and return code or terminating signal on failure.

The allocator warning was reproduced independently on the same guest by
importing PyArrow with Conda-forge `libarrow` build `26.0.1-hb5aa228_8_cpu`.
That library embeds a private jemalloc. PyArrow successfully allocated memory
with its default mimalloc and with `ARROW_DEFAULT_MEMORY_POOL=system`.
The private jemalloc message can still appear when the library loads. On large-page
ARM64, verification uses the system pool if Arrow would otherwise use jemalloc.
For scripts that explicitly select jemalloc, use the system pool instead.
Apache Arrow's separate PyPI `26.0.1` wheel for CPython 3.14 and manylinux
AArch64 also allocated successfully on 16 KiB pages. That wheel exposes mimalloc
and the system pool. Keep the Conda packages in the existing lab314 installation.

Run the read-only kernel diagnostic on the existing prefix:

```sh
/opt/lab314/bin/python -IB check_lab314.py --prefix /opt/lab314 --kernel-only
```

To run the native regression on a 16 KiB ARM64 host or guest, use the target
Python from the repository root:

```sh
LAB314_ARM64_16K_PREFIX=/opt/lab314 /opt/lab314/bin/python -B -m unittest discover \
  -s trixie/base/tests -p test_lab314_kernel.py -v
```

## Manage direct optional packages

On a native ARM64 Scientific Python installation, open **Manage optional
Scientific Python packages** in `sudo bash setup-rpi.sh --manage`. The menu
can list installed Conda and pip packages, add a conda-forge request, update
it, remove it, or forget the request while keeping its files. Enter several
names separated by spaces to review them together. All commands below run
from `trixie/base/install`.

```sh
sudo bash setup-rpi.sh --manage --action packages
sudo bash setup-rpi.sh --manage --action add --package simplejson --plan
sudo bash setup-rpi.sh --manage --action add --package simplejson
sudo bash setup-rpi.sh --manage --action update --component lab314 --package pytorch --plan
sudo bash setup-rpi.sh --manage --action update --component lab314 --package pytorch
sudo bash setup-rpi.sh --manage --action remove --component lab314 --package simplejson
sudo bash setup-rpi.sh --manage --action forget --package simplejson
```

The update form for PyTorch also adds it when absent. Repeat `--package NAME`
for multiple optional packages. Preview includes every changed version and build.
For unattended approval use `--yes --expect-plan ID` with the printed
`CONDA PLAN TOKEN`. A changed transaction requires a new review. Close
applications using the environment before applying. Removal uses the existing
`REMOVE` confirmation. It checks declared Python requirements, including pip
consumers and Conda distribution aliases, and rejects collateral removals.
External scripts with undeclared imports need operator review. **Forget** keeps
the package available for those scripts.

The installer saves direct names in `lab314_packages` in the private
`/var/lib/rpi-images/installation.json` after a successful operation.
Dependencies remain installed as required by the solver and have no direct
selection entry. Install, reconciliation, targeted repair and whole-environment
updates reuse the saved list. Reconciliation restores missing requests only
when the solver can keep existing builds. Packages needed by the standard
scientific environment stay under the base manifest. Optional additions use
conda-forge. Existing pip distributions retain their owner and use the explicit
wheel maintenance procedure below.

PyTorch uses conda-forge's `linux-aarch64` CPU build with the installed Python
3.14 ABI. The solver keeps the current OpenCV 5.1 version and its Qt6 variant.
It can select compatible dependency upgrades and threading providers, including
OpenMP-enabled OpenBLAS. The preview includes any scientific defaults missing
from an earlier installation. It displays the resulting changes and rejects
downgrades, removals without replacement and pip ownership conflicts. The
offline transaction must match the reviewed versions and builds before Conda
installs it. The PyTorch and libtorch build
records are checked for the CPU variant. CUDA packages are rejected.

Lab314 Update, including a targeted PyTorch update, and Update All look up the
stable Spyder versions available for ARM64 on conda-forge. An installation with
integrated Spyder requests the newest supported stable candidate and resolves
its kernel in the same transaction. If a candidate cannot be solved, the
installer reports its constraint conflict and tries the next stable release.
Candidate versions and exact transaction builds apply only to that operation.
A scientific installation without an integrated IDE keeps its separate layout.
Desktop users can see Spyder's normal update notifications. An administrator
applies updates to the shared environment through the installer.

The installer supplies the integrated desktop launcher. When updating Spyder
it disables Conda's duplicate shortcut action for that transaction. The package
file and collision checks still run. A historical whole-prefix removal conflict
continues to block recursive deletion. Update All checks current access rights,
the affected Conda files and the offline transaction independently.

## Identify ownership, then update a selected package

Run the updater with the **target lab314 Python**, not system Python or base:

```sh
/opt/conda/bin/conda list -p /opt/lab314
/opt/lab314/bin/python -m pip show urllib3
```

Conda metadata is authoritative. The updater checks actual Conda file ownership,
not just pip's listing (pip also lists Conda-installed Python distributions).
It refuses unknown ownership. Conda-owned Python distributions are frozen only
as temporary pip-solver constraints to prevent pip replacing Conda files; these
are not permanent dependency-policy pins.

Plan a pip-owned package update and then explicitly apply it:

```sh
/opt/lab314/bin/python -IB update_lab314.py --package urllib3
sudo /opt/lab314/bin/python -IB update_lab314.py --package urllib3 \
    --allow-legacy-wheels --apply --record-dir /absolute/new/update-records
```

Set `--record-dir` to a new directory outside the environment whose parent exists.
The apply examples require a backup as explained below. `--package` may be
repeated for a selected set, e.g. NumPy and SciPy. The default pip strategy is
`only-if-needed`: selected packages and required dependency changes, not an
unrestricted upgrade of the environment. `--no-deps` offers a package-only pip
operation, followed by the same consistency verification; it is not appropriate
if the fixed release requires new dependencies.

For the snapshot's **Conda-owned pip**, use the same ownership-aware command:

```sh
/opt/lab314/bin/python -IB update_lab314.py --package pip
sudo /opt/lab314/bin/python -IB update_lab314.py --package pip \
    --apply --record-dir /absolute/new/pip-update-records
```

This invokes Conda for pip, not `python -m pip install --upgrade pip`. Conda uses
`--freeze-installed` plus the Python-series constraint. If a dependency also
needs updating, name that existing Conda package explicitly as another
`--package`. The solver may reject the request rather than change frozen
unrelated packages. New Conda dependencies are allowed only after downloading their file manifests
into a temporary cache and rejecting collisions with pip-owned files, including
Conda/PyPI name aliases. A plan crossing an ownership boundary is rejected,
rather than silently converting an installed pip distribution to Conda ownership.
Conda package removals without replacement are rejected as well.

The reviewed plans are applied using the selected exact versions (and Conda
builds), with dependency resolution disabled at apply time to avoid a second
unreviewed solve. These are temporary operation plans, not regenerated snapshot
locks. State records and the plans are saved before changes. Updates are **not
transactional** and verification failure does not automatically restore files.

Only an explicit `--all` requests the whole environment:

```sh
/opt/lab314/bin/python -IB update_lab314.py --all
sudo /opt/lab314/bin/python -IB update_lab314.py --all \
    --apply --record-dir /absolute/new/full-update-records
```

The normal Raspberry Pi installer rerun keeps installed scientific package
versions. Use `sudo bash setup-rpi.sh --manage` and **Update All** for routine
package maintenance. For targeted requests, the existing
forward dependency closure may change. Other installed packages contribute
only their declared dependency ranges to the temporary pip constraints. Their
installed versions are not frozen. For example, an installed reverse-dependent
Numba requirement may constrain a NumPy-only update; select both packages or
review a full update in the maintenance interface. A full update removes
those old pip-side constraints because all pip-managed packages are selected.

There are no unattended updates and no operations against `/opt/rpi`, the base
Conda prefix or the Scientific Imaging application installation.

## Security update scenario

Identify the affected installed version and its manager first. Set
`FIXED_VERSION` from the actual advisory; the example does not assert a specific
release is a security fix:

```sh
/opt/lab314/bin/python -m pip show urllib3
/opt/lab314/bin/python -IB update_lab314.py --package "urllib3>=${FIXED_VERSION}"
sudo /opt/lab314/bin/python -IB update_lab314.py \
    --package "urllib3>=${FIXED_VERSION}" --allow-legacy-wheels --apply \
    --record-dir /absolute/new/security-update-records
```

For a Conda-owned package, the same command selects Conda automatically; include
required existing Conda dependencies explicitly if the frozen solve needs them.
Incompatibility fails clearly rather than silently relaxing Python/Spyder
requirements. Neither the update nor subsequent normal verification requires
rewriting the 145-distribution historical snapshot. For a lasting advisory rule,
record the technically justified minimum requirement as a key in the maintained
direct package policy, documenting the
advisory. This is a small policy edit, not a transitive snapshot regeneration.
New normal installs resolve
current compatible versions rather than forcing the old snapshot.

## Spyder IDE and kernel maintenance

For a current integrated lab314, use the normal Conda-owned update route.
For example, `create_lab314_env.sh --package spyder --plan` previews changes
to the IDE and its dependencies in that environment.

### Legacy external IDE maintenance

Older mixed Conda/pip environments can maintain a separate, administrator-chosen
IDE prefix. Existing APT or external IDE installations retain their own
lifecycle.

```sh
IDE_PREFIX=/absolute/administrator/chosen/spyder-ide
/usr/bin/python3 update_lab314.py --ide-prefix "$IDE_PREFIX"
sudo /usr/bin/python3 update_lab314.py --ide-prefix "$IDE_PREFIX" \
    --apply --record-dir /absolute/new/ide-install-records
# Launch the actual application directly, without a wrapper:
"$IDE_PREFIX/bin/spyder"
```

The command creates a missing IDE prefix or updates an existing wholly
Conda-managed IDE to the latest stable compatible release offered by the chosen
conda-forge channel. The selected channel must carry the desired stable release;
there is no hardcoded IDE or Python version in this IDE request. Existing
pip-modified IDE environments are rejected for separate ownership review.
Do not use the scientific environment's --all to update this IDE.

Rerun the same `--ide-prefix` operation for future IDE updates. Its dependency
changes remain inside that IDE prefix. The existing APT IDE can still be
maintained independently with its original APT method when an appropriate
candidate is available; no APT upgrades were performed during development.

Explicitly choose the IDE interpreter for kernel compatibility, then update only
the kernel and its required dependencies:

```sh
export LAB314_SPYDER_PYTHON="$IDE_PREFIX/bin/python"
/opt/lab314/bin/python -IB update_lab314.py --package spyder-kernels
sudo env LAB314_SPYDER_PYTHON="$LAB314_SPYDER_PYTHON" \
    /opt/lab314/bin/python -IB update_lab314.py --package spyder-kernels \
    --apply --record-dir /absolute/new/spyder-kernel-update-records
# Or use the same scientific installer for that targeted operation:
sudo env LAB314_SPYDER_PYTHON="$LAB314_SPYDER_PYTHON" \
    bash create_lab314_env.sh --package spyder-kernels
```

A successful apply saves an explicitly selected IDE interpreter in the target's
`.lab314-ide.json` maintenance record. Later ordinary installer runs and normal
verification read that choice and the IDE's current metadata. An explicit
`LAB314_SPYDER_PYTHON` overrides it; with neither a saved choice nor an override,
APT `/usr/bin/python3` is the fallback. Selecting that fallback explicitly is
an administrator decision, not a silent downgrade. No personal shell startup
files, global PATH or existing application paths are rewritten.

The acceptance scenario changes IDE metadata from Spyder 6.0.5's
`spyder-kernels>=3.0.3,<3.1.0` to Spyder 6.1.8's
`spyder-kernels>=3.1.0,<3.2.0`. Kernel 3.1.7 is accepted under the latter;
3.0.5 is rejected there, and 3.2.0 is also rejected. These are test examples,
not installation pins. Required kernel dependencies may change; unrelated
NumPy/SciPy/OpenCV upgrades are not requested. No environment rebuild, freezing
of the whole stack or snapshot relocking is needed.

**ARM64 verification:** a real Conda dry-run on Trixie ARM64 resolved Spyder
6.1.8, spyder-kernels 3.1.7, Python 3.14.10, Qt 5.15.15, PyQt and PyQtWebEngine
5.15.11 from conda-forge (318 package links). These are observed solve results,
not permanent pins. Only temporary metadata was downloaded into `/dev/shm`,
and it was cleaned. No IDE was installed and no new IDE GUI acceptance is
claimed. The three distinct maintenance operations are covered by isolated tests.

## Recovery

Before applying updates, close Spyder kernels, recording jobs and other users
of the prefix. Take a complete backup to an administrator-selected location
outside it, preserving permissions, symlinks and extended attributes. For example:

```sh
sudo tar --acls --xattrs --numeric-owner -cpf /absolute/backup/lab314-before.tar \
    -C /opt lab314
```

The updater's JSON/explicit/freeze records are diagnostics, **not** a full backup
or a guaranteed pip rollback recipe. If an update fails, stop consumers, preserve
the failed prefix, and restore the complete archive into the vacant **original
absolute prefix** `/opt/lab314`. Verify it before restarting users. Do not treat
a renamed Conda environment as relocatable. Conda revision rollback alone does
not undo pip changes. Do not overwrite working or failed prefixes blindly.
An optional snapshot rebuild is a separate deliberate recovery choice, not an
automatic fallback. Old backups and historical reports are retained.

## Scope and references

No production environment or IDE was updated during development. Tests use
isolated fixtures and mocked package-manager operations; no full environment
reinstallation or scientific hardware regression was run.

The package-manager behavior used here is documented by
[pip install](https://pip.pypa.io/en/stable/cli/pip_install/) and
[Conda install](https://docs.conda.io/projects/conda/en/stable/commands/install.html).
Spyder's [installation guide](https://docs.spyder-ide.org/current/installation.html)
describes separate IDE and external-kernel environments.
