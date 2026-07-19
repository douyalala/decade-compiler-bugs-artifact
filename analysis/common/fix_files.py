"""Eligible fix-file rules shared by hotspot and localization analyses."""

from __future__ import annotations

import re
from typing import Any


DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$", re.MULTILINE)
EXCLUDE_FIX_RE = re.compile(
    r"(^|/)test|(^|/)testsuite|(^|/)unittests|changelog|"
    r"\.md$|\.txt$|\.texi$|\.rst$|\.exp$|\.sum$|\.log$|"
    r"CMakeLists|/docs/",
    re.IGNORECASE,
)


def excluded_fix_path(path: str, exclude_python: bool) -> bool:
    return bool(EXCLUDE_FIX_RE.search(path)) or (
        exclude_python and path.lower().endswith(".py")
    )


def extract_fix_files(
    patch: str,
    fallback_plus_header: bool = True,
    exclude_python: bool = False,
) -> list[str]:
    files = set()
    for match in DIFF_HEADER_RE.finditer(patch or ""):
        path = match.group(2)
        if path != "/dev/null" and not excluded_fix_path(path, exclude_python):
            files.add(path)
    if fallback_plus_header and not files:
        for match in re.finditer(r"^\+\+\+ b/(.+?)$", patch or "", re.MULTILINE):
            path = match.group(1)
            if path != "/dev/null" and not excluded_fix_path(path, exclude_python):
                files.add(path)
    return sorted(files)


def normalize_gcc_renames(records: list[dict[str, Any]]) -> None:
    """Normalize GCC's paired .c/.cc paths to the modern .cc lineage."""
    all_files = {filename for record in records for filename in record["fix_files"]}
    c_files = {filename for filename in all_files if filename.endswith(".c")}
    cc_files = {filename for filename in all_files if filename.endswith(".cc")}
    rename_map = {filename: filename + "c" for filename in c_files if filename + "c" in cc_files}
    for record in records:
        record["fix_files"] = [rename_map.get(filename, filename) for filename in record["fix_files"]]
