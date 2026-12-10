"""
LLVM-side report feature extractor (analogous to report_features.py for GCC).

From an LLVM bug report (`problem_statement`),
extract three-dim tokens using regex only:

  * Compiler options (OPT_):  ``clang``/``clang++``/``opt``/``llc`` command
    lines pasted in the report, plus ``-passes=`` / ``-mtriple=`` / etc.
  * Language features (LANG_): source-code keywords (C/C++/Fortran), LLVM IR
    intrinsics mentioned in the report body, dialect / target hints.
  * Directives (DIR_/PASS_/TOOL_): ICE stack frames, ``pass X on function Y``
    mentions, target triples, symptom keywords, label-derived symptom, tool
    names appearing in the traceback (``opt`` / ``llc`` / ``clang`` / etc.).

The output is intentionally symmetric to test-side ``llvm_structured_features``
so late fusion at query time can pool signal from either the developer-supplied
test or the user-supplied report.
"""

from __future__ import annotations
import re
from typing import NamedTuple


class LlvmReportFeatures(NamedTuple):
    option_tokens: list[str]
    lang_tokens: list[str]
    directive_tokens: list[str]


def _normalize_token(prefix: str, value: str) -> str:
    return prefix + re.sub(r"[^a-zA-Z0-9]", "_", value)


# ---------------------------------------------------------------------------
# 1. Compiler options
# ---------------------------------------------------------------------------

URL = re.compile(r'(?:https?://|ftp://|www\.)[^\s<>`"\]]+', re.I)
# Preserve Markdown link labels, remove destinations and HTML tags, not C++ templates.
HTML = re.compile(r"</?(?:a|details|summary|pre|code|br|p|div|span|img)\b[^>]*>", re.I)
FLAG = re.compile(
    r"""(?<![\w./-])(?P<flag>--param(?:[= \t]+)[\w-]+=[\w.+-]+|-(?:O(?:fast|[0-3gsz])|std=[\w+.-]+|[fmW][\w-]+(?:=(?:"[^"\n]*"|'[^'\n]*'|[^\s`"'<>;]+))?|g(?:gdb\d*|dwarf-\d+|[0-3])?|Xclang))(?=$|[\s`"'.,;:)\]}])"""
)
PASSES = re.compile(r"""(?<![\w/-])-passes=(?:"([^"\n]+)"|'([^'\n]+)'|([^\s`"']+))""")
FLAG_FOR_LANGUAGE = re.compile(r'(?<![\w])--?[A-Za-z][\w+.-]*(?:=[^\s`"\n]+)?')


def clean(text):
    text = URL.sub(" ", text or "")
    text = re.sub(r"\]\([^\s)]*\)", "]", text)
    return HTML.sub(" ", text)


def normalize(prefix, value):
    value = (
        value.replace("c++", "cpp")
        .replace("gnu++", "gnupp")
        .replace("clang++", "clangpp")
        .replace("g++", "gpp")
    )
    return prefix + re.sub(r"[^a-zA-Z0-9]", "_", value)


_IR_TARGET_TRIPLE_RE = re.compile(r'target\s+triple\s*=\s*"([^"]+)"')
_IR_TARGET_DATALAYOUT_RE = re.compile(r'target\s+datalayout\s*=\s*"([^"]+)"')

_NOISE_OPT_RE = re.compile(
    r"^(?:MD|MF|MT|MMD|MP|shared|Werror|fPIC|fPIE|fpic|fpie|c|E|S|o|"
    r"fstack_protector|fexceptions|fno_common)$"
)


def extract_options_from_report(text):
    tokens = set()
    for m in FLAG.finditer(text):
        value = m["flag"].lstrip("-").strip().replace('"', "").replace("'", "")
        value = re.sub(r"^param[= \t]+", "param_", value)
        # A trailing full stop is prose punctuation, not an option value.
        value = value.rstrip(".,")
        if _NOISE_OPT_RE.fullmatch(normalize("", value)):
            continue
        if value.startswith("mattr="):
            for attr in value.split("=", 1)[1].split(","):
                if attr:
                    tokens.add(
                        normalize(
                            "OPT_mattr_",
                            ("enable_" if attr[0] != "-" else "disable_")
                            + attr.lstrip("+-"),
                        )
                    )
        elif value.startswith("mtriple="):
            tokens.add(normalize("OPT_mtriple_", value.split("=", 1)[1].split("-")[0]))
        else:
            tokens.add(normalize("OPT_", value))
    for m in PASSES.finditer(text):
        pipeline = next(x for x in m.groups() if x is not None)
        # Angle-bracket contents are pass parameters; parentheses delimit adaptors.
        pipeline = re.sub(r"<[^<>]*>", "", pipeline)
        for token in re.findall(r"[A-Za-z][A-Za-z0-9_.-]*", pipeline):
            tokens.add(normalize("PASS_", token))
    for m in _IR_TARGET_TRIPLE_RE.finditer(text):
        tokens.add(normalize("OPT_ir_triple_", m.group(1).split("-")[0]))
    if _IR_TARGET_DATALAYOUT_RE.search(text):
        tokens.add("OPT_ir_has_datalayout")
    return sorted(tokens)


_LANG_KEYWORDS = {
    "template": re.compile("\\btemplate\\s*<", 32),
    "concept": re.compile(
        "(?:[`'\"]concept[`'\"]|\\bconcept\\s+(?:keyword|specifier|clause|expression|declaration)\\b|\\b(?:keyword|specifier)\\s+concept\\b)|\\bconcept\\s+\\w+\\s*=",
        32,
    ),
    "requires": re.compile(
        "(?:[`'\"]requires[`'\"]|\\brequires\\s+(?:keyword|specifier|clause|expression|declaration)\\b|\\b(?:keyword|specifier)\\s+requires\\b)|\\brequires\\s*(?:\\(|\\{|(?:[\\w:]+\\s*<)|(?:true|false)\\b)|\\brequires\\s+[\\w:]+\\s*(?:\\{|;)",
        32,
    ),
    "coroutine": re.compile("\\b(?:co_await|co_yield|co_return)\\b", 32),
    "decltype": re.compile("\\bdecltype\\b", 32),
    "constexpr": re.compile("\\bconstexpr\\b", 32),
    "consteval": re.compile("\\bconsteval\\b", 32),
    "constinit": re.compile("\\bconstinit\\b", 32),
    "namespace": re.compile("\\bnamespace\\b", 32),
    "virtual": re.compile(
        "(?:[`'\"]virtual[`'\"]|\\bvirtual\\s+(?:keyword|specifier|clause|expression|declaration)\\b|\\b(?:keyword|specifier)\\s+virtual\\b)|\\bvirtual\\s+(?:functions?|methods?|destructors?|inheritance|bases?|dispatch)\\b|\\bvirtual\\s+(?:(?:[\\w:<>]+[&*]?\\s+)*)(?:~?\\w+)\\s*\\(",
        32,
    ),
    "override": re.compile(
        "(?:[`'\"]override[`'\"]|\\boverride\\s+(?:keyword|specifier|clause|expression|declaration)\\b|\\b(?:keyword|specifier)\\s+override\\b)|\\)\\s*(?:const\\s*)?(?:noexcept\\s*)?(?:final\\s*)?override\\b",
        32,
    ),
    "lambda": re.compile(
        "\\[(?:[^\\]\\n]*)\\]\\s*(?:<[^>\\n]+>\\s*)?(?:\\([^\\n]*?\\)\\s*)?(?:mutable\\s*)?(?:constexpr\\s*)?(?:noexcept\\s*)?(?:->[^\\n{]+)?\\{",
        32,
    ),
    "auto": re.compile(
        "(?:[`'\"]auto[`'\"]|\\bauto\\s+(?:keyword|specifier|clause|expression|declaration)\\b|\\b(?:keyword|specifier)\\s+auto\\b)|\\bauto\\s+(?:(?:const\\s*)?[&*]*\\s*)(?:\\w+\\s*(?:[=;({\\[])|\\[)|\\bdecltype\\s*\\(\\s*auto\\s*\\)",
        32,
    ),
    "static_assert": re.compile("\\bstatic_assert\\b", 32),
    "cpp_module": re.compile(
        '\\bC\\+\\+\\s*(?:20\\s*)?modules?\\b|\\bexport\\s+(?:module|import)\\b|^\\s*(?:module\\s*(?:;|[\\w.:]+\\s*;)|import\\s+[\\w.:<>"/]+\\s*;)',
        40,
    ),
    "restrict": re.compile("\\brestrict\\b", 32),
    "volatile": re.compile("\\bvolatile\\b", 32),
    "atomic": re.compile("\\b_Atomic\\b|\\batomic\\b", 32),
    "generic": re.compile("\\b_Generic\\b", 32),
    "typedef": re.compile("\\btypedef\\b", 32),
    "alignas": re.compile("\\b(?:alignas|_Alignas)\\b", 32),
    "goto": re.compile("\\bgoto\\b", 32),
    "setjmp": re.compile("\\b(?:setjmp|longjmp)\\b", 32),
    "openmp": re.compile("#\\s*pragma\\s+omp\\b|!\\$omp\\b", 34),
    "openacc": re.compile("#\\s*pragma\\s+acc\\b|!\\$acc\\b", 34),
    "inline_asm": re.compile("\\b(?:__asm__|asm)\\s*(?:\\bvolatile\\b)?\\s*\\(", 32),
    "builtin": re.compile("\\b__builtin_\\w+", 32),
    "attribute": re.compile("\\b__attribute__\\s*\\(\\(", 32),
    "cuda": re.compile("__device__|__global__|\\bcuda\\b", 34),
    "opencl": re.compile("\\bkernel\\s+void\\b|__kernel|SPIR-V|opencl", 34),
    "hlsl": re.compile("\\bhlsl\\b|\\.hlsl\\b|dxil|SV_Target", 34),
    "fortran_use": re.compile(
        "^\\s*use(?:\\s*,\\s*(?:non_)?intrinsic\\s*::\\s*|\\s*(?:::)?\\s+)[A-Za-z]\\w*\\s*(?:,\\s*only\\s*:[^\\n]*|![^\\n]*)?\\s*$",
        42,
    ),
    "fortran_allocatable": re.compile("(?i)\\ballocatable\\b", 34),
    "fortran_subroutine": re.compile("(?i)\\bsubroutine\\b", 34),
    "polly": re.compile("-polly-|polly:", 32),
    "flang_dialect": re.compile("\\bfir\\.\\w+|\\bhlfir\\.\\w+", 32),
    "structured_binding": re.compile("\\bauto\\s*(?:&&?|\\*)*\\s*\\[", 32),
    "fortran_character": re.compile("(?i)\\bcharacter\\s*\\(", 34),
}

_INTRINSIC_RE = re.compile(r"@llvm\.([\w]+(?:\.[\w]+){0,3})")
_INTRINSIC_STRIP_TYPE_RE = re.compile(
    r"\.(?:p\d+i?\w*|v\d+\w+|nxv\d+\w+|i\d+|f\d+|v\d+f\d+).*$"
)


def _canonical_intrinsic(name: str) -> str:
    name = _INTRINSIC_STRIP_TYPE_RE.sub("", name)
    return ".".join(name.split(".")[:3])


_DIALECT_TEXT_PATTERNS = {
    "LANG_llvm_ir": re.compile(
        r"\bLLVM IR\b|\.ll\b|target\s+triple|target\s+datalayout", re.I
    ),
    "LANG_mlir": re.compile(r"\bMLIR\b|\.mlir\b"),
    "LANG_tblgen": re.compile(r"\bTableGen\b|\.td\b"),
    "LANG_asm_test": re.compile(r"\.(?:s|asm)\b"),
    "LANG_llvm_bc": re.compile(r"\.bc\b"),
}

OPCODES = "store load call invoke getelementptr bitcast zext sext trunc icmp fcmp br ret alloca phi extractelement insertelement shufflevector fneg fadd fmul fdiv fsub udiv sdiv urem srem shl lshr ashr xor add sub mul and or fptoui fptosi uitofp sitofp freeze atomicrmw cmpxchg landingpad resume unreachable switch indirectbr catchswitch catchpad cleanuppad cleanupret catchret callbr fence va_arg extractvalue insertvalue select addrspacecast ptrtoint inttoptr fpext fptrunc".split()
IR_LINE = re.compile(
    r'^\s*(?:[%@][\w.$"-]+\s*=\s*)?(?:(?:tail|musttail|notail)\s+)?('
    + "|".join(sorted(OPCODES, key=len, reverse=True))
    + r")\s+(.*)$",
    re.M,
)
IR_TYPES = r"(?:void|i\d+|half|bfloat|float|double|fp128|x86_fp80|ppc_fp128|ptr|label|token|metadata|<|\{|\[|%[\w.$]+)"
IR_LEAD = re.compile(
    r"^(?:(?:volatile|atomic|inbounds|nuw|nsw|exact|fast|nnan|ninf|nsz|arcp|contract|afn|reassoc|eq|ne|ugt|uge|ult|ule|sgt|sge|slt|sle|oeq|ogt|oge|olt|ole|one|ord|uno|ueq|une|true|false|noundef|nonnull|noalias|zeroext|signext|fastcc|coldcc)\s+)*"
    + IR_TYPES
    + r"(?=\b|\s|[<{\[%])"
)
_IR_ATTR_RE = re.compile(
    r"\b(noundef|nofree|nosync|nounwind|willreturn|readonly|readnone|writeonly|"
    r"argmemonly|inaccessiblememonly|speculatable|convergent|dereferenceable|"
    r"nonnull|noalias|byval|inreg|nest|sret|swiftself|swifterror|"
    r"zeroext|signext|immarg|allocsize|preallocated|elementtype|hot|cold|"
    r"inlinehint|noinline|nomerge|noreturn|norecurse|nobuiltin|optsize|"
    r"optnone|alwaysinline|sanitize_address|sanitize_thread|sanitize_memory|"
    r"sanitize_hwaddress|memtag|allocptr|allockind)\b"
)

_IR_TYPE_RE = re.compile(
    r'(vscale x \d+ x |\<\d+ x |ptr\s+addrspace|target\("([\w.]+)"\))'
)

_METADATA_NAMED = re.compile(
    "!(?:llvm\\.)?(dbg|tbaa|loop|prof|range|alias\\.scope|noalias|nosanitize|callees|kcfi_type|absolute_symbol|associated|section_prefix)\\b",
    32,
)

_MLIR_DIALECT_RE = re.compile(
    '(?<![\\w.])([a-z_][a-z0-9_]*)\\.[a-z_][a-z0-9_.]*(?=\\s|[\\"(])', 32
)
_MLIR_KNOWN_DIALECTS = {
    "affine",
    "arith",
    "bufferization",
    "cf",
    "complex",
    "emitc",
    "func",
    "gpu",
    "index",
    "linalg",
    "llvm",
    "math",
    "memref",
    "nvgpu",
    "nvvm",
    "omp",
    "pdl",
    "pdl_interp",
    "quant",
    "rocdl",
    "scf",
    "shape",
    "spirv",
    "tensor",
    "tosa",
    "transform",
    "vector",
    "x86vector",
}

_CCONV_RE = re.compile(
    r"\b(?:fastcc|coldcc|x86_intrcc|x86_fastcallcc|x86_stdcallcc|x86_thiscallcc|"
    r"x86_regcallcc|arm_apcscc|arm_aapcscc|arm_aapcs_vfpcc|aarch64_vector_pcs|"
    r"aarch64_sve_vector_pcs|amdgpu_kernel|amdgpu_ps|amdgpu_cs|amdgpu_vs|amdgpu_gs|"
    r"amdgpu_hs|amdgpu_ls|amdgpu_es|spir_kernel|spir_func|swiftcc|swifttailcc|"
    r"tailcc|ghccc|hhvmcc|preserve_mostcc|preserve_allcc|cxx_fast_tlscc|"
    r"cfguard_checkcc|webkit_jscc|anyregcc)\b"
)

_ATTR_GROUP_RE = re.compile(r"attributes\s+#\d+\s*=\s*\{([^}]+)\}")


def extract_lang_from_report(text: str, labels: list[str]) -> list[str]:
    tokens = set()
    for name, pat in _LANG_KEYWORDS.items():
        if pat.search(text):
            tokens.add(f"LANG_{name}")
    for name, pat in _DIALECT_TEXT_PATTERNS.items():
        if pat.search(text):
            tokens.add(name)
    # LLVM intrinsics mentioned in report
    for m in _INTRINSIC_RE.finditer(text):
        tokens.add(
            _normalize_token("LANG_llvm_intr_", _canonical_intrinsic(m.group(1)))
        )
    for m in _IR_ATTR_RE.finditer(text):
        tokens.add(_normalize_token("ATTR_", m.group(1)))
    for m in _ATTR_GROUP_RE.finditer(text):
        for attr in re.split(r"\s+", m.group(1)):
            attr = attr.strip(",")
            if not attr:
                continue
            kv = re.match(r'"([\w.-]+)"\s*=\s*"([^"]*)"', attr)
            if kv:
                key = kv.group(1)
                val = kv.group(2)
                tokens.add(_normalize_token("ATTRKV_", key))
                if val and len(val) <= 30:
                    tokens.add(_normalize_token("ATTRKV_", f"{key}_{val}"))
                continue
            simple = re.match(r"([a-z_][\w-]*)", attr)
            if simple:
                tokens.add(_normalize_token("ATTR_", simple.group(1)))
    for m in _CCONV_RE.finditer(text):
        tokens.add(_normalize_token("CCONV_", m.group(0)))
    for m in _IR_TYPE_RE.finditer(text):
        raw = m.group(1)
        if "target" in raw and m.group(2):
            tokens.add(_normalize_token("TYPE_target_", m.group(2)))
        elif "addrspace" in raw:
            tokens.add("TYPE_addrspace")
        elif "vscale" in raw:
            tokens.add("TYPE_scalable_vec")
        else:
            tokens.add("TYPE_fixed_vec")
    for m in _METADATA_NAMED.finditer(text):
        tokens.add(_normalize_token("MD_", m.group(1)))
    for m in _MLIR_DIALECT_RE.finditer(text):
        dialect = m.group(1)
        if dialect in _MLIR_KNOWN_DIALECTS:
            tokens.add(_normalize_token("DIALECT_", dialect))
    for generic in ("hot", "cold"):
        if not re.search(
            r"(?:attributes[^\n]*|(?:define|declare|call|invoke)[^\n]*|[`\"])\b"
            + generic
            + r"\b",
            text,
        ):
            tokens.discard("ATTR_" + generic)
    for m in IR_LINE.finditer(text):
        op, tail = m.groups()
        valid = bool(IR_LEAD.match(tail))
        if op == "fence":
            valid = bool(
                re.match(
                    r'(?:syncscope\("[^"]+"\)\s+)?(?:acquire|release|acq_rel|seq_cst)\b',
                    tail,
                )
            )
        elif op == "atomicrmw":
            valid = bool(
                re.match(r"(?:volatile\s+)?[a-z_]+\s+(?:ptr|[\w.%]+\*)\s", tail)
            )
        elif op == "cmpxchg":
            valid = bool(IR_LEAD.match(re.sub(r"^(?:(?:weak|volatile)\s+)+", "", tail)))
        elif op in ("catchswitch", "catchpad", "cleanuppad"):
            valid = bool(re.match(r"within\s+(?:none|%[\w.]+)", tail))
        elif op in ("cleanupret", "catchret"):
            valid = bool(re.match(r"from\s+%[\w.]+", tail))
        if valid:
            tokens.add("OP_" + op)
    for group in _ATTR_GROUP_RE.finditer(text):
        for m in re.finditer(r'"([\w.-]+)"\s*=\s*"([^"]*)"', group.group(1)):
            key, val = m.groups()
            tokens.add(normalize("ATTRKV_", key))
            if val and len(val) <= 30:
                tokens.add(normalize("ATTRKV_", key + "_" + val))
    if re.search(r"^\s*unreachable\s*(?:;.*)?$", text, re.M):
        tokens.add("OP_unreachable")
    # Label-derived subsystem hints (e.g., "clang:frontend", "backend:X86",
    # "flang:codegen"). These are directly on the bug report.
    for lbl in labels:
        if ":" in lbl:
            for seg in lbl.split(":"):
                seg = seg.strip().lower()
                if seg and 2 <= len(seg) <= 30:
                    tokens.add(_normalize_token("LANG_label_", seg))
    return sorted(tokens)


# ---------------------------------------------------------------------------
# 3. Directives / symptom / trace tokens
# ---------------------------------------------------------------------------

_ICE_PASS_RE = re.compile(
    r"(?:during|in)\s+(?:LLVM|IR|codegen|SelectionDAG)?\s*pass:?\s*"
    r'[\'"]?([\w\- ]+?)[\'"]?(?:\son\s|\)|$)',
    re.IGNORECASE,
)

# stack-trace pattern common in LLVM ICEs: 'llvm::SomePass::runOnFunction'
_TRACE_PASS_RE = re.compile(
    "llvm::([A-Z]\\w{0,60}?(?:Pass|Optimizer|Combiner|Legalizer|Analysis|Vectorizer|Elim|Unroll|Inline|Lowering|Materializer))\\b",
    32,
)

_STACK_FRAME_RE = re.compile(r"#\s*\d+\s+[0-9a-fx]+\s+(?:llvm::)?([\w:<>,~ ]+?)\s+\(")

_TARGET_TRIPLE_RE = re.compile(
    "\\b(x86_64|i[3-7]86|aarch64|arm64|arm(?:v[4-9]\\w*)?|riscv(?:32|64)?|mips(?:32|64)?(?:el)?|powerpc(?:64)?(?:le)?|ppc(?:32|64)?(?:le)?|s390x?|sparc(?:64)?|loongarch(?:32|64)?|avr|bpf|nvptx(?:32|64)?|amdgcn|wasm(?:32|64)?|dxil|hexagon|thumb(?:v[4-9]\\w*)?|spirv?(?:32|64)?)(?:-[\\w]+)*\\b",
    34,
)

_SYMPTOM_PATTERNS = {
    "symptom_ice": re.compile(
        "internal compiler error|clang crash|opt crash|llc crash|\\bICE\\b|assertion failed|assert.*failed|LLVM ERROR|\\bUNREACHABLE\\b|segfault|segmentation fault|stack dump",
        34,
    ),
    "symptom_wrong_code": re.compile(
        "wrong[- ]code|miscompil|incorrect.{0,20}(?:code|result|output|optimiz)|produces? wrong|invalid code generation",
        34,
    ),
    "symptom_rejects_valid": re.compile(
        "rejects[- ]valid|fails to compile|should compile|bogus error|incorrectly reject",
        34,
    ),
    "symptom_accepts_invalid": re.compile(
        "accepts[- ]invalid|should.{0,10}reject|missing.{0,10}error|no diagnostic", 34
    ),
    "symptom_infinite_loop": re.compile(
        "infinite loop|\\bhang(?:s|ing)?\\b|\\btimeout\\b|does not terminate|non-terminat",
        34,
    ),
    "symptom_memory": re.compile(
        "excessive memory|memory.{0,10}usage|\\bOOM\\b|out of memory|memory leak|use-after-free|heap-buffer-overflow",
        34,
    ),
    "symptom_verifier": re.compile(
        "verifier failed|Broken (?:function|module)|Instruction does not dominate", 34
    ),
    "symptom_backend_error": re.compile(
        "cannot select|LLVM ERROR:|Cannot lower|unsupported instruction", 34
    ),
}

_DIAG_CATEGORIES = {
    "diag_overflow": re.compile("\\boverflows?\\b", 34),
    "diag_invalid": re.compile("\\binvalid\\b", 34),
    "diag_uninitialized": re.compile("\\buninitiali[zs]ed\\b", 34),
    "diag_template": re.compile(
        "\\btemplate\\b.{0,30}\\b(?:arguments?|parameters?|deduction|substitution)\\b",
        34,
    ),
    "diag_conversion": re.compile("\\bconversions?\\b", 34),
    "diag_deprecated": re.compile("\\bdeprecat(?:ed|ion|ing|e)\\b", 34),
    "diag_ambiguous": re.compile("\\bambiguous\\b", 34),
    "diag_constexpr": re.compile("\\bconstexpr\\b|\\bconstant expressions?\\b", 34),
    "diag_not_declared": re.compile("\\bnot declared\\b|\\bundeclared\\b", 34),
    "diag_incompatible": re.compile("\\bincompatible\\b", 34),
    "diag_shadow": re.compile("\\bshadow(?:s|ed|ing)?\\b", 34),
    "diag_redeclare": re.compile(
        "\\b(?:redeclar(?:ation|ations|e|ed|ing)|redefin(?:ition|itions|e|ed|ing))\\b",
        34,
    ),
}

_TOOL_MENTION_RE = re.compile(
    "((?<![\\w.-])(?:clang-format|clang-tidy|clang-cl|clang\\+\\+|llvm-dwarfdump|llvm-symbolizer|llvm-objdump|llvm-readobj|llvm-mc|mlir-translate|mlir-opt|flang-new|ld\\.lld|clang|flang|llc|lld|opt)(?![\\w+.-]))",
    32,
)

_LIT_DIRECTIVE_PATTERNS = {
    "DIR_run": re.compile(r";\s*RUN:|//\s*RUN:|#\s*RUN:"),
    "DIR_check": re.compile(r";\s*CHECK:|//\s*CHECK:|#\s*CHECK:"),
    "DIR_check_not": re.compile(r"CHECK-NOT:"),
    "DIR_check_dag": re.compile(r"CHECK-DAG:"),
    "DIR_check_label": re.compile(r"CHECK-LABEL:"),
    "DIR_check_next": re.compile(r"CHECK-NEXT:"),
    "DIR_check_same": re.compile(r"CHECK-SAME:"),
    "DIR_check_count": re.compile(r"CHECK-COUNT:"),
    "DIR_check_empty": re.compile(r"CHECK-EMPTY:"),
    "DIR_expect_error": re.compile(r"expected-error"),
    "DIR_expect_warning": re.compile(r"expected-warning"),
    "DIR_expect_note": re.compile(r"expected-note"),
    "DIR_expect_no_diagnostics": re.compile(r"expected-no-diagnostics"),
    "DIR_xfail": re.compile(r";\s*XFAIL:|//\s*XFAIL:"),
    "DIR_requires": re.compile(r";\s*REQUIRES:|//\s*REQUIRES:"),
    "DIR_unsupported": re.compile(r";\s*UNSUPPORTED:|//\s*UNSUPPORTED:"),
    "DIR_verify": re.compile(r"-verify\b"),
    "DIR_emit_llvm": re.compile(r"-emit-llvm\b"),
    "DIR_emit_obj": re.compile(r"-emit-obj\b"),
    "DIR_emit_asm": re.compile(r"\s-S\b"),
    "DIR_debug_only": re.compile(r"-debug-only="),
    "DIR_analyze": re.compile(r"-analyze\b"),
    "DIR_disable_output": re.compile(r"-disable-output\b"),
    "DIR_split_file": re.compile(r"\bsplit-file\b"),
    "DIR_not_expect_fail": re.compile(r";\s*RUN:\s*not\s"),
}


def extract_directives_from_report(text: str, labels: list[str]) -> list[str]:
    tokens = set()

    for name, pat in _LIT_DIRECTIVE_PATTERNS.items():
        if pat.search(text):
            tokens.add(name)

    # ICE pass mentions
    for m in _ICE_PASS_RE.finditer(text):
        name = m.group(1).strip().lower().replace(" ", "_")
        if 2 <= len(name) <= 40:
            tokens.add(_normalize_token("PASS_report_", name))

    # Stack-trace-derived pass names
    for m in _TRACE_PASS_RE.finditer(text):
        tokens.add(_normalize_token("PASS_report_", m.group(1)))

    # Target triple / arch mentions
    for m in _TARGET_TRIPLE_RE.finditer(text):
        tokens.add(_normalize_token("TARGET_", m.group(1).lower()))

    # Symptom patterns
    for name, pat in _SYMPTOM_PATTERNS.items():
        if pat.search(text):
            tokens.add(f"DIR_{name}")

    # Diagnostic keywords
    label_str = " ".join(labels)
    full = text + " " + label_str
    for name, pat in _DIAG_CATEGORIES.items():
        if pat.search(full):
            tokens.add(f"DIR_{name}")

    # Label-derived symptom
    for lbl in labels:
        low = lbl.lower()
        for kw, tok in {
            "crash": "DIR_symptom_ice",
            "miscompilation": "DIR_symptom_wrong_code",
            "wrong-code": "DIR_symptom_wrong_code",
            "rejects-valid": "DIR_symptom_rejects_valid",
            "reject-valid": "DIR_symptom_rejects_valid",
            "accepts-invalid": "DIR_symptom_accepts_invalid",
            "missed-optimization": "DIR_missed_optimization",
            "compile-fail": "DIR_symptom_rejects_valid",
            "hang": "DIR_symptom_infinite_loop",
            "compile-time": "DIR_missed_optimization",
        }.items():
            if kw in low:
                tokens.add(tok)

    # Tools appearing in traceback / description
    for m in _TOOL_MENTION_RE.finditer(text):
        canon = m.group(1).replace("-", "_").replace("+", "p").replace(".", "_")
        tokens.add(_normalize_token("TOOL_", canon))

    return sorted(tokens)


# ---------------------------------------------------------------------------
# Unified interface
# ---------------------------------------------------------------------------


def extract_llvm_report_features(bug: dict) -> LlvmReportFeatures:
    ps = bug.get("problem_statement", "") or ""
    body = bug.get("body", "") or ""
    labels = bug.get("labels") or []
    if isinstance(labels, str):
        labels = [labels]
    text = clean(ps + ("\n" + body if body else ""))
    source = FLAG_FOR_LANGUAGE.sub(" ", text)
    if not text.strip():
        return LlvmReportFeatures([], [], [])
    return LlvmReportFeatures(
        option_tokens=extract_options_from_report(text),
        lang_tokens=extract_lang_from_report(source, labels),
        directive_tokens=sorted(
            set(extract_directives_from_report(source, labels))
            | {
                name
                for name, regex in _LIT_DIRECTIVE_PATTERNS.items()
                if regex.search(text)
            }
        ),
    )


def llvm_report_features_to_text(feat: LlvmReportFeatures) -> str:
    return " ".join(feat.option_tokens + feat.lang_tokens + feat.directive_tokens)
