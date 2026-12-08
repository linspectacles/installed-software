# Installed Software

**Expose. Explore. Explain.**

Installed Software is a read-only, explicit-scan software inventory combining distribution packages, Flatpak applications, Snap packages and AppImages discovered in configured folders.

Current release: **0.1.3**

Repository: <https://github.com/linspectacles/installed-software>

<p align="center">
  <a href="https://github.com/linspectacles/linspectacles/blob/main/screenshots/applets/installed-software.png">
    <img
      src="https://raw.githubusercontent.com/linspectacles/linspectacles/main/screenshots/applets/installed-software.png"
      alt="Installed Software screenshot"
      width="900"
    >
  </a>
</p>

## Overview

Installed Software answers a focused question: **what software is visible through the supported package/application sources on this system?**

The applet reports information available from its documented Linux sources. Data that is unavailable, restricted, or not reported by those sources remains explicitly unavailable rather than being inferred.

## Highlights

- Distribution-package inventory using the native RPM, dpkg or pacman backend selected for the system.
- Rich local package metadata is retrieved asynchronously when a package is selected and cached until the next scan.
- Flatpak application inventory when `flatpak` is available.
- Selected Flatpaks expose runtime and SDK details, installed runtime matches, sandbox permissions, user/system and global/application overrides and current-user portal permission records.
- Snap package inventory when `snap` is available.
- Recursive AppImage discovery inside user-configured search folders.
- AppImage architecture read from the ELF header where available, with conservative name/version inference from filenames.
- Scanning is explicit rather than hidden background package discovery.
- AppImage search folders are configurable and unreadable/missing folders are skipped.
- **Documentation... / F4** discovers and reads locally associated documentation for the selected entry, on demand; no network or privilege is used.

## Data sources and acquisition

- `/etc/os-release` plus available native package-manager command/database information.
- `rpm -qa ...`, `dpkg-query -W ...`, or `pacman -Q` depending on the detected system.
- `flatpak list --app ...` where available.
- `snap list` where available.
- On-demand native package details from `rpm -qi`, `rpm -q --requires`, `rpm -q --provides`, `dpkg-query -s` or `pacman -Qi`; locally installed Snap metadata from `snap.yaml` where readable.
- On-demand Flatpak details from `flatpak info` (including `--show-runtime`, `--show-sdk`, `--show-extensions` and `--show-permissions`), `flatpak list --runtime --all`, `flatpak override --show` and `flatpak permission-show`.
- Configured folders for `.AppImage` discovery.
- On-demand local documentation: `rpm -qd` (with a selected-package identity check), `dpkg-query -L`, `pacman -Ql`, selected Flatpak deployment via `flatpak info --show-location`, mounted Snap revision documentation directories, or exact-name AppImage companion files.

The initial scan builds the inventory only. Additional local metadata is requested asynchronously on selection, cached for the current scan and refreshed after Scan Again; these lookups do not initiate network queries. Flatpak-reported permissions, user/system overrides and portal permission records are separate evidence, not proof of the complete effective permissions of a running sandbox.

Optional package-manager tools provide only their own package inventories or selected-package metadata and documentation; they are not silent substitutes for unrelated sources.

## Interface

Installed Software follows the LinSpectacles inventory + **Metadata Details** pattern where applicable: an acquired inventory remains separate from the details for the selected record, and search/filter controls operate on the data the applet has actually collected.

The dedicated **Documentation...** button reads only local documentation attributable to the selected installed entry: package-owned files or files within its local deployment; AppImage companions are labelled as associated, not verified package-owned. Plain text, compressed text, HTML (text-only) and local manual pages can be viewed internally; PDFs are listed when found but cannot be displayed by the built-in text viewer. Missing documentation is not evidence that none exists. Documentation is not scanned as part of the initial inventory.

**Options** provides **AppImage Folders**, **Appearance**, **Sources**, **Export**, and **About**.

## Read-only and scope boundaries

Installed Software inventories software; it does not install, remove, update or modify packages or applications. AppImage discovery is intentionally folder-based because AppImage has no authoritative system-wide installed-package database.

## Useful keyboard shortcuts

| Command | Shortcut |
| --- | --- |
| Show / hide Metadata Details | `F3` |
| Toggle Horizontal / Vertical details | `Ctrl+L` |
| Scan / refresh inventory | `Shift+F5` |
| Options | `Ctrl+/` |
| Documentation | `F4` |
| Focus search | `Ctrl+F` |

## Running from source

The supplied source is directly runnable on Linux. The Python-side requirements are:

- Python 3.10 or newer (with a compatible PyQt6 installation).
- PyQt6 for the graphical interface.

Create a local virtual environment if you do not already have the required Python packages in the environment you want to use:

The standalone launcher imports the `linspectacles_installed_software` package. If your extracted source folder has a different name (for example, `installed-software-main` after downloading from GitHub), rename it to `linspectacles_installed_software` first. Run the following commands from its parent directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install PyQt6
python3 linspectacles_installed_software/standalone.py
```

## LinSpectacles Hub

This applet can run independently, but it can also be installed and used inside **[LinSpectacles Hub](https://github.com/linspectacles/linspectacles-hub)**.

LinSpectacles Hub is the optional workbench for the LinSpectacles applet family. It provides shared applet discovery, navigation and management while each inspector remains independently runnable.

To install a portable or user applet through the Hub, open **Configuration... → Applets** and add the applet ZIP. Once discovered, the applet can be enabled and opened from the Hub navigation.

System-installed applets are discovered by the Hub from its system applet store and remain managed by the system package manager.

## Source layout and LinSpectacles integration

The applet source is contained in:

```text
linspectacles_installed_software/
├── __init__.py
├── applet.json
├── LICENSE
├── README.md
├── standalone.py
└── installed_software/
    ├── __init__.py
    ├── _documentation.py
    ├── _package_metadata.py
    ├── _support.py
    ├── applet.py
    └── icon.png
```

`applet.json` defines the applet's LinSpectacles identity and integration metadata. `standalone.py` provides direct standalone launching, while the applet entrypoint allows the same inspector to run inside LinSpectacles Hub.

## Configuration

The applet saves Metadata Details layout and Metadata Details visibility. AppImage search folders are saved in `applet-config.json` at the applet root when that location is writable.

Persisted UI state does not grant the applet permission to modify the inspected Linux subsystem.

## License

GNU General Public License v3.0 or later. See [`LICENSE`](LICENSE).

## Links

- LinSpectacles organisation: <https://github.com/linspectacles/>
- LinSpectacles Hub: <https://github.com/linspectacles/linspectacles-hub>
- LinSpectacles Fedora COPR: <https://copr.fedorainfracloud.org/coprs/brunonlinespace/linspectacles/>
- Repository: <https://github.com/linspectacles/installed-software>
- Issues: <https://github.com/linspectacles/installed-software/issues>

<p align="center">
  <a href="https://github.com/linspectacles/installed-software">
    <img
      src="installed_software/icon.png"
      alt="Installed Software"
      width="256"
    >
  </a>
</p>
