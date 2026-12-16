"""Extract structured features from the problem_statement of a GCC bug report.

The extractor reads compiler options from gcc, g++, and gfortran command
lines and language keywords from code snippets. It extracts pass names and
diagnostic categories from internal compiler error (ICE) backtraces and
error messages.
"""

import re
from typing import NamedTuple


class ReportFeatures(NamedTuple):
    option_tokens: list[str]
    lang_tokens: list[str]
    directive_tokens: list[str]


# ============================================================
# 1. Compiler options from gcc, g++, and gfortran command lines
# ============================================================

_GCC_CMDLINE_RE = re.compile(
    r'(?:^|\s)(?:gcc|g\+\+|gfortran|cc1|cc1plus|x86_64-\S*-g(?:cc|\+\+)|'
    r'aarch64-\S*-g(?:cc|\+\+))\s+(.+)',
    re.MULTILINE
)

_OPTION_FLAG_RE = re.compile(r'-(?:O[0-3sg]?|f[\w-]+|m[\w-]+|W[\w-]+|g[\w-]*|std=[\w+]+)')

_PARAM_RE = re.compile(r'--param[= ]([\w-]+=\w+)')

_NOISE_OPT_RE = re.compile(
    r'^(?:gnu|multilib|family|gettext|freport_bug|'
    r'gnu_gcc|gnu_ld|gnu_as|gnu_unique_object|'
    r'gcc|g__|march$|mtune$|g$|gdb|'
    r'Werror|fPIC|fPIE|fpic|fpie|shared|'
    r'fstack_protector|fexceptions|fno_common|'
    r'MD|MF|MT|MMD|MP)$'
)


def _normalize_token(prefix: str, value: str) -> str:
    return prefix + re.sub(r'[^a-zA-Z0-9]', '_', value)


def extract_options_from_report(text: str) -> list[str]:
    tokens = set()

    for m in _GCC_CMDLINE_RE.finditer(text):
        cmdline = m.group(1)
        for flag in _OPTION_FLAG_RE.findall(cmdline):
            normalized = flag.lstrip('-')
            tok = _normalize_token("OPT_", normalized)
            if not _NOISE_OPT_RE.match(tok[4:]):
                tokens.add(tok)

    lines = text.split('\n')
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('$') or stripped.startswith('%'):
            stripped = stripped[1:].strip()
        if re.match(r'(?:gcc|g\+\+|gfortran)\s+', stripped):
            for flag in _OPTION_FLAG_RE.findall(stripped):
                normalized = flag.lstrip('-')
                tok = _normalize_token("OPT_", normalized)
                if not _NOISE_OPT_RE.match(tok[4:]):
                    tokens.add(tok)

    flag_patterns = re.findall(r'(?:with|using|flags?|option)\s+[`\'"]?(-(?:O[0-3sg]?|f[\w-]+|m[\w-]+|W[\w-]+|std=[\w+]+))', text, re.I)
    for flag in flag_patterns:
        normalized = flag.lstrip('-')
        tok = _normalize_token("OPT_", normalized)
        if not _NOISE_OPT_RE.match(tok[4:]):
            tokens.add(tok)

    return sorted(tokens)


# ============================================================
# 2. Language features from code snippets in the report
# ============================================================

_LANG_KEYWORDS = {
    "template": re.compile(r'\btemplate\s*<'),
    "concept": re.compile(r'\bconcept\b'),
    "requires": re.compile(r'\brequires\b'),
    "coroutine": re.compile(r'\b(?:co_await|co_yield|co_return)\b'),
    "decltype": re.compile(r'\bdecltype\b'),
    "constexpr": re.compile(r'\bconstexpr\b'),
    "consteval": re.compile(r'\bconsteval\b'),
    "constinit": re.compile(r'\bconstinit\b'),
    "namespace": re.compile(r'\bnamespace\b'),
    "virtual": re.compile(r'\bvirtual\b'),
    "override": re.compile(r'\boverride\b'),
    "lambda": re.compile(r'\[\s*[&=]?\s*\]\s*\('),
    "auto": re.compile(r'\bauto\b'),
    "static_assert": re.compile(r'\bstatic_assert\b'),
    "structured_binding": re.compile(r'\bauto\s*(?:&&?|\*)*\s*\['),
    "cpp_module": re.compile(r'\b(?:module|import)\b(?!\s*\()'),
    "restrict": re.compile(r'\brestrict\b'),
    "volatile": re.compile(r'\bvolatile\b'),
    "atomic": re.compile(r'\b_Atomic\b'),
    "generic": re.compile(r'\b_Generic\b'),
    "typedef": re.compile(r'\btypedef\b'),
    "alignas": re.compile(r'\b(?:alignas|_Alignas)\b'),
    "goto": re.compile(r'\bgoto\b'),
    "setjmp": re.compile(r'\b(?:setjmp|longjmp)\b'),
    "openmp": re.compile(r'(?:#\s*pragma\s+omp\b|!\$omp\b)', re.I),
    "openacc": re.compile(r'#\s*pragma\s+acc\b'),
    "inline_asm": re.compile(r'\b(?:__asm__|asm)\s*(?:\bvolatile\b)?\s*\('),
    "builtin": re.compile(r'\b__builtin_\w+'),
    "attribute": re.compile(r'\b__attribute__\s*\(\('),
    "vector_type": re.compile(r'\b(?:__v\d+\w+|vector\s+\w+|__m\d+\w*)\b'),
    "fortran_use": re.compile(r'(?i)^\s*use\s+\w+', re.MULTILINE),
    "fortran_allocatable": re.compile(r'(?i)\ballocatable\b'),
    "fortran_character": re.compile(r'(?i)\bcharacter\s*\('),
    "fortran_subroutine": re.compile(r'(?i)\bsubroutine\b'),
}

_COMPONENT_LANG_MAP = {
    "c++": ["LANG_cpp"],
    "c": ["LANG_c"],
    "fortran": ["LANG_fortran"],
    "d": ["LANG_d"],
    "middle-end": [],
    "tree-optimization": [],
    "rtl-optimization": [],
    "target": [],
}


def extract_lang_from_report(text: str, component: str = "") -> list[str]:
    tokens = set()

    for name, pattern in _LANG_KEYWORDS.items():
        if pattern.search(text):
            tokens.add(f"LANG_{name}")

    comp_lower = component.lower()
    for comp_key, comp_tokens in _COMPONENT_LANG_MAP.items():
        if comp_key in comp_lower:
            tokens.update(comp_tokens)
            break

    return sorted(tokens)


# ============================================================
# 3. Pass names, ICE types, and error categories
# ============================================================

_ICE_PASS_RE = re.compile(
    r'during\s+(?:GIMPLE|RTL|IPA)\s+pass:\s+(\w+)',
    re.IGNORECASE
)

_ICE_IN_RE = re.compile(
    r'internal compiler error:\s+in\s+(\w+),\s+at\s+([\w/.-]+)',
)

_ICE_SOURCE_FILE_RE = re.compile(
    r'at\s+(gcc/[\w/-]+\.(?:cc|c|h)):(\d+)',
)

_GIMPLE_PASS_MENTION_RE = re.compile(
    r'\b((?:tree-)?(?:vect|fre|sra|dom|dse|dce|ccp|vrp|evrp|reassoc|'
    r'forwprop|phiopt|slsr|sink|pre|ch|lim|isel|ifcombine|widening_mul|'
    r'sccopy|cunrolli|sccp|ssa|strlen|switchconv|ifcvt|iv[-_]opts|'
    r'uninit|split-paths|copyrename|lower|omp|pta|alias|modref|'
    r'scev|ranger|loop|niter|unroll|peel|split|'
    r'objsz|inlining|ipa[-_]cp|ipa[-_]sra|ipa[-_]icf|ipa[-_]modref|'
    r'ipa[-_]prop|ipa[-_]inline|ipa[-_]vrp|ipa[-_]devirt|'
    r'ipa[-_]reference|ipa[-_]profile|ipa[-_]pure[-_]const))\b',
    re.I
)

_TARGET_TRIPLE_RE = re.compile(
    r'\b(x86_64|i[3-7]86|aarch64|arm|riscv|mips|powerpc|ppc|'
    r's390|sparc|loongarch|avr|bpf|nvptx|amdgcn)(?:-\w+)*\b',
    re.I
)

_SYMPTOM_PATTERNS = {
    "symptom_ice": re.compile(r'internal compiler error|ICE\b|segfault|segmentation fault', re.I),
    "symptom_wrong_code": re.compile(r'wrong[- ]code|miscompil|incorrect.{0,20}(?:code|result|output|optimiz)', re.I),
    "symptom_rejects_valid": re.compile(r'rejects[- ]valid|fails to compile|should compile|bogus error', re.I),
    "symptom_accepts_invalid": re.compile(r'accepts[- ]invalid|should.{0,10}reject|missing.{0,10}error', re.I),
    "symptom_infinite_loop": re.compile(r'infinite loop|hang|timeout|does not terminate', re.I),
    "symptom_excessive_memory": re.compile(r'excessive memory|memory.{0,10}usage|OOM\b|out of memory', re.I),
}

_DIAG_CATEGORIES = {
    "diag_overflow": re.compile(r'overflow', re.I),
    "diag_invalid": re.compile(r'invalid', re.I),
    "diag_expected": re.compile(r"expected '", re.I),
    "diag_cannot": re.compile(r'cannot\b', re.I),
    "diag_no_match": re.compile(r'no match|no viable', re.I),
    "diag_uninitialized": re.compile(r'uninitiali[zs]ed', re.I),
    "diag_template": re.compile(r'template.{0,30}(?:argument|parameter|deduction|substitution)', re.I),
    "diag_conversion": re.compile(r'conversion', re.I),
    "diag_deprecated": re.compile(r'deprecat', re.I),
    "diag_ambiguous": re.compile(r'ambiguous', re.I),
    "diag_constexpr": re.compile(r'constexpr|constant expression', re.I),
    "diag_not_declared": re.compile(r'not declared|undeclared', re.I),
    "diag_incompatible": re.compile(r'incompatible', re.I),
    "diag_unused": re.compile(r'unused', re.I),
    "diag_shadow": re.compile(r'shadows?\b', re.I),
    "diag_redeclare": re.compile(r'redeclar|redefin', re.I),
}


def extract_directives_from_report(text: str, keywords: str = "") -> list[str]:
    tokens = set()

    for m in _ICE_PASS_RE.finditer(text):
        pass_name = m.group(1)
        tokens.add(f"PASS_report_{pass_name}")

    for m in _GIMPLE_PASS_MENTION_RE.finditer(text):
        tokens.add(f"PASS_report_{m.group(1).lower().replace('-', '_')}")

    for m in _ICE_IN_RE.finditer(text):
        func_name = m.group(1)
        source_file = m.group(2)
        basename = source_file.split('/')[-1].split('.')[0]
        tokens.add(f"ICE_func_{func_name}")
        tokens.add(f"ICE_file_{basename}")

    for m in _TARGET_TRIPLE_RE.finditer(text):
        arch = m.group(1).lower()
        tokens.add(f"TARGET_{arch}")

    for name, pattern in _SYMPTOM_PATTERNS.items():
        if pattern.search(text):
            tokens.add(f"DIR_{name}")

    full_text = text + " " + keywords
    for name, pattern in _DIAG_CATEGORIES.items():
        if pattern.search(full_text):
            tokens.add(f"DIR_{name}")

    kw_lower = keywords.lower()
    kw_tokens = {
        "ice-on-valid-code": "DIR_symptom_ice",
        "ice-on-invalid-code": "DIR_symptom_ice",
        "wrong-code": "DIR_symptom_wrong_code",
        "rejects-valid": "DIR_symptom_rejects_valid",
        "accepts-invalid": "DIR_symptom_accepts_invalid",
        "missed-optimization": "DIR_missed_optimization",
    }
    for kw, tok in kw_tokens.items():
        if kw in kw_lower:
            tokens.add(tok)

    return sorted(tokens)


# ============================================================
# Public interface
# ============================================================

def extract_report_features(bug: dict) -> ReportFeatures:
    text = bug.get("problem_statement", "")
    component = bug.get("component", "")
    keywords = bug.get("keywords", [])
    if isinstance(keywords, list):
        keywords = " ".join(keywords)

    if not text.strip():
        return ReportFeatures([], [], [])

    return ReportFeatures(
        option_tokens=extract_options_from_report(text),
        lang_tokens=extract_lang_from_report(text, component),
        directive_tokens=extract_directives_from_report(text, keywords),
    )


def report_features_to_text(features: ReportFeatures) -> str:
    all_tokens = features.option_tokens + features.lang_tokens + features.directive_tokens
    return " ".join(all_tokens)


# ============================================================
# Debugging and summary statistics
# ============================================================

if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from data_loader import load_all_gcc_bugs
    from structured_features import extract_structured_features, features_to_text

    bugs = load_all_gcc_bugs()
    print(f"Total bugs: {len(bugs)}")

    n_report = 0
    n_test = 0
    opt_r, lang_r, dir_r = {}, {}, {}
    opt_t, lang_t, dir_t = {}, {}, {}

    overlap_opt, overlap_lang, overlap_dir = 0, 0, 0
    total_with_both = 0

    for bug in bugs:
        rf = extract_report_features(bug)
        rt = report_features_to_text(rf)
        if rt.strip():
            n_report += 1

        sf = extract_structured_features(bug.get("test_patch", ""))
        st = features_to_text(sf)
        if st.strip():
            n_test += 1

        for t in rf.option_tokens:
            opt_r[t] = opt_r.get(t, 0) + 1
        for t in rf.lang_tokens:
            lang_r[t] = lang_r.get(t, 0) + 1
        for t in rf.directive_tokens:
            dir_r[t] = dir_r.get(t, 0) + 1

        if rt.strip() and st.strip():
            total_with_both += 1
            r_opt = set(rf.option_tokens)
            t_opt = set(sf.option_tokens)
            if r_opt & t_opt:
                overlap_opt += 1
            r_lang = set(rf.lang_tokens)
            t_lang = set(sf.lang_tokens)
            if r_lang & t_lang:
                overlap_lang += 1
            r_dir = set(t for t in rf.directive_tokens if t.startswith("PASS_"))
            t_dir = set(t.replace("PASS_tree_", "PASS_report_").replace("PASS_ipa_", "PASS_report_")
                       for t in sf.directive_tokens if t.startswith("PASS_"))
            if r_dir & t_dir:
                overlap_dir += 1

    print(f"\nReport features coverage: {n_report}/{len(bugs)} ({n_report/len(bugs)*100:.1f}%)")
    print(f"Test patch features coverage: {n_test}/{len(bugs)} ({n_test/len(bugs)*100:.1f}%)")

    print(f"\nReport feature tokens:")
    print(f"  OPT: {len(opt_r)} unique tokens")
    print(f"  LANG: {len(lang_r)} unique tokens")
    print(f"  DIR/PASS/TARGET: {len(dir_r)} unique tokens")

    print(f"\n--- Report Options (top 20) ---")
    for t, c in sorted(opt_r.items(), key=lambda x: -x[1])[:20]:
        print(f"  {t:<45} {c:>5}")

    print(f"\n--- Report Language (top 20) ---")
    for t, c in sorted(lang_r.items(), key=lambda x: -x[1])[:20]:
        print(f"  {t:<45} {c:>5}")

    print(f"\n--- Report Directives (top 30) ---")
    for t, c in sorted(dir_r.items(), key=lambda x: -x[1])[:30]:
        print(f"  {t:<45} {c:>5}")

    if total_with_both > 0:
        print(f"\n--- Feature Overlap (when both have features, n={total_with_both}) ---")
        print(f"  OPT overlap: {overlap_opt}/{total_with_both} ({overlap_opt/total_with_both*100:.1f}%)")
        print(f"  LANG overlap: {overlap_lang}/{total_with_both} ({overlap_lang/total_with_both*100:.1f}%)")
        print(f"  PASS overlap: {overlap_dir}/{total_with_both} ({overlap_dir/total_with_both*100:.1f}%)")
