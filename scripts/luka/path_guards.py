"""Shared path safety, Windows reparse-point, and safe cleanup guards for extract_assets."""

from __future__ import annotations

import ntpath
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlparse

_NON_FS_PROVIDER_RE = re.compile(r"^[A-Za-z0-9_.-]+::")
_UNC_SCHEME_RE = re.compile(r"^(?:file://[^/]|(?:Microsoft\.PowerShell\.Core\\)?FileSystem::(?:\\\\|//)|\\\\|//)", re.IGNORECASE)
_DEFAULT_INVALID_FILENAME_CHARS = set('<>:"/\\|?*')
_WINDOWS_RESERVED_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_UNSAFE_OUT_FILENAME_CHARS_RE = re.compile(r'[\x00-\x1f\x7f$`|&;^%#<>"*?:]+')
_MAX_OUTPUT_STEM_LEN = 72


def _assert_no_ntfs_ads(raw_path: str, label: str) -> None:
    """Reject Windows NTFS Alternate Data Streams (colons after the drive letter)."""
    t = raw_path.strip()
    if not t:
        return
    low = t.lower()
    if low.startswith(("http://", "https://")):
        return
    if low.startswith("filesystem::"):
        t = t[len("filesystem::") :]
        low = t.lower()
    elif low.startswith("microsoft.powershell.core\\filesystem::"):
        t = t[len("microsoft.powershell.core\\filesystem::") :]
        low = t.lower()
    if low.startswith("file:///"):
        parsed = urlparse(t)
        t = unquote(parsed.path or "")
        if len(t) >= 3 and t[0] == "/" and t[2] == ":":
            t = t[1:]
    # Strip legitimate single-letter Windows drive prefix (e.g. C:\...)
    body = t[2:] if (len(t) >= 2 and t[0].isalpha() and t[1] == ":") else t
    if ":" in body:
        raise ValueError(f"Refusing NTFS Alternate Data Stream / colon in path for {label}: {raw_path}")


def is_windows_reserved_name(segment: str) -> bool:
    """Return True when `segment` ends with '.' or matches a Windows reserved device name."""
    if not segment:
        return False
    base_stem = segment.split(".", 1)[0].rstrip(" ").upper()
    return segment.endswith(".") or base_stem in _WINDOWS_RESERVED_DEVICE_NAMES


def _transliterate_ascii_slug(text: str) -> str:
    """Convert Unicode/Vietnamese text to clean ASCII filename stem without mangling diacritics into underscores."""
    t = text.replace("đ", "d").replace("Đ", "D")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    t = _UNSAFE_OUT_FILENAME_CHARS_RE.sub("_", t)
    t = re.sub(r"[^A-Za-z0-9._-]+", "_", t)
    t = re.sub(r"_+", "_", t)
    t = re.sub(r"-+", "-", t)
    return t.strip(" ._-")


def _truncate_word_boundary(stem: str, max_len: int) -> str:
    """Truncate `stem` to <= `max_len` at a word separator (`_` or `-`) when possible."""
    if len(stem) <= max_len:
        return stem
    cut = stem[:max_len]
    sep_idx = max(cut.rfind("_"), cut.rfind("-"))
    if sep_idx >= max(12, max_len // 2):
        cut = cut[:sep_idx]
    return cut.rstrip(" ._-") or stem[:max_len].rstrip(" ._-") or "document"


def sanitize_output_filename(path_obj: Path) -> tuple[Path, bool]:
    """Sanitize the leaf filename into a friendly ASCII slug (no mangled diacritics, word-boundary max length)."""
    orig_name = path_obj.name
    if not orig_name:
        return path_obj, False

    raw_suffix = path_obj.suffix
    raw_stem = path_obj.stem if raw_suffix else orig_name

    clean_suffix = _UNSAFE_OUT_FILENAME_CHARS_RE.sub("", raw_suffix).rstrip(" .")
    if clean_suffix and not clean_suffix.startswith("."):
        clean_suffix = "." + clean_suffix

    stem = _transliterate_ascii_slug(raw_stem)
    if not stem or stem.strip("_-.") == "":
        stem = "document"

    # Preserve `_layout_vi` (and optional `_2`, `_3` index) suffix when truncating long stems
    tail_m = re.search(r"(_layout_vi(?:_\d+)?)$", stem, re.IGNORECASE)
    tail = tail_m.group(1) if tail_m else ""
    base = stem[: -len(tail)].rstrip(" ._-") if tail else stem
    if len(stem) > _MAX_OUTPUT_STEM_LEN:
        budget = max(12, _MAX_OUTPUT_STEM_LEN - len(tail))
        base = _truncate_word_boundary(base or "document", budget)
        stem = f"{base}{tail}"

    base_first = stem.split(".", 1)[0].rstrip(" ").upper()
    if base_first in _WINDOWS_RESERVED_DEVICE_NAMES:
        stem = f"doc_{stem}"
        if len(stem) > _MAX_OUTPUT_STEM_LEN:
            budget = max(12, _MAX_OUTPUT_STEM_LEN - len(tail))
            stem = f"{_truncate_word_boundary(stem[: -len(tail)] if tail else stem, budget)}{tail}"

    new_name = f"{stem}{clean_suffix}".rstrip(" .")
    if not new_name:
        new_name = "document" + clean_suffix
    changed = new_name != orig_name
    return (path_obj.with_name(new_name) if changed else path_obj), changed


def get_repo_root() -> Path:
    """Resolve the workspace root (holding input/, work/, output/, book-split/).

    skill-luka-loop port: the skill folder lives apart from the agent's working directory on the
    Linux server, so the workspace is the directory the commands run from.
    """
    return Path(os.path.abspath(os.getcwd()))


def get_tools_dir() -> Path:
    """Resolve the folder containing reader_shell.html (skill-luka-loop port: next to this file)."""
    return Path(__file__).resolve().parent


def _norm_abs_str(raw_path: str | Path) -> str:
    """Normalize local path string without dereferencing symlinks or junctions."""
    return os.path.abspath(str(raw_path)).rstrip("\\/")


def _path_key(path_str: str) -> str:
    """Return OS-native path comparison key (case-sensitive on Linux/POSIX, case-insensitive on Windows)."""
    return os.path.normcase(path_str)


def assert_local_no_unc_path(path_value: str | Path | None, param_name: str = "Path") -> None:
    """Reject UNC/network paths and remote file:// URIs."""
    if path_value is None:
        return
    t = str(path_value).strip()
    if not t:
        return
    if _UNC_SCHEME_RE.match(t):
        raise ValueError(f"Refusing UNC/network path for {param_name}: {path_value}")
    if ntpath.splitdrive(t)[0].startswith(("\\\\", "//")):
        raise ValueError(f"Refusing UNC/network path for {param_name}: {path_value}")
    if t.lower().startswith("file://"):
        parsed = urlparse(t)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            raise ValueError(f"Refusing UNC/network path for {param_name}: {path_value}")
    _assert_no_ntfs_ads(t, param_name)


def file_uri_to_local_path(uri: str) -> str:
    """Convert a local file:/// URI to an OS path, blocking remote UNC hosts."""
    assert_local_no_unc_path(uri, "TranscriptMediaUri")
    if not uri.lower().startswith("file:///"):
        return uri
    parsed = urlparse(uri)
    raw_path = unquote(parsed.path or "")
    if sys.platform == "win32" and len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
        raw_path = raw_path[1:]
    local = raw_path.replace("/", os.sep)
    assert_local_no_unc_path(local, "TranscriptMediaUri")
    return local


def is_reparse_point(path: Path | str) -> bool:
    """Return True for symlinks or Windows junctions while ignoring OS cloud-sync placeholders."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    if sys.platform == "win32":
        attrs = getattr(st, "st_file_attributes", 0)
        file_attr_reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        if (attrs & file_attr_reparse) == 0:
            return False
        tag = getattr(st, "st_reparse_tag", 0)
        sym_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
        junc_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
        return tag in (sym_tag, junc_tag)
    return False


def _validate_non_fs_prefix(raw_path: str, label: str) -> None:
    if _NON_FS_PROVIDER_RE.match(raw_path) and not raw_path.lower().startswith("filesystem::"):
        raise ValueError(f"Refusing non-filesystem path for {label}: {raw_path}")
    if not raw_path.lower().startswith(("file://", "http://", "https://")) and re.match(r"^[A-Za-z]{2,}:", raw_path):
        raise ValueError(f"Refusing non-filesystem path for {label}: {raw_path}")


def assert_safe_output_path(
    target_path: str | Path | None,
    label: str = "OutputPath",
    is_directory: bool = False,
) -> Path | None:
    """Block symlinks/junctions on output directory/file and workspace/temp ancestors."""
    if target_path is None:
        return None
    raw = str(target_path).strip()
    if not raw:
        return None
    _validate_non_fs_prefix(raw, label)
    assert_local_no_unc_path(raw, label)

    raw_body = raw[2:] if (len(raw) >= 2 and raw[0].isalpha() and raw[1] == ":") else raw
    for seg in re.split(r"[\\/]+", raw_body):
        if seg and seg not in (".", "..") and is_windows_reserved_name(seg):
            raise ValueError(f"Refusing reserved/invalid Windows filename for {label}: {raw}")

    norm_target = _norm_abs_str(raw)
    tail_target = ntpath.splitdrive(norm_target)[1]
    for seg in re.split(r"[\\/]+", tail_target):
        if seg and is_windows_reserved_name(seg):
            raise ValueError(f"Refusing reserved/invalid Windows filename for {label}: {norm_target}")
    anchors: list[str] = []
    for cand in (get_repo_root(), Path.cwd(), Path(tempfile.gettempdir())):
        na = _norm_abs_str(cand)
        if na and _path_key(na) not in [_path_key(a) for a in anchors]:
            anchors.append(na)

    matched_anchor = ""
    norm_key = _path_key(norm_target)
    for a in anchors:
        prefix = _path_key(a) + os.sep
        if norm_key.startswith(prefix) and len(a) > len(matched_anchor):
            matched_anchor = a

    if matched_anchor:
        rel = norm_target[len(matched_anchor) :].lstrip("\\/")
        probe = matched_anchor
        for seg in re.split(r"[\\/]+", rel):
            if not seg:
                continue
            probe = os.path.join(probe, seg)
            if os.path.lexists(probe) and is_reparse_point(probe):
                raise ValueError(f"Refusing to write through symlink/junction (ReparsePoint) for {label}: {probe}")
    else:
        cursor = norm_target
        drive_root = _norm_abs_str(ntpath.splitdrive(norm_target)[0] + os.sep)
        while cursor and _path_key(cursor) != _path_key(drive_root):
            if os.path.lexists(cursor) and is_reparse_point(cursor):
                raise ValueError(f"Refusing to write through symlink/junction (ReparsePoint) for {label}: {cursor}")
            parent = os.path.dirname(cursor).rstrip("\\/")
            if not parent or parent == cursor:
                break
            cursor = parent

    if os.path.lexists(norm_target):
        if is_reparse_point(norm_target):
            raise ValueError(f"Refusing to overwrite symlink/junction (ReparsePoint) for {label}: {norm_target}")
        is_dir = os.path.isdir(norm_target)
        if is_directory and not is_dir:
            raise ValueError(f"Expected directory path for {label}, found file: {norm_target}")
        if not is_directory and is_dir:
            raise ValueError(f"Expected file path for {label}, found directory: {norm_target}")

    return Path(norm_target)


def resolve_safe_out_directory(
    out_dir: str | Path,
    param_name: str = "-OutDir",
    create: bool = False,
) -> Path:
    """Validate output directory against UNC/reparse points, optionally creating it."""
    raw = str(out_dir or "")
    if not raw.strip():
        raise ValueError(f"{param_name} cannot be empty.")
    assert_local_no_unc_path(raw, param_name)
    out_full = assert_safe_output_path(raw, label=param_name, is_directory=True)
    assert out_full is not None
    if out_full.exists():
        with os.scandir(out_full) as it:
            for entry in it:
                if is_reparse_point(entry.path):
                    raise ValueError(
                        f"Refusing to write into {param_name} containing symlink/junction: {entry.path}"
                    )
    elif create:
        out_full.mkdir(parents=True, exist_ok=True)
    return out_full


def resolve_safe_sub_image_path(base_dir: Path, relative_src: str) -> Path | None:
    """Resolve relative local <img> src strictly inside `base_dir`, blocking traversal and reparse points."""
    trimmed = (relative_src or "").strip()
    if not trimmed:
        raise ValueError("Empty local image src is not allowed.")
    if trimmed.startswith(("/", "\\")) or ":" in trimmed:
        raise ValueError(f"Path traversal / unsafe image src blocked: {relative_src}")

    rel_win = trimmed.replace("/", os.sep)
    if ntpath.isabs(rel_win):
        raise ValueError(f"Path traversal / rooted image src blocked: {relative_src}")

    norm_base = _norm_abs_str(base_dir)
    norm_target = _norm_abs_str(os.path.join(norm_base, rel_win))
    if not _path_key(norm_target).startswith(_path_key(norm_base) + os.sep):
        raise ValueError(f"Path traversal blocked: image src '{relative_src}' escapes base directory '{norm_base}'")

    if os.path.lexists(norm_base) and is_reparse_point(norm_base):
        raise ValueError(f"Blocked reparse point (symlink/junction) at image base directory: {norm_base}")

    rel = norm_target[len(norm_base) :].lstrip("\\/")
    probe = norm_base
    for seg in re.split(r"[\\/]+", rel):
        if not seg:
            continue
        probe = os.path.join(probe, seg)
        if not os.path.lexists(probe):
            return None
        if is_reparse_point(probe):
            raise ValueError(f"Blocked reparse point (symlink/junction) in image path: {probe}")

    if not os.path.lexists(norm_target):
        return None
    if os.path.isdir(norm_target):
        raise ValueError(f"Expected image file, found directory: {norm_target}")
    return Path(norm_target)


def _blocked_system_roots() -> set[str]:
    vals: set[str] = set()
    for env_key in ("HOME", "USERPROFILE", "PUBLIC", "WINDIR", "SystemRoot", "ProgramFiles", "ProgramFiles(x86)"):
        val = os.environ.get(env_key, "").strip()
        if val:
            vals.add(_path_key(_norm_abs_str(val)))
    if sys.platform != "win32":
        for sys_dir in ("/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/opt", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var"):
            vals.add(_path_key(_norm_abs_str(sys_dir)))
    return vals


def get_allowed_crop_input_roots(
    json_dir: Path,
    dest_dir: Path,
    repo_root: Path | None = None,
) -> list[str]:
    """Return canonical workspace/input roots allowed for source page_png images."""
    blocked = _blocked_system_roots()
    root = repo_root if repo_root is not None else get_repo_root()
    candidates = [root, json_dir, dest_dir, Path.cwd()]

    roots: list[str] = []
    seen: set[str] = set()
    for cand in candidates:
        norm = _norm_abs_str(cand)
        drive_root = _norm_abs_str(ntpath.splitdrive(norm)[0] + os.sep)
        norm_k = _path_key(norm)
        if not norm or norm_k == _path_key(drive_root):
            continue
        if norm_k in blocked:
            continue
        if norm_k not in seen:
            seen.add(norm_k)
            roots.append(norm)
    return roots


def resolve_safe_crop_input_file(raw_page_path: str, allowed_roots: list[str] | list[Path]) -> Path:
    """Validate source crop image stays inside allowed workspace/input roots with no reparse points."""
    if not raw_page_path or not raw_page_path.strip():
        raise ValueError("Missing page_png in crop spec.")
    trimmed = raw_page_path.strip()
    _validate_non_fs_prefix(trimmed, "page_png")
    assert_local_no_unc_path(trimmed, "page_png")
    abs_src = _norm_abs_str(trimmed)

    matched_root = None
    abs_key = _path_key(abs_src)
    for r in allowed_roots:
        r_norm = _norm_abs_str(r)
        if abs_key.startswith(_path_key(r_norm) + os.sep):
            matched_root = r_norm
            break
    if not matched_root:
        raise ValueError(
            f"Path traversal blocked: page_png '{raw_page_path}' resolves outside allowed directories ({abs_src})"
        )

    if os.path.lexists(matched_root) and is_reparse_point(matched_root):
        raise ValueError(f"Blocked reparse point (symlink/junction) at input root: {matched_root}")

    rel = abs_src[len(matched_root) :].lstrip("\\/")
    probe = matched_root
    for seg in re.split(r"[\\/]+", rel):
        if not seg:
            continue
        probe = os.path.join(probe, seg)
        if not os.path.lexists(probe):
            raise FileNotFoundError(f"Source page PNG not found: {raw_page_path}")
        if is_reparse_point(probe):
            raise ValueError(f"Blocked reparse point (symlink/junction) in page_png path: {probe}")

    if not os.path.isfile(abs_src):
        raise FileNotFoundError(f"Source page PNG not found: {raw_page_path}")
    return Path(abs_src)


def resolve_safe_crop_out_file(dest_dir: Path, out_name: str, invalid_chars: set[str] | None = None) -> Path:
    """Enforce out_name is a bare filename inside `dest_dir` and refuse symlink overwrite."""
    bad_chars = invalid_chars if invalid_chars is not None else _DEFAULT_INVALID_FILENAME_CHARS
    if not out_name or not out_name.strip():
        raise ValueError("Missing out_name in crop spec.")
    name = out_name.strip()
    if (
        name in (".", "..")
        or ntpath.isabs(name)
        or os.path.basename(name) != name
        or any(ord(ch) < 32 or ch in bad_chars for ch in name)
    ):
        raise ValueError(
            f"Path traversal blocked: invalid out_name '{out_name}' (must be a plain filename inside OutDir)"
        )
    base_stem = name.split(".", 1)[0].rstrip(" ").upper()
    if name.endswith(".") or base_stem in _WINDOWS_RESERVED_DEVICE_NAMES:
        raise ValueError(
            f"Path traversal blocked: reserved/invalid Windows filename '{out_name}' (must be a plain filename inside OutDir)"
        )

    norm_dest = _norm_abs_str(dest_dir)
    if os.path.lexists(norm_dest) and is_reparse_point(norm_dest):
        raise ValueError(f"Blocked reparse point (symlink/junction) at OutDir: {norm_dest}")

    out_file = _norm_abs_str(os.path.join(norm_dest, name))
    if not _path_key(out_file).startswith(_path_key(norm_dest) + os.sep):
        raise ValueError(f"Path traversal blocked: '{out_name}' resolves outside '{norm_dest}'")

    if os.path.lexists(out_file):
        if is_reparse_point(out_file):
            raise ValueError(f"Refusing to overwrite symlink/reparse point: {out_file}")
        if os.path.isdir(out_file):
            raise ValueError(f"Refusing to overwrite directory with image file: {out_file}")
    return Path(out_file)


def _is_within_system_temp(path_str: str) -> bool:
    """True when `path_str` is the system temp dir or below it (8.3 short names tolerated via samefile)."""
    temp_dirs: list[str] = []
    for cand in (tempfile.gettempdir(), os.environ.get("TEMP", ""), os.environ.get("TMP", "")):
        if cand and cand.strip() and os.path.isdir(cand) and cand not in temp_dirs:
            temp_dirs.append(cand)
    if not temp_dirs:
        return False
    cursor = _norm_abs_str(path_str)
    while cursor:
        for t in temp_dirs:
            try:
                if os.path.samefile(cursor, t):
                    return True
            except OSError:
                pass
        parent = os.path.dirname(cursor)
        if not parent or parent == cursor:
            break
        cursor = parent
    return False


def get_allowed_work_roots(repo_root: Path | None = None) -> list[str]:
    """Return canonical `work` roots eligible for cleanup.

    Always the workspace `<repo>/work`. A `<CWD>/work` root is only added when CWD lies inside the
    system temp directory (isolated test/sandbox runs), so a drifted CWD can never delete an
    unrelated user folder that happens to be named `work`.
    """
    roots: list[str] = []
    seen: set[str] = set()
    blocked = _blocked_system_roots()

    r_root = _norm_abs_str(repo_root if repo_root is not None else get_repo_root())
    r_drive = _norm_abs_str(ntpath.splitdrive(r_root)[0] + os.sep)
    if r_root and _path_key(r_root) != _path_key(r_drive):
        repo_work = _norm_abs_str(os.path.join(r_root, "work"))
        seen.add(_path_key(repo_work))
        roots.append(repo_work)

    cwd = _norm_abs_str(Path.cwd())
    cwd_drive = _norm_abs_str(ntpath.splitdrive(cwd)[0] + os.sep)
    cwd_k = _path_key(cwd)
    if cwd and cwd_k != _path_key(cwd_drive) and cwd_k not in blocked and _is_within_system_temp(cwd):
        cwd_work = _norm_abs_str(os.path.join(cwd, "work"))
        if _path_key(cwd_work) not in seen:
            seen.add(_path_key(cwd_work))
            roots.append(cwd_work)
    return roots


def _assert_no_reparse_points_in_tree(root_work_dir: str, target_dir: str) -> None:
    """Reject symlinks/junctions anywhere from allowed `work` root down through all descendants."""
    rel = target_dir[len(root_work_dir) :].lstrip("\\/")
    segments = [s for s in re.split(r"[\\/]+", rel) if s]

    probe = root_work_dir
    if not os.path.lexists(probe):
        raise FileNotFoundError(f"Missing directory: {probe}")
    if is_reparse_point(probe):
        raise ValueError(f"Refusing to clean reparse point (symlink/junction): {probe}")
    for seg in segments:
        probe = os.path.join(probe, seg)
        if not os.path.lexists(probe):
            raise FileNotFoundError(f"Missing directory: {probe}")
        if is_reparse_point(probe):
            raise ValueError(f"Refusing to clean reparse point (symlink/junction): {probe}")

    queue: list[str] = [target_dir]
    while queue:
        cur = queue.pop(0)
        if is_reparse_point(cur):
            raise ValueError(f"Refusing to clean directory containing symlink/junction: {cur}")
        with os.scandir(cur) as it:
            for entry in it:
                if is_reparse_point(entry.path):
                    raise ValueError(f"Refusing to clean entry because it is a symlink/junction: {entry.path}")
                if entry.is_dir(follow_symlinks=False):
                    queue.append(entry.path)


def validate_clean_dir(
    target_dir: str | Path | None,
    protected_paths: list[str | Path] | None = None,
    repo_root: Path | None = None,
) -> str | None:
    """Run every `safe_clean_dir` safety check without deleting anything.

    Returns the absolute directory to remove, or None when there is nothing to clean (empty value or
    missing directory). Raises ValueError for an unsafe target. Callers that write output files should
    call this before writing, so a bad `-CleanDir` fails the run while the output folder is still untouched.
    """
    if not target_dir or not str(target_dir).strip():
        return None
    raw = str(target_dir).strip()
    _validate_non_fs_prefix(raw, "-CleanDir")
    assert_local_no_unc_path(raw, "-CleanDir")
    abs_target = _norm_abs_str(raw)

    matched_work_root = None
    target_key = _path_key(abs_target)
    for w_root in get_allowed_work_roots(repo_root=repo_root):
        w_key = _path_key(w_root)
        if target_key == w_key or target_key.startswith(w_key + os.sep):
            matched_work_root = w_root
            break
    if not matched_work_root:
        raise ValueError(
            f"Refusing to clean unsafe directory (only 'work' or subdirectories inside 'work/' are allowed): {abs_target}"
        )

    for p in protected_paths or []:
        if not p:
            continue
        abs_p = _norm_abs_str(p)
        p_key = _path_key(abs_p)
        if p_key == target_key or p_key.startswith(target_key + os.sep):
            raise ValueError(f"Refusing to clean '{abs_target}' because output file '{abs_p}' resides inside it.")

    if not os.path.lexists(abs_target):
        return None
    if is_reparse_point(abs_target):
        raise ValueError(f"Refusing to clean reparse point (symlink/junction): {abs_target}")
    if not os.path.isdir(abs_target):
        raise ValueError(f"Refusing to clean non-directory path: {abs_target}")

    _assert_no_reparse_points_in_tree(matched_work_root, abs_target)
    return abs_target


def safe_clean_dir(
    target_dir: str | Path | None,
    protected_paths: list[str | Path] | None = None,
    repo_root: Path | None = None,
) -> None:
    """Safely remove `work/` or a subdirectory inside `work/`, tolerating cloud/AV file locks with warning."""
    abs_target = validate_clean_dir(target_dir, protected_paths=protected_paths, repo_root=repo_root)
    if abs_target is None:
        return

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            shutil.rmtree(abs_target)
            last_err = None
            break
        except OSError as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(0.4)

    if not os.path.lexists(abs_target):
        print(f"Cleaned temp directory -> {abs_target}")
    elif last_err is not None:
        print(
            f"WARNING: Could not fully clean temp directory (locked by sync/antivirus?): {abs_target} ({last_err})",
            file=sys.stderr,
        )
