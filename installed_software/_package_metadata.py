"""Read-only, on-demand metadata retrieval for an existing software inventory row.

Only consulted after explicit row selection.  Never invoked during the inventory
scan, never runs package executables, never uses a shell or a network query.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path


# These package-manager commands inspect *installed/local* records only.
_TIMEOUT_SECONDS = 12


def _run_local(argv):
    if not shutil.which(argv[0]):
        raise RuntimeError(f"{argv[0]} is not installed")
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, errors="replace",
            check=False, timeout=_TIMEOUT_SECONDS, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{argv[0]} metadata query timed out") from exc
    except OSError as exc:
        raise RuntimeError(f"{argv[0]} metadata query failed: {exc}") from exc
    if result.returncode != 0:
        message = result.stderr.strip() or f"exit status {result.returncode}"
        raise RuntimeError(f"{argv[0]}: {message}")
    return result.stdout


def _safe_identifier(value):
    """Prevent an inventory string becoming an option or unintended path."""
    value = str(value or "")
    if not value or value.startswith("-") or any(c in value for c in "\x00\n\r"):
        raise RuntimeError("Package identifier is invalid")
    return value


def _colon_fields(text, *, rpm=False):
    """Parse local rpm -qi and pacman -Qi labels, preserving multiline values."""
    fields = []
    rpm_description = False
    for line in text.splitlines():
        if rpm_description:
            label, value = fields[-1]
            fields[-1] = (label, value + "\n" + line)
            continue
        match = re.match(r"^([A-Za-z][\w /()+.-]{0,70}?)\s*:\s*(.*)$", line)
        if match:
            label, value = match.group(1).strip(), match.group(2)
            fields.append((label, value))
            # rpm -qi's Description is its final field and may contain
            # unindented text with colons. Preserve all of it unchanged.
            if rpm and label == "Description":
                rpm_description = True
        elif fields:
            label, value = fields[-1]
            fields[-1] = (label, value + "\n" + line)
    return [(key, value.rstrip()) for key, value in fields if value.strip()]


def _dpkg_fields(text):
    """Parse dpkg's Debian-control paragraphs without losing folded fields."""
    fields = []
    for line in text.splitlines():
        if line.startswith((" ", "\t")) and fields:
            key, value = fields[-1]
            fields[-1] = (key, value + "\n" + line[1:])
            continue
        if ":" in line and line[:1] not in (" ", "\t"):
            key, value = line.split(":", 1)
            if key and " " not in key:
                fields.append((key, value.lstrip()))
                continue
        if fields:
            key, value = fields[-1]
            fields[-1] = (key, value + "\n" + line)
    return [(key, value.rstrip()) for key, value in fields if value.strip()]


def _checked_identity(fields, record, keys):
    values = {key: value for key, value in fields}
    for field_name, record_name in keys:
        wanted = str(record.get(record_name, "") or "")
        if wanted not in ("", "-") and values.get(field_name) != wanted:
            raise RuntimeError(f"Package metadata no longer matches the scanned {record_name}; run Scan Again")


def _rpm_metadata(record):
    name = _safe_identifier(record["name"])
    version = _safe_identifier(record["version"])
    architecture = _safe_identifier(record["architecture"])
    # Using full NEVRA-style package specification prevents ambiguity for
    # multiple installed kernel versions or multilib packages.
    package = f"{name}-{version}.{architecture}"
    fields = _colon_fields(_run_local(["rpm", "-qi", "--", package]), rpm=True)
    _checked_identity(fields, record, (("Name", "name"), ("Architecture", "architecture")))
    values = dict(fields)
    if values.get("Version", "") + "-" + values.get("Release", "") != version:
        raise RuntimeError("RPM package version changed since the scan; run Scan Again")
    for flag, heading in (("--requires", "Requires"), ("--provides", "Provides")):
        try:
            output = _run_local(["rpm", "-q", flag, "--", package]).strip()
        except RuntimeError as exc:
            fields.append((heading, f"Unavailable: {exc}"))
            continue
        if output:
            fields.append((heading, output))
    return fields


def _dpkg_metadata(record):
    name = _safe_identifier(record["name"])
    arch = str(record.get("architecture", "") or "")
    if arch not in ("", "-", "all") and ":" not in name:
        name = f"{name}:{_safe_identifier(arch)}"
    fields = _dpkg_fields(_run_local(["dpkg-query", "-s", "--", name]))
    # The Package field may omit the architecture qualifier.
    values = dict(fields)
    if values.get("Version") != str(record.get("version", "")):
        raise RuntimeError("dpkg package version changed since the scan; run Scan Again")
    if arch not in ("", "-") and values.get("Architecture") != arch:
        raise RuntimeError("dpkg package architecture changed since the scan; run Scan Again")
    if values.get("Status", "").split()[-1:] != ["installed"]:
        raise RuntimeError("dpkg package installation status changed; run Scan Again")
    return fields


def _pacman_metadata(record):
    name = _safe_identifier(record["name"])
    fields = _colon_fields(_run_local(["pacman", "-Qi", "--", name]))
    _checked_identity(fields, record, (("Name", "name"), ("Version", "version")))
    return fields


def _flatpak_metadata(record):
    app_id = _safe_identifier(record.get("application_id", ""))
    cmd = ["flatpak", "info"]
    installation = str(record.get("installation", "") or "")
    if installation.lower() == "user":
        cmd.append("--user")
    elif installation.lower() == "system":
        cmd.append("--system")
    elif installation not in ("", "-"):
        cmd.append(f"--installation={_safe_identifier(installation)}")
    arch = str(record.get("architecture", "") or "")
    if arch not in ("", "-"):
        cmd.append(f"--arch={_safe_identifier(arch)}")
    cmd.extend(["--", app_id])
    branch = str(record.get("branch", "") or "")
    if branch not in ("", "-"):
        cmd.append(_safe_identifier(branch))
    output = _run_local(cmd).strip()
    fields = _colon_fields(output)
    if not fields and output:
        fields = [("Flatpak Information", output)]

    # The following queries only run in this selected-row worker. They inspect
    # local Flatpak information; each optional failure remains visibly distinct.
    def local_detail(args):
        try:
            output = _run_local(args).strip()
            return output if output else "None reported"
        except RuntimeError as exc:
            return f"Unavailable: {exc}"

    def app_info(option):
        return local_detail(["flatpak", "info", option, *cmd[2:]])

    def section(title):
        fields.append(("_flatpak_section", title))

    section("RUNTIME")
    runtime = app_info("--show-runtime")
    fields.append(("Required Runtime", runtime))
    fields.append(("SDK", app_info("--show-sdk")))
    fields.append(("Matching Extensions", app_info("--show-extensions")))
    if runtime not in ("", "None reported") and not runtime.startswith("Unavailable:"):
        # Never infer runtime availability from the application's installation.
        # A runtime can reside in a different Flatpak installation.
        try:
            listings = _run_local([
                "flatpak", "list", "--runtime", "--all",
                "--columns=ref:full,installation:full",
            ])
            locations = []
            for line in listings.splitlines():
                parts = line.split("\t", 1)
                listed_ref = parts[0].strip().removeprefix("runtime/")
                if listed_ref == runtime:
                    locations.append(parts[1].strip() if len(parts) == 2 else "unknown installation")
            location_text = ", ".join(dict.fromkeys(locations)) if locations else "Not found in the locally listed installed runtimes"
        except RuntimeError as exc:
            location_text = f"Unavailable: {exc}"
        fields.append(("Runtime Installation", location_text))

    section("SANDBOX PERMISSIONS")
    fields.append(("Flatpak-Reported Permissions", app_info("--show-permissions")))

    section("PERMISSION OVERRIDES")
    # User/global and per-application policy apply to a user's session even
    # when the application itself belongs to a system-wide installation.
    system_scope = ["--system"]
    if installation.lower() not in ("user", "system", "", "-"):
        system_scope = [f"--installation={_safe_identifier(installation)}"]
    for label, scope, selected_app in (
        ("User Global Overrides", ["--user"], False),
        ("User Application Overrides", ["--user"], True),
        ("System Global Overrides", system_scope, False),
        ("System Application Overrides", system_scope, True),
    ):
        argv = ["flatpak", "override", *scope, "--show"]
        if selected_app:
            argv.append(app_id)
        fields.append((label, local_detail(argv)))

    section("PORTAL PERMISSIONS")
    # Portal permissions are current-user permission-store records; they can
    # include denials and are not proof of effective running-process access.
    fields.append(("Current-User Portal Permission Records", local_detail([
        "flatpak", "permission-show", app_id,
    ])))
    return fields


def _snap_metadata(record):
    """Read installed snap metadata without asking the store/snapd for updates."""
    name = _safe_identifier(record["name"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise RuntimeError("Snap name is invalid")
    metadata_path = Path("/snap") / name / "current" / "meta" / "snap.yaml"
    try:
        # This is the existing local snap manifest, not a remote store lookup.
        with metadata_path.open("r", encoding="utf-8", errors="replace") as stream:
            contents = stream.read(262145)
    except OSError as exc:
        raise RuntimeError(f"Local snap metadata unavailable: {exc}") from exc
    if len(contents) > 262144:
        raise RuntimeError("Local snap metadata exceeds 256 KiB")
    return [("Installed snap manifest (snap.yaml)", contents.rstrip())]


def lookup_package_metadata(record):
    """Return (source label, extra metadata fields) for a selected inventory row.

    Failures are displayed as an unavailable reason, never a misleadingly
    successful lookup. The caller caches the result for this inventory scan.
    """
    category = record.get("category")
    source = record.get("source")
    if category == "AppImage":
        return "AppImage", []
    try:
        if category == "System Package" and source == "RPM":
            return "RPM", _rpm_metadata(record)
        if category == "System Package" and source == "dpkg":
            return "dpkg", _dpkg_metadata(record)
        if category == "System Package" and source == "pacman":
            return "pacman", _pacman_metadata(record)
        if category == "Flatpak":
            return "Flatpak", _flatpak_metadata(record)
        if category == "Snap":
            return "Snap", _snap_metadata(record)
        return "Package", [("Detail lookup", "No local metadata backend for this entry")]
    except (RuntimeError, KeyError, ValueError) as exc:
        return str(source or category or "Package"), [("Detail lookup", f"Unavailable: {exc}")]
