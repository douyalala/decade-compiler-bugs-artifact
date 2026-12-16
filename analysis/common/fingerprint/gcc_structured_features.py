"""Extract structured features from GCC regression tests.

The extractor reads the test_patch field and produces three groups of
prefixed tokens for TF-IDF retrieval.

1. Compiler options come from dg-options and dg-additional-options.
2. Language features include keywords in the test code and the test suite
   category inferred from its path.
3. DejaGnu directives specify the test action (compile, run, or link),
   expected diagnostics (dg-error, dg-warning, and dg-bogus), dump pass
   names, and target requirements (dg-require-effective-target). The
   extractor also handles dg-output, dg-module-cmi, dg-lto-*, and
   dg-optimized and classifies diagnostic patterns by keyword.
"""

import re
from typing import NamedTuple


class StructuredFeatures(NamedTuple):
    option_tokens: list[str]      # e.g. ["OPT_O2", "OPT_ftree_vectorize"]
    lang_tokens: list[str]        # e.g. ["LANG_template", "SUITE_g++_dg_cpp0x"]
    directive_tokens: list[str]   # e.g. ["DIR_do_run", "PASS_tree_vect", "TARGET_c__11"]


# ============================================================
# 1. Compiler options
# ============================================================

_DG_OPTIONS_RE = re.compile(
    r'\{\s*dg-(?:additional-)?options\s+"([^"]+)"', re.IGNORECASE
)

_OPTION_FLAG_RE = re.compile(r'-(?:O[0-3sg]?|f[\w-]+|m[\w-]+|W[\w-]+|g[\w-]*|std=[\w+]+)')


def _normalize_token(prefix: str, value: str) -> str:
    return prefix + re.sub(r'[^a-zA-Z0-9]', '_', value)


def extract_compiler_options(test_code_lines: list[str]) -> list[str]:
    tokens = set()
    for line in test_code_lines:
        for m in _DG_OPTIONS_RE.finditer(line):
            opts_str = m.group(1)
            for flag in _OPTION_FLAG_RE.findall(opts_str):
                tokens.add(_normalize_token("OPT_", flag.lstrip('-')))
    return sorted(tokens)


# ============================================================
# 2. Language features and test suite categories
# ============================================================

_LANG_KEYWORDS = {
    # C++ core
    "template": r'\btemplate\b',
    "concept": r'\bconcept\b',
    "requires": r'\brequires\b',
    "coroutine": r'\b(?:co_await|co_yield|co_return)\b',
    "decltype": r'\bdecltype\b',
    "constexpr": r'\bconstexpr\b',
    "consteval": r'\bconsteval\b',
    "constinit": r'\bconstinit\b',
    "namespace": r'\bnamespace\b',
    "virtual": r'\bvirtual\b',
    "override": r'\boverride\b',
    "lambda": r'\[\s*[&=]?\s*\]\s*\(',
    "auto": r'\bauto\b',
    "static_assert": r'\bstatic_assert\b',
    "structured_binding": r'\bauto\s*(?:&&?|\*)*\s*\[',
    "fold_expr": r'\(.*\.\.\..*\)',
    "cpp_module": r'\b(?:module|import)\b(?!\s*\()',
    # C features
    "restrict": r'\brestrict\b',
    "volatile": r'\bvolatile\b',
    "atomic": r'\b_Atomic\b',
    "generic": r'\b_Generic\b',
    "typedef": r'\btypedef\b',
    "alignas": r'\b(?:alignas|_Alignas)\b',
    # Control flow
    "goto": r'\bgoto\b',
    "setjmp": r'\b(?:setjmp|longjmp)\b',
    # Parallelism / intrinsics
    "openmp": r'#\s*pragma\s+omp\b',
    "openacc": r'#\s*pragma\s+acc\b',
    "inline_asm": r'\b(?:__asm__|asm)\s*(?:\bvolatile\b)?\s*\(',
    "builtin": r'\b__builtin_\w+',
    "attribute": r'\b__attribute__\s*\(\(',
    "vector_type": r'\b(?:__v\d+\w+|vector\s+\w+|__m\d+\w*)\b',
    # Fortran
    "fortran_use": r'(?i)^\s*use\s+\w+',
    "fortran_allocatable": r'(?i)\ballocatable\b',
    "fortran_character": r'(?i)\bcharacter\b',
    "fortran_subroutine": r'(?i)\bsubroutine\b',
}

_LANG_PATTERNS = {k: re.compile(v) for k, v in _LANG_KEYWORDS.items()}

_DEJAGNU_RE = re.compile(r'//\s*\{|/\*\s*\{|\{\s*dg-|\{\s*scan-|\{\s*run-')

# Map test paths in diff headers to test suite categories.
_SUITE_CATEGORIES = [
    ("g++.dg/coroutines", "cpp_coroutines"),
    ("g++.dg/concepts", "cpp_concepts"),
    ("g++.dg/modules", "cpp_modules"),
    ("g++.dg/cpp2a", "cpp20"),
    ("g++.dg/cpp1z", "cpp17"),
    ("g++.dg/cpp1y", "cpp14"),
    ("g++.dg/cpp0x", "cpp11"),
    ("g++.dg/template", "cpp_template"),
    ("g++.dg/parse", "cpp_parse"),
    ("g++.dg/warn", "cpp_warn"),
    ("g++.dg/opt", "cpp_opt"),
    ("g++.dg/abi", "cpp_abi"),
    ("g++.dg/torture", "cpp_torture"),
    ("g++.dg/ext", "cpp_ext"),
    ("g++.dg", "cpp_general"),
    ("g++.target", "cpp_target"),
    ("gcc.dg/tree-ssa", "c_tree_ssa"),
    ("gcc.dg/vect", "c_vect"),
    ("gcc.dg/analyzer", "c_analyzer"),
    ("gcc.dg/torture", "c_torture"),
    ("gcc.dg/gomp", "c_openmp"),
    ("gcc.dg/lto", "c_lto"),
    ("gcc.dg", "c_general"),
    ("gcc.target", "c_target"),
    ("gcc.c-torture", "c_torture"),
    ("gfortran.dg/gomp", "fortran_openmp"),
    ("gfortran.dg", "fortran"),
    ("c-c++-common", "c_cpp_common"),
    ("gdc.test", "d_lang"),
    ("gdc.dg", "d_lang"),
    ("gm2", "modula2"),
]


def extract_language_features(test_code_lines: list[str],
                              test_suite_paths: list[str]) -> list[str]:
    tokens = set()

    # Language keywords
    code_lines = [l for l in test_code_lines if not _DEJAGNU_RE.search(l)]
    code_text = "\n".join(code_lines)
    for name, pattern in _LANG_PATTERNS.items():
        if pattern.search(code_text):
            tokens.add(f"LANG_{name}")

    # Test suite categories
    for path in test_suite_paths:
        for prefix, category in _SUITE_CATEGORIES:
            if prefix in path:
                tokens.add(f"SUITE_{category}")
                break

    return sorted(tokens)


# ============================================================
# 3. Test directives
# ============================================================

# 3a. Basic directives such as dg-do, dg-error, and dg-warning
_BASIC_DIRECTIVE_PATTERNS = {
    "do_run": re.compile(r'\{\s*dg-do\s+run\b'),
    "do_compile": re.compile(r'\{\s*dg-do\s+compile\b'),
    "do_link": re.compile(r'\{\s*dg-do\s+link\b'),
    "do_assemble": re.compile(r'\{\s*dg-do\s+assemble\b'),
    "expect_error": re.compile(r'\{\s*dg-error\b'),
    "expect_warning": re.compile(r'\{\s*dg-warning\b'),
    "expect_bogus": re.compile(r'\{\s*dg-bogus\b'),
    "expect_note": re.compile(r'\{\s*dg-note\b'),
    "expect_message": re.compile(r'\{\s*dg-message\b'),
    "expect_output": re.compile(r'\{\s*dg-output\b'),
    "shouldfail": re.compile(r'\{\s*dg-shouldfail\b'),
    "ice": re.compile(r'\{\s*dg-ice\b'),
    "excess_errors": re.compile(r'\{\s*dg-excess-errors\b'),
    "prune_output": re.compile(r'\{\s*dg-prune-output\b'),
    "optimized": re.compile(r'\{\s*dg-optimized\b'),
    "missed": re.compile(r'\{\s*dg-missed\b'),
    "lto": re.compile(r'\{\s*dg-lto'),
    "module_cmi": re.compile(r'\{\s*dg-module-cmi\b'),
    "module_do": re.compile(r'\{\s*dg-module-do\b'),
    "add_options": re.compile(r'\{\s*dg-add-options\b'),
    "additional_sources": re.compile(r'\{\s*dg-additional-sources\b'),
    "skip_if": re.compile(r'\{\s*dg-skip-if\b'),
    "scan_tree_dump": re.compile(r'\{\s*scan-tree-dump'),
    "scan_assembler": re.compile(r'\{\s*scan-assembler'),
    "scan_ipa_dump": re.compile(r'\{\s*scan-ipa-dump'),
    "scan_rtl_dump": re.compile(r'\{\s*scan-rtl-dump'),
    "scan_lto": re.compile(r'\{\s*scan-lto'),
    "scan_offload": re.compile(r'\{\s*scan-offload'),
    "run_gcov": re.compile(r'\{\s*run-gcov'),
}

# 3b. Pass names in dump scans
_SCAN_PASS_RE = re.compile(
    r'\{\s*scan-(tree|ipa|rtl|lto|offload)-dump'
    r'(?:-(?:times|not))?\s+"[^"]*"\s+"(\w+)"'
)

# 3c. dg-require-effective-target
_REQUIRE_TARGET_RE = re.compile(r'dg-require-effective-target\s+([\w+-]+)')

# 3d. dg-add-options
_ADD_OPTIONS_RE = re.compile(r'dg-add-options\s+([\w+-]+)')

# 3e. Diagnostic keywords in dg-error and dg-warning patterns
_DIAG_KEYWORD_RE = re.compile(r'dg-(?:error|warning)\s+"([^"]{0,80})"')
_DIAG_CATEGORIES = {
    "diag_overflow": re.compile(r'overflow', re.I),
    "diag_invalid": re.compile(r'invalid', re.I),
    "diag_expected": re.compile(r'expected', re.I),
    "diag_cannot": re.compile(r'cannot', re.I),
    "diag_no_match": re.compile(r'no match', re.I),
    "diag_uninitialized": re.compile(r'uninitiali[zs]ed', re.I),
    "diag_template": re.compile(r'template', re.I),
    "diag_conversion": re.compile(r'conversion', re.I),
    "diag_deprecated": re.compile(r'deprecat', re.I),
    "diag_ambiguous": re.compile(r'ambiguous', re.I),
    "diag_constexpr": re.compile(r'constexpr|constant expression', re.I),
    "diag_delete": re.compile(r'\bdelete', re.I),
    "diag_not_declared": re.compile(r'not declared|undeclared', re.I),
    "diag_incompatible": re.compile(r'incompatible', re.I),
    "diag_unused": re.compile(r'unused', re.I),
    "diag_private": re.compile(r'private|protected|inaccessible', re.I),
    "diag_redeclare": re.compile(r'redeclar|redefin', re.I),
    "diag_shadow": re.compile(r'shadow', re.I),
    "diag_recursive": re.compile(r'recursive|infinite', re.I),
}


def extract_directives(test_code_lines: list[str]) -> list[str]:
    tokens = set()
    text = "\n".join(test_code_lines)

    # Basic directive types
    for name, pattern in _BASIC_DIRECTIVE_PATTERNS.items():
        if pattern.search(text):
            tokens.add(f"DIR_{name}")

    # Pass names in dump scans
    for m in _SCAN_PASS_RE.finditer(text):
        dump_type = m.group(1)    # tree/ipa/rtl/lto
        pass_name = m.group(2)    # vect/fre1/optimized/...
        tokens.add(f"PASS_{dump_type}_{pass_name}")

    # Effective target requirements
    for m in _REQUIRE_TARGET_RE.finditer(text):
        target = m.group(1)
        tokens.add(_normalize_token("TARGET_", target))

    # dg-add-options
    for m in _ADD_OPTIONS_RE.finditer(text):
        tokens.add(_normalize_token("ADDOPT_", m.group(1)))

    # Diagnostic keyword categories
    for m in _DIAG_KEYWORD_RE.finditer(text):
        diag_text = m.group(1)
        for cat_name, cat_pattern in _DIAG_CATEGORIES.items():
            if cat_pattern.search(diag_text):
                tokens.add(f"DIR_{cat_name}")

    return sorted(tokens)


# ============================================================
# Public interface
# ============================================================

def extract_structured_features(test_patch: str) -> StructuredFeatures:
    if not test_patch:
        return StructuredFeatures([], [], [])

    lines = _extract_added_test_lines(test_patch)
    paths = _extract_test_suite_paths(test_patch)
    if not lines:
        return StructuredFeatures([], [], [])

    return StructuredFeatures(
        option_tokens=extract_compiler_options(lines),
        lang_tokens=extract_language_features(lines, paths),
        directive_tokens=extract_directives(lines),
    )


def features_to_text(features: StructuredFeatures) -> str:
    all_tokens = features.option_tokens + features.lang_tokens + features.directive_tokens
    return " ".join(all_tokens)


# ============================================================
# Helpers for parsing the test_patch diff
# ============================================================

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")
_DIFF_META_PREFIXES = ("---", "+++", "@@", "index ", "new file", "old mode",
                       "new mode", "deleted file", "similarity index",
                       "rename from", "rename to", "Binary files")
_LEAK_PREFIX = ("* gcc/", "* libgomp/", "* libstdc++", "PR ")


def _extract_added_test_lines(patch: str) -> list[str]:
    lines = []
    in_test_diff = False

    for line in patch.split("\n"):
        m = _DIFF_HEADER_RE.match(line)
        if m:
            fpath = m.group(2)
            in_test_diff = ("test" in fpath.lower())
            continue

        if not in_test_diff:
            continue

        if line.startswith(_DIFF_META_PREFIXES):
            continue

        if not line.startswith("+"):
            continue

        code_line = line[1:]
        stripped = code_line.strip()

        if not stripped:
            continue
        if any(stripped.startswith(p) for p in _LEAK_PREFIX):
            continue

        lines.append(code_line)

    return lines


def _extract_test_suite_paths(patch: str) -> list[str]:
    paths = []
    for m in _DIFF_HEADER_RE.finditer(patch):
        fpath = m.group(2)
        if "test" in fpath.lower():
            paths.append(fpath)
    return paths


# ============================================================
# Debugging and summary statistics
# ============================================================

if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from data_loader import load_all_gcc_bugs

    bugs = load_all_gcc_bugs()
    print(f"Total bugs: {len(bugs)}")

    n_with_features = 0
    opt_counter, lang_counter, dir_counter = {}, {}, {}

    for bug in bugs:
        sf = extract_structured_features(bug["test_patch"])
        text = features_to_text(sf)
        if text.strip():
            n_with_features += 1
        for t in sf.option_tokens:
            opt_counter[t] = opt_counter.get(t, 0) + 1
        for t in sf.lang_tokens:
            lang_counter[t] = lang_counter.get(t, 0) + 1
        for t in sf.directive_tokens:
            dir_counter[t] = dir_counter.get(t, 0) + 1

    print(f"\nBugs with structured features: {n_with_features} "
          f"({n_with_features/len(bugs)*100:.0f}%)")
    print(f"Unique tokens: OPT={len(opt_counter)} LANG={len(lang_counter)} DIR={len(dir_counter)}")

    print(f"\n--- Compiler Options (top 20) ---")
    for t, c in sorted(opt_counter.items(), key=lambda x: -x[1])[:20]:
        print(f"  {t:<40} {c:>5}")

    print(f"\n--- Language Features + Suite (top 25) ---")
    for t, c in sorted(lang_counter.items(), key=lambda x: -x[1])[:25]:
        print(f"  {t:<40} {c:>5}")

    print(f"\n--- Directives + Passes + Targets (top 40) ---")
    for t, c in sorted(dir_counter.items(), key=lambda x: -x[1])[:40]:
        print(f"  {t:<40} {c:>5}")
