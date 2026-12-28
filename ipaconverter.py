"""LokPix IPA Generator - package a compiled iOS .app bundle into an .ipa.

This module holds the conversion logic and the command line. It uses only the
Python standard library. The window lives in ipaconverter_gui.py.
"""

from __future__ import annotations

import argparse
import io
import os
import plistlib
import stat
import sys
import tempfile
import time
import zipfile
import zlib
from dataclasses import dataclass, field

__version__ = "1.1.0"

APP_NAME = "LokPix IPA Generator"

_MACHO_MAGICS = {
    b"\xcf\xfa\xed\xfe",  # 64-bit little endian
    b"\xce\xfa\xed\xfe",  # 32-bit little endian
    b"\xfe\xed\xfa\xcf",  # 64-bit big endian
    b"\xfe\xed\xfa\xce",  # 32-bit big endian
    b"\xca\xfe\xba\xbe",  # universal (fat)
    b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf",  # universal 64
    b"\xbf\xba\xfe\xca",
}
_SKIP_NAMES = {"__MACOSX", ".DS_Store"}
_DIR_MODE = 0o040755
_FILE_MODE = 0o100644
_EXEC_MODE = 0o100755
_LINK_MODE = 0o120777
_CHUNK = 1024 * 1024


class ConverterError(Exception):
    """A problem the user can understand and act on."""


class OutputExistsError(ConverterError):
    """The .ipa is already there and overwriting was not allowed."""

    def __init__(self, path):
        super().__init__(f"output file already exists: {path}")
        self.path = path


@dataclass
class Result:
    """What was packed, and where it went."""

    source: str
    output: str
    bundle: str
    info: dict = field(repr=False)
    files: int = 0
    dirs: int = 0
    execs: int = 0
    bytes: int = 0
    warnings: list = field(default_factory=list)

    def _text(self, key):
        return str(self.info.get(key) or "")

    @property
    def name(self):
        return (
            self._text("CFBundleDisplayName")
            or self._text("CFBundleName")
            or self.bundle[:-4]
        )

    @property
    def version(self):
        version = self._text("CFBundleShortVersionString")
        build = self._text("CFBundleVersion")
        if version and build:
            return f"{version} ({build})"
        return version or build

    @property
    def bundle_id(self):
        return self._text("CFBundleIdentifier")

    @property
    def minimum_ios(self):
        return self._text("MinimumOSVersion")

    @property
    def size(self):
        return os.path.getsize(self.output)


@dataclass
class _Entry:
    """One file, folder or symlink inside the .app, relative to its root."""

    path: str
    kind: str  # "file", "dir" or "link"
    date: tuple
    size: int = 0
    executable: bool = False
    open: object = None  # callable returning a readable binary stream


def format_size(n):
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.2f} GB"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} bytes"


def _zip_datetime(mtime):
    try:
        t = time.localtime(mtime)
        if 1980 <= t.tm_year <= 2107:
            return tuple(t[:6])
    except (ValueError, OverflowError, OSError):
        pass
    return (1980, 1, 1, 0, 0, 0)


# -------------------------------------------------------------------- sources


def _pick_app(candidates):
    """Choose the least deeply nested .app from {path parts: ...} keys."""
    if not candidates:
        raise ConverterError("no .app bundle found in the input")
    depth = min(len(parts) for parts in candidates)
    top = sorted(parts for parts in candidates if len(parts) == depth)
    if len(top) > 1:
        names = ", ".join(parts[-1] for parts in top)
        raise ConverterError(
            f"several .app bundles found ({names}); choose one .app folder directly"
        )
    return top[0]


def _zip_entries(zf):
    """Return (bundle name, entries) for the .app inside an open zip.

    Entries are read straight from the archive, never unpacked to disk, so the
    Unix permissions and symlinks stored in it survive on Windows as well.
    """
    members = []
    apps = set()
    for member in zf.infolist():
        name = member.filename.replace("\\", "/")
        parts = tuple(p for p in name.split("/") if p not in ("", "."))
        # Ignore junk and anything that tries to point outside the archive.
        if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
            continue
        if _SKIP_NAMES.intersection(parts):
            continue
        is_dir = name.endswith("/")
        members.append((parts, is_dir, member))
        for i, part in enumerate(parts):
            if part.lower().endswith(".app") and (is_dir or i < len(parts) - 1):
                apps.add(parts[: i + 1])
                break

    root = _pick_app(apps)
    entries = {}
    for parts, is_dir, member in members:
        if parts[: len(root)] != root or len(parts) == len(root):
            continue
        rel = "/".join(parts[len(root):])
        mode = member.external_attr >> 16
        date = member.date_time if member.date_time[0] >= 1980 else (1980, 1, 1, 0, 0, 0)
        if is_dir:
            kind = "dir"
        elif stat.S_ISLNK(mode):
            kind = "link"
        else:
            kind = "file"
        entries[rel] = _Entry(
            path=rel,
            kind=kind,
            date=date,
            size=member.file_size,
            executable=bool(mode & 0o111),
            open=lambda m=member: zf.open(m),
        )
    return root[-1], entries


def _find_app_folder(root):
    if os.path.basename(root).lower().endswith(".app"):
        return root
    found = {}
    for cur, dirs, _files in os.walk(root):
        rel = os.path.relpath(cur, root)
        parts = () if rel == "." else tuple(rel.split(os.sep))
        for d in list(dirs):
            if d.lower().endswith(".app"):
                found[parts + (d,)] = os.path.join(cur, d)
                dirs.remove(d)  # an app inside an app is not a candidate
    return found[_pick_app(found)]


def _folder_entries(app_dir):
    entries = {}

    def on_error(exc):
        raise exc

    for cur, dirs, files in os.walk(app_dir, onerror=on_error):
        dirs[:] = [d for d in dirs if d not in _SKIP_NAMES]
        for name in dirs + [f for f in files if f not in _SKIP_NAMES]:
            path = os.path.join(cur, name)
            rel = os.path.relpath(path, app_dir).replace(os.sep, "/")
            st = os.lstat(path)
            entry = _Entry(path=rel, kind="file", date=_zip_datetime(st.st_mtime))
            if os.path.islink(path):
                target = os.readlink(path).replace(os.sep, "/").encode("utf-8")
                entry.kind = "link"
                entry.size = len(target)
                entry.open = lambda t=target: io.BytesIO(t)
            elif os.path.isdir(path):
                entry.kind = "dir"
            else:
                entry.size = st.st_size
                # Windows has no executable bit; Python invents one for .exe etc.
                entry.executable = os.name != "nt" and bool(st.st_mode & 0o111)
                entry.open = lambda p=path: open(p, "rb")
            entries[rel] = entry
    return entries


# -------------------------------------------------------------------- packing


def _read_info(bundle, entries):
    entry = entries.get("Info.plist")
    if entry is None or entry.kind != "file":
        raise ConverterError(f"{bundle} has no Info.plist - not an iOS app bundle")
    with entry.open() as fh:
        raw = fh.read()
    try:
        info = plistlib.loads(raw)
    except Exception:
        info = None
    if not isinstance(info, dict):
        raise ConverterError(f"the Info.plist in {bundle} is damaged and cannot be read")
    return info


def _find_problems(info, entries):
    """Things that still allow packing but will stop the app from installing."""
    problems = []
    platforms = info.get("CFBundleSupportedPlatforms")
    if isinstance(platforms, list) and "iPhoneSimulator" in platforms:
        problems.append(
            "This is a Simulator build. It will not run on a real iPhone; "
            "build for a device instead."
        )
    main = info.get("CFBundleExecutable")
    if main and main not in entries:
        problems.append(f"The main program file ({main}) is missing from the bundle.")
    return problems


def _with_parent_dirs(entries):
    """Sorted entries, with every folder listed before its contents."""
    full = dict(entries)
    for entry in entries.values():
        parent = entry.path.rpartition("/")[0]
        while parent and parent not in full:
            full[parent] = _Entry(path=parent, kind="dir", date=entry.date)
            parent = parent.rpartition("/")[0]
    return [full[key] for key in sorted(full, key=lambda p: p.split("/"))]


def _pack(result, entries, progress):
    """Write Payload/<Name>.app/** to result.output as a Unix-style zip."""
    out_dir = os.path.dirname(result.output)
    os.makedirs(out_dir, exist_ok=True)
    main = result.info.get("CFBundleExecutable")
    total = sum(e.size for e in entries.values()) or 1
    done = 0

    # Write to a temporary file first: a failure never leaves half an .ipa.
    fd, tmp = tempfile.mkstemp(prefix=".lokpix-", suffix=".tmp", dir=out_dir)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:

            def header(arc, date, mode):
                zi = zipfile.ZipInfo(arc, date)
                zi.create_system = 3  # Unix, so the permission bits count
                zi.external_attr = mode << 16
                zi.compress_type = zipfile.ZIP_DEFLATED
                return zi

            def add_dir(arc, date):
                zi = header(arc, date, _DIR_MODE)
                zi.external_attr |= 0x10
                zi.compress_type = zipfile.ZIP_STORED
                zf.writestr(zi, b"")
                result.dirs += 1

            root = f"Payload/{result.bundle}/"
            root_date = entries["Info.plist"].date
            add_dir("Payload/", root_date)
            add_dir(root, root_date)

            for entry in _with_parent_dirs(entries):
                if entry.kind == "dir":
                    add_dir(root + entry.path + "/", entry.date)
                    continue
                with entry.open() as src:
                    chunk = src.read(_CHUNK)
                    if entry.kind == "link":
                        mode = _LINK_MODE
                    elif (
                        entry.executable
                        or entry.path == main
                        or chunk[:4] in _MACHO_MAGICS
                    ):
                        mode = _EXEC_MODE
                        result.execs += 1
                    else:
                        mode = _FILE_MODE
                    zi = header(root + entry.path, entry.date, mode)
                    zi.file_size = entry.size  # lets zipfile choose zip64 if needed
                    with zf.open(zi, "w") as dst:
                        while chunk:
                            dst.write(chunk)
                            done += len(chunk)
                            result.bytes += len(chunk)
                            if progress:
                                progress(min(done / total, 1.0))
                            chunk = src.read(_CHUNK)
                result.files += 1
        os.replace(tmp, result.output)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _resolve_output(output, default_dir, stem):
    if not output:
        return os.path.join(default_dir, stem + ".ipa")
    out = os.path.abspath(os.path.expanduser(output))
    if output.endswith(("/", "\\")) or os.path.isdir(out):
        return os.path.join(out, stem + ".ipa")
    if not out.lower().endswith(".ipa"):
        out += ".ipa"
    return out


def _is_inside(path, folder):
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def generate(input_path, output=None, overwrite=True, progress=None):
    """Package input_path (a zip or a folder holding an .app) and return a Result.

    progress, if given, is called with a number from 0 to 1 as the work advances.
    Raises OutputExistsError when overwrite is False and the .ipa already exists.
    """
    src = os.path.abspath(os.path.expanduser(input_path))
    if not os.path.exists(src):
        raise ConverterError(f"input not found: {input_path}")
    if os.path.isfile(src) and src.lower().endswith(".ipa"):
        raise ConverterError("input is already an .ipa file")

    archive = None
    app_dir = None
    try:
        if os.path.isdir(src):
            app_dir = _find_app_folder(src)
            bundle, entries = os.path.basename(app_dir), _folder_entries(app_dir)
        else:
            archive = zipfile.ZipFile(src)
            bundle, entries = _zip_entries(archive)

        info = _read_info(bundle, entries)
        out_path = _resolve_output(output, os.path.dirname(src), bundle[:-4])
        if app_dir and _is_inside(out_path, app_dir):
            raise ConverterError("the .ipa cannot be saved inside the .app folder itself")
        if os.path.isdir(out_path):
            raise ConverterError(f"a folder with this name is in the way: {out_path}")
        if not overwrite and os.path.exists(out_path):
            raise OutputExistsError(out_path)

        result = Result(source=src, output=out_path, bundle=bundle, info=info)
        result.warnings = _find_problems(info, entries)
        _pack(result, entries, progress)
        return result
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise ConverterError(f"not a valid zip archive, or it is damaged: {src}")
    except NotImplementedError:
        raise ConverterError("this zip uses a compression method that is not supported")
    except RuntimeError as exc:
        if "encrypted" in str(exc) or "password" in str(exc):
            raise ConverterError("this zip is password protected; unzip it first")
        raise
    except OSError as exc:
        where = f": {exc.filename}" if exc.filename else ""
        raise ConverterError(f"{exc.strerror or exc}{where}")
    finally:
        if archive:
            archive.close()


def read_ipa(path):
    """Describe an .ipa that already exists, as a Result."""
    path = os.path.abspath(path)
    try:
        with zipfile.ZipFile(path) as archive:
            bundle, entries = _zip_entries(archive)
            result = Result(path, path, bundle, _read_info(bundle, entries))
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise ConverterError(f"not a valid .ipa file, or it is damaged: {path}")
    except (RuntimeError, NotImplementedError, OSError) as exc:
        raise ConverterError(f"this .ipa cannot be read: {exc}")
    result.warnings = _find_problems(result.info, entries)
    for entry in entries.values():
        if entry.kind != "dir":
            result.files += 1
            result.execs += entry.executable
            result.bytes += entry.size
    return result


# --------------------------------------------------------------- command line


def build_parser():
    p = argparse.ArgumentParser(
        prog="lokpix-ipa",
        description=(
            f"{APP_NAME}: package a compiled iOS .app bundle into an .ipa file. "
            "The command line does not compile or sign anything."
        ),
    )
    p.add_argument("input", help="a zipped .app bundle, or an .app folder")
    p.add_argument(
        "-o",
        "--output",
        help="output .ipa path or folder (default: <AppName>.ipa next to the input)",
    )
    p.add_argument("-q", "--quiet", action="store_true", help="print nothing on success")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    try:
        r = generate(args.input, args.output)
    except ConverterError as exc:
        print(f"lokpix-ipa: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    for warning in r.warnings:
        print(f"lokpix-ipa: warning: {warning}", file=sys.stderr)
    if not args.quiet:
        ios = f"iOS {r.minimum_ios}+" if r.minimum_ios else ""
        extra = ", ".join(x for x in (r.bundle_id, ios) if x)
        title = f"{r.name} {r.version}".strip() + (f" [{extra}]" if extra else "")
        print(f"Input : {r.source}")
        print(f"App   : {r.bundle}  {title}")
        print(
            f"Packed: {r.files} files, {r.execs} executables, "
            f"{r.dirs} folders, {format_size(r.bytes)}"
        )
        print(f"Output: {r.output} ({format_size(r.size)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
