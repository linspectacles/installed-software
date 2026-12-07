"""Offline, read-only documentation lookup for one selected installed-software record.

No repository queries, broad filesystem crawl, package execution or privilege use.
Only local package file listings, exact installed deployments or AppImage sidecars
can establish attribution. This module does not depend on Qt.
"""

import bz2
import gzip
from html.parser import HTMLParser
import lzma
import os
from pathlib import Path
import re
import shutil
import subprocess


_QUERY_TIMEOUT = 12
_MAX_LISTING_BYTES = 4 * 1024 * 1024
_MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
_MAX_DOCUMENTS = 1000
_MAX_TREE_ENTRIES = 12000
_DOCUMENT_ROOTS = (
    "usr/share/doc", "usr/share/man", "usr/share/info", "usr/share/licenses",
    "usr/share/help", "share/doc", "share/man", "share/info", "share/licenses",
    "share/help", "doc", "docs",
)


def _identifier(value):
    value = str(value or "")
    if not value or value.startswith("-") or any(c in value for c in "\x00\r\n"):
        raise ValueError("Invalid installed-package identifier")
    return value


def _local_command(argv):
    if not shutil.which(argv[0]):
        raise FileNotFoundError(f"{argv[0]} is not installed")
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        completed = subprocess.run(
            argv, capture_output=True, timeout=_QUERY_TIMEOUT,
            check=False, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{argv[0]} local query timed out") from exc
    except OSError as exc:
        raise RuntimeError(f"{argv[0]} local query failed: {exc}") from exc
    if len(completed.stdout) > _MAX_LISTING_BYTES:
        raise RuntimeError("Local query output exceeds the documentation listing limit")
    if completed.returncode:
        error = completed.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"{argv[0]} query failed: {error or 'exit ' + str(completed.returncode)}")
    return completed.stdout.decode("utf-8", "replace")


def _document_type(filename):
    name = filename.lower()
    if ".appimage." in name:
        name = name.rsplit(".appimage.", 1)[1]
    for extension in (".gz", ".xz", ".bz2"):
        if name.endswith(extension):
            name = name[:-len(extension)]
            break
    if re.search(r"\.(?:[1-9][a-z]*|n)$", name):
        return "Manual"
    if name.endswith(".pdf"):
        return "PDF"
    if name.endswith((".html", ".htm")):
        return "HTML"
    if name.endswith((".md", ".markdown", ".rst", ".txt", ".info")):
        stem = Path(name).stem
    else:
        stem = name
        if "." in name and not re.match(
            r"^(?:readme|license|licence|copying|changelog|changes|news|authors|install|todo|copyright|history|contributing)(?:[._-]|$)", name
        ):
            return None
    if stem.startswith(("readme", "read-me")):
        return "README"
    if stem.startswith(("changelog", "changes", "news", "history")):
        return "Changelog"
    if stem.startswith(("license", "licence", "copying", "copyright")):
        return "License"
    return "Other"


def _is_document_path(path, *, rpm=False):
    if not path.is_absolute():
        return False
    if _document_type(path.name) is None:
        return False
    if rpm:
        # The rpm database itself marked this exact path as a doc file.
        return True
    parts = path.parts
    return any(segment in {"doc", "docs", "man", "info", "licenses", "help"}
               for segment in parts)


def _result(paths, provenance, missing=0):
    documents = []
    seen = set()
    for path in paths:
        if len(documents) >= _MAX_DOCUMENTS:
            break
        value = str(path)
        if value in seen:
            continue
        seen.add(value)
        p = Path(value)
        kind = _document_type(p.name)
        if kind is None:
            continue
        if not p.is_file():
            missing += 1
            continue
        documents.append({
            "name": p.name, "path": str(p), "type": kind,
            "provenance": provenance,
        })
    documents.sort(key=lambda d: (d["type"] not in ("README", "Manual"), d["type"], d["name"].lower(), d["path"]))
    if documents:
        return {"status": "found", "documents": documents,
                "message": f"{len(documents)} locally associated document(s) found."}
    if missing:
        return {"status": "unavailable", "documents": [],
                "message": "Documentation is listed but its files are missing or inaccessible."}
    return {"status": "empty", "documents": [],
            "message": "No locally installed documentation found."}


def _native_documents(record):
    name = _identifier(record.get("name"))
    version = _identifier(record.get("version"))
    source = record.get("source")
    if source == "RPM":
        arch = _identifier(record.get("architecture"))
        package = f"{name}-{version}.{arch}"
        fmt = "%{NAME}\\t%{VERSION}-%{RELEASE}\\t%{ARCH}\\n"
        rows = _local_command(["rpm", "-q", "--qf", fmt, "--", package]).splitlines()
        if len(rows) != 1 or rows[0].split("\t") != [name, version, arch]:
            raise RuntimeError("RPM package identity changed; run Scan Again")
        paths = [Path(line) for line in _local_command(["rpm", "-qd", "--", package]).splitlines()]
        return _result((p for p in paths if _is_document_path(p, rpm=True)), "RPM installed-package documentation")
    if source == "dpkg":
        arch = _identifier(record.get("architecture"))
        package = name if arch in ("all", "-") or ":" in name else f"{name}:{arch}"
        fmt = "${Version}\\t${Architecture}\\t${Status}\\n"
        rows = _local_command(["dpkg-query", "-W", f"-f={fmt}", "--", package]).splitlines()
        if len(rows) != 1:
            raise RuntimeError("dpkg package identity changed; run Scan Again")
        fields = rows[0].split("\t")
        if len(fields) != 3 or fields[0] != version or fields[1] != arch or fields[2].split()[-1:] != ["installed"]:
            raise RuntimeError("dpkg package identity/status changed; run Scan Again")
        paths = (Path(line) for line in _local_command(["dpkg-query", "-L", "--", package]).splitlines())
        return _result((p for p in paths if _is_document_path(p)), "dpkg installed-package file list")
    if source == "pacman":
        rows = _local_command(["pacman", "-Q", "--", name]).strip().splitlines()
        if len(rows) != 1 or rows[0].split(None, 1) != [name, version]:
            raise RuntimeError("pacman package identity changed; run Scan Again")
        paths = []
        for line in _local_command(["pacman", "-Ql", "--", name]).splitlines():
            listed_name, separator, filename = line.partition(" ")
            if separator and listed_name == name:
                path = Path(filename.strip())
                if _is_document_path(path):
                    paths.append(path)
        return _result(paths, "pacman installed-package file list")
    raise RuntimeError("Unknown local distribution-package backend")


def _local_deployment_files(root, provenance):
    base = Path(root).resolve(strict=True)
    paths = []
    visited = 0
    blocked = False
    errors = []
    for rel in _DOCUMENT_ROOTS:
        directory = base / rel
        # Symlinks to outside the selected deployment are not attributed.
        if directory.is_symlink() or not directory.is_dir():
            continue
        if not directory.resolve().is_relative_to(base):
            continue
        if not os.access(directory, os.R_OK | os.X_OK):
            errors.append(f"Cannot access {directory}")
            continue
        for current, subdirs, filenames in os.walk(
            directory, topdown=True, followlinks=False, onerror=lambda exc: errors.append(str(exc))
        ):
            visited += 1
            if visited > _MAX_TREE_ENTRIES:
                blocked = True
                break
            depth = len(Path(current).relative_to(directory).parts)
            subdirs[:] = [] if depth >= 8 else [
                name for name in subdirs
                if not (Path(current) / name).is_symlink()
                and (Path(current) / name).resolve().is_relative_to(base)
            ]
            for filename in filenames:
                visited += 1
                if visited > _MAX_TREE_ENTRIES:
                    blocked = True
                    break
                path = Path(current) / filename
                if path.is_symlink() or _document_type(filename) is None:
                    continue
                if path.resolve().is_relative_to(base):
                    paths.append(path)
                    if len(paths) >= _MAX_DOCUMENTS:
                        blocked = True
                        break
            if blocked:
                break
        if blocked:
            break
    result = _result(paths, provenance)
    if errors:
        if result["status"] == "empty":
            result = {"status": "unavailable", "documents": [],
                      "message": "Some local documentation directories could not be read: " + errors[0]}
        else:
            result["message"] += " Some local documentation directories could not be read."
    if blocked:
        result["message"] += " Discovery stopped at its safety limit."
    return result


def _flatpak_documents(record):
    app_id = _identifier(record.get("application_id"))
    installation = str(record.get("installation") or "")
    if installation in ("", "-"):
        return {"status": "unavailable", "documents": [],
                "message": "Flatpak installation identity is unavailable; cannot attribute a deployment safely."}
    flags = []
    if installation.lower() == "user":
        flags.append("--user")
    elif installation.lower() == "system":
        flags.append("--system")
    else:
        flags.append(f"--installation={_identifier(installation)}")
    arch = str(record.get("architecture") or "")
    branch = str(record.get("branch") or "")
    if arch not in ("", "-"):
        flags.append(f"--arch={_identifier(arch)}")
    args = [*flags, "--", app_id]
    if branch not in ("", "-"):
        args.append(_identifier(branch))
    ref = _local_command(["flatpak", "info", "--show-ref", *args]).strip()
    expected = ["app", app_id, arch, branch]
    if ref.split("/") != expected:
        raise RuntimeError("Flatpak application identity changed; run Scan Again")
    origin = str(record.get("origin") or "")
    if origin not in ("", "-"):
        actual_origin = _local_command(["flatpak", "info", "--show-origin", *args]).strip()
        if actual_origin != origin:
            raise RuntimeError("Flatpak origin changed; run Scan Again")
    location = _local_command(["flatpak", "info", "--show-location", *args]).strip()
    if not location or not Path(location).is_absolute():
        raise RuntimeError("Flatpak did not report an absolute local deployment")
    return _local_deployment_files(Path(location) / "files", "Selected Flatpak application deployment")


def _snap_documents(record):
    name = _identifier(record.get("name"))
    revision = _identifier(record.get("revision"))
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or not re.fullmatch(r"(?:[0-9]+|x[0-9]+)", revision):
        raise RuntimeError("Invalid selected Snap name/revision")
    for mount_root in (Path("/snap"), Path("/var/lib/snapd/snap")):
        base = mount_root / name
        current = base / "current"
        target = base / revision
        if not target.is_dir():
            continue
        if current.exists() and current.resolve() != target.resolve():
            raise RuntimeError("Snap revision changed since inventory; run Scan Again")
        return _local_deployment_files(target, "Selected locally mounted Snap revision")
    raise FileNotFoundError("Selected Snap revision is not locally mounted")


def _appimage_documents(record):
    selected = Path(os.path.abspath(os.path.expanduser(_identifier(record.get("path")))))
    if not selected.is_file():
        raise FileNotFoundError("Selected AppImage is missing; run Scan Again")
    names = (".README", ".README.md", ".README.txt", ".LICENSE", ".LICENSE.txt",
             ".CHANGELOG", ".CHANGELOG.md", ".md", ".txt", ".pdf")
    paths = [candidate for suffix in names
             if (candidate := Path(str(selected) + suffix)).is_file() and not candidate.is_symlink()]
    # Exact same-file-stem companions can be described as associated, not package-owned.
    return _result(paths, "Exact-name local AppImage companion (not verified package-owned)")


def discover_documentation(record):
    """Return truthful found/empty/unavailable/error state and attributed local files."""
    try:
        category = record.get("category")
        if category == "System Package":
            return _native_documents(record)
        if category == "Flatpak":
            return _flatpak_documents(record)
        if category == "Snap":
            return _snap_documents(record)
        if category == "AppImage":
            return _appimage_documents(record)
        return {"status": "unavailable", "documents": [],
                "message": "No local documentation source is defined for this record."}
    except FileNotFoundError as exc:
        return {"status": "unavailable", "documents": [], "message": str(exc)}
    except (RuntimeError, ValueError, OSError) as exc:
        return {"status": "error", "documents": [], "message": str(exc)}


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "iframe", "object", "svg"}:
            self.ignored += 1
        elif not self.ignored and tag in {"p", "div", "br", "h1", "h2", "h3", "h4", "li", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "iframe", "object", "svg"} and self.ignored:
            self.ignored -= 1
        elif not self.ignored and tag in {"p", "div", "h1", "h2", "h3", "h4", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def _document_bytes(path):
    suffix = path.suffix.lower()
    if suffix == ".gz":
        open_file = gzip.open
    elif suffix == ".xz":
        open_file = lzma.open
    elif suffix == ".bz2":
        open_file = bz2.open
    else:
        open_file = open
    with open_file(path, "rb") as handle:
        data = handle.read(_MAX_DOCUMENT_BYTES + 1)
    if len(data) > _MAX_DOCUMENT_BYTES:
        raise RuntimeError("Document exceeds the 2 MiB reading limit")
    return data


def read_document(document):
    """Read small local documents only; never interpret or execute their contents."""
    path = Path(document["path"])
    kind = document["type"]
    if not path.is_file():
        return {"status": "unavailable", "message": "Document file is missing or unreadable."}
    if kind == "PDF":
        return {"status": "unavailable", "message": "PDF found locally, but the built-in text viewer cannot display PDF documents."}
    try:
        raw = _document_bytes(path)
        content = raw.decode("utf-8", "replace")
        if kind == "HTML":
            parser = _HTMLText()
            parser.feed(content)
            content = "".join(parser.parts).strip()
        elif kind == "Manual":
            if not shutil.which("mandoc"):
                return {"status": "text", "text": content,
                        "message": "mandoc is not installed; showing raw local manual source."}
            try:
                result = subprocess.run(
                    ["mandoc", "-Tutf8"], input=raw, capture_output=True,
                    check=False, timeout=8,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return {"status": "text", "text": content,
                        "message": f"Local manual formatter unavailable ({exc}); showing raw source."}
            if result.returncode or len(result.stdout) > _MAX_DOCUMENT_BYTES:
                return {"status": "text", "text": content,
                        "message": "Local manual formatting failed; showing raw source."}
            content = re.sub(r".\x08", "", result.stdout.decode("utf-8", "replace"))
        return {"status": "text", "text": content, "message": "Read-only local document."}
    except (OSError, EOFError, RuntimeError, lzma.LZMAError) as exc:
        return {"status": "unavailable", "message": f"Document cannot be read: {exc}"}
