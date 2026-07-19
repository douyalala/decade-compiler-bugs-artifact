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
    return prefix + re.sub(r'[^a-zA-Z0-9]', '_', value)


# ---------------------------------------------------------------------------
# 1. Compiler options
# ---------------------------------------------------------------------------

_LLVM_CMDLINE_RE = re.compile(
    r'(?:^|\s)(?:clang\+\+|clang|llvm-clang|clang-\d+|opt|llc|mlir-opt|'
    r'llvm-mc|clang-cl|clang-tidy|flang-new|flang|lld|ld\.lld|'
    r'aarch64-\S*-clang|x86_64-\S*-clang)\s+([^\n\r]+)',
    re.MULTILINE
)

_OPTION_FLAG_RE = re.compile(
    r'-(?:O[0-3zs]?|f[\w-]+|m[\w-]+|W[\w-]+|g[\w-]*|std=[\w+]+|Xclang)'
)
_PASSES_RE = re.compile(r"-passes=['\"]?([\w,\-\.<>{}=+()\s|]+?)['\"]?(?=\s|$)")
_MTRIPLE_RE = re.compile(r'-mtriple=([\w\-\.]+)')
_MARCH_RE = re.compile(r'-march=([\w\-\.]+)')
_MATTR_RE = re.compile(r'-mattr=([+\-\w,]+)')
_MCPU_RE = re.compile(r'-mcpu=([\w\-\.]+)')
_IR_TARGET_TRIPLE_RE = re.compile(r'target\s+triple\s*=\s*"([^"]+)"')
_IR_TARGET_DATALAYOUT_RE = re.compile(r'target\s+datalayout\s*=\s*"([^"]+)"')

_NOISE_OPT_RE = re.compile(
    r'^(?:MD|MF|MT|MMD|MP|shared|Werror|fPIC|fPIE|fpic|fpie|c|E|S|o|'
    r'fstack_protector|fexceptions|fno_common)$'
)


def extract_options_from_report(text: str) -> list[str]:
    tokens = set()

    def _consume(cmd: str) -> None:
        for flag in _OPTION_FLAG_RE.findall(cmd):
            normalized = flag.lstrip('-')
            tok = _normalize_token('OPT_', normalized)
            if not _NOISE_OPT_RE.match(tok[4:]):
                tokens.add(tok)
        for m in _MTRIPLE_RE.finditer(cmd):
            tokens.add(_normalize_token('OPT_mtriple_', m.group(1).split('-')[0]))
        for m in _MARCH_RE.finditer(cmd):
            tokens.add(_normalize_token('OPT_march_', m.group(1)))
        for m in _MATTR_RE.finditer(cmd):
            for feat in m.group(1).split(','):
                feat = feat.strip('+-').strip()
                if feat and len(feat) <= 30:
                    tokens.add(_normalize_token('OPT_mattr_', feat))
        for m in _MCPU_RE.finditer(cmd):
            tokens.add(_normalize_token('OPT_mcpu_', m.group(1)))
        for m in _PASSES_RE.finditer(cmd):
            for p in re.split(r'[,\s]+', m.group(1)):
                p = p.strip("'\"")
                if p and 2 <= len(p) <= 40 and re.match(r'[a-zA-Z][\w\-]+', p):
                    tokens.add(_normalize_token('PASS_', p))

    for m in _LLVM_CMDLINE_RE.finditer(text):
        _consume(m.group(1))

    # Prose-mentioned flags like "with -O3 -mavx"
    for m in re.finditer(
        r'(?:with|using|flags?|option|when|and)\s+[`\'"]?'
        r'(-(?:O[0-3zs]?|f[\w-]+|m[\w-]+|W[\w-]+|std=[\w+]+))', text, re.I):
        flag = m.group(1)
        normalized = flag.lstrip('-')
        tok = _normalize_token('OPT_', normalized)
        if not _NOISE_OPT_RE.match(tok[4:]):
            tokens.add(tok)

    for m in _IR_TARGET_TRIPLE_RE.finditer(text):
        tokens.add(_normalize_token('OPT_ir_triple_', m.group(1).split('-')[0]))
    if _IR_TARGET_DATALAYOUT_RE.search(text):
        tokens.add('OPT_ir_has_datalayout')

    return sorted(tokens)


# ---------------------------------------------------------------------------
# 2. Language features
# ---------------------------------------------------------------------------

_LANG_KEYWORDS = {
    'template': re.compile(r'\btemplate\s*<'),
    'concept': re.compile(r'\bconcept\b'),
    'requires': re.compile(r'\brequires\b'),
    'coroutine': re.compile(r'\b(?:co_await|co_yield|co_return)\b'),
    'decltype': re.compile(r'\bdecltype\b'),
    'constexpr': re.compile(r'\bconstexpr\b'),
    'consteval': re.compile(r'\bconsteval\b'),
    'constinit': re.compile(r'\bconstinit\b'),
    'namespace': re.compile(r'\bnamespace\b'),
    'virtual': re.compile(r'\bvirtual\b'),
    'override': re.compile(r'\boverride\b'),
    'lambda': re.compile(r'\[\s*[&=]?\s*\]\s*\('),
    'auto': re.compile(r'\bauto\b'),
    'static_assert': re.compile(r'\bstatic_assert\b'),
    'cpp_module': re.compile(r'\b(?:module|import)\b(?!\s*\()'),
    'restrict': re.compile(r'\brestrict\b'),
    'volatile': re.compile(r'\bvolatile\b'),
    'atomic': re.compile(r'\b_Atomic\b|\batomic\b'),
    'generic': re.compile(r'\b_Generic\b'),
    'typedef': re.compile(r'\btypedef\b'),
    'alignas': re.compile(r'\b(?:alignas|_Alignas)\b'),
    'goto': re.compile(r'\bgoto\b'),
    'setjmp': re.compile(r'\b(?:setjmp|longjmp)\b'),
    'openmp': re.compile(r'#\s*pragma\s+omp\b|omp\s+parallel', re.I),
    'openacc': re.compile(r'#\s*pragma\s+acc\b'),
    'inline_asm': re.compile(r'\b(?:__asm__|asm)\s*(?:\bvolatile\b)?\s*\('),
    'builtin': re.compile(r'\b__builtin_\w+'),
    'attribute': re.compile(r'\b__attribute__\s*\(\('),
    'cuda': re.compile(r'__device__|__global__|\bcuda\b', re.I),
    'opencl': re.compile(r'\bkernel\s+void\b|__kernel|SPIR-V|opencl', re.I),
    'hlsl': re.compile(r'\bhlsl\b|\.hlsl\b|dxil|SV_Target', re.I),
    'fortran_use': re.compile(r'(?i)^\s*use\s+\w+', re.MULTILINE),
    'fortran_allocatable': re.compile(r'(?i)\ballocatable\b'),
    'fortran_subroutine': re.compile(r'(?i)\bsubroutine\b'),
    'polly': re.compile(r'-polly-|polly:'),
    'flang_dialect': re.compile(r'\bfir\.\w+|\bhlfir\.\w+'),
}

_INTRINSIC_RE = re.compile(r'@llvm\.([\w]+(?:\.[\w]+){0,3})')
_INTRINSIC_STRIP_TYPE_RE = re.compile(
    r'\.(?:p\d+i?\w*|v\d+\w+|nxv\d+\w+|i\d+|f\d+|v\d+f\d+).*$'
)


def _canonical_intrinsic(name: str) -> str:
    name = _INTRINSIC_STRIP_TYPE_RE.sub('', name)
    return '.'.join(name.split('.')[:3])


_DIALECT_TEXT_PATTERNS = {
    'LANG_llvm_ir': re.compile(r'\bLLVM IR\b|\.ll\b|target\s+triple|target\s+datalayout', re.I),
    'LANG_mlir': re.compile(r'\bMLIR\b|\.mlir\b'),
    'LANG_tblgen': re.compile(r'\bTableGen\b|\.td\b'),
    'LANG_asm_test': re.compile(r'\.(?:s|asm)\b'),
    'LANG_llvm_bc': re.compile(r'\.bc\b'),
}

_IR_OPCODE_RE = re.compile(
    r'(?<![\w.])(?:store|load|call|invoke|getelementptr|bitcast|zext|sext|trunc|'
    r'icmp|fcmp|br|ret|alloca|phi|extractelement|insertelement|shufflevector|'
    r'fneg|fadd|fmul|fdiv|fsub|udiv|sdiv|urem|srem|shl|lshr|ashr|xor|'
    r'fptoui|fptosi|uitofp|sitofp|freeze|atomicrmw|cmpxchg|landingpad|resume|'
    r'unreachable|switch|indirectbr|catchswitch|catchpad|cleanuppad|'
    r'callbr|fence|va_arg|extractvalue|insertvalue|select|addrspacecast)'
    r'(?![\w.])'
)

_IR_ATTR_RE = re.compile(
    r'\b(noundef|nofree|nosync|nounwind|willreturn|readonly|readnone|writeonly|'
    r'argmemonly|inaccessiblememonly|speculatable|convergent|dereferenceable|'
    r'nonnull|noalias|byval|inreg|nest|sret|swiftself|swifterror|'
    r'zeroext|signext|immarg|allocsize|preallocated|elementtype|hot|cold|'
    r'inlinehint|noinline|nomerge|noreturn|norecurse|nobuiltin|optsize|'
    r'optnone|alwaysinline|sanitize_address|sanitize_thread|sanitize_memory|'
    r'sanitize_hwaddress|memtag|allocptr|allockind)\b'
)

_IR_TYPE_RE = re.compile(
    r'(vscale x \d+ x |\<\d+ x |ptr\s+addrspace|target\("([\w.]+)"\))'
)

_METADATA_NAMED = re.compile(
    r'!(dbg|tbaa|loop|prof|range|alias\.scope|noalias|nosanitize|'
    r'callees|kcfi_type|absolute_symbol|associated|section_prefix)\b'
)

_MLIR_DIALECT_RE = re.compile(r'\b([a-z_][a-z0-9_]*)\.[a-z_][a-z0-9_.]*\s*(?=[\(\{]|:)')
_MLIR_KNOWN_DIALECTS = {
    'affine', 'arith', 'bufferization', 'cf', 'complex', 'emitc', 'func',
    'gpu', 'index', 'linalg', 'llvm', 'math', 'memref', 'nvgpu', 'nvvm',
    'omp', 'pdl', 'pdl_interp', 'quant', 'rocdl', 'scf', 'shape', 'spirv',
    'tensor', 'tosa', 'transform', 'vector', 'x86vector',
}

_CCONV_RE = re.compile(
    r'\b(?:fastcc|coldcc|x86_intrcc|x86_fastcallcc|x86_stdcallcc|x86_thiscallcc|'
    r'x86_regcallcc|arm_apcscc|arm_aapcscc|arm_aapcs_vfpcc|aarch64_vector_pcs|'
    r'aarch64_sve_vector_pcs|amdgpu_kernel|amdgpu_ps|amdgpu_cs|amdgpu_vs|amdgpu_gs|'
    r'amdgpu_hs|amdgpu_ls|amdgpu_es|spir_kernel|spir_func|swiftcc|swifttailcc|'
    r'tailcc|ghccc|hhvmcc|preserve_mostcc|preserve_allcc|cxx_fast_tlscc|'
    r'cfguard_checkcc|webkit_jscc|anyregcc)\b'
)

_ATTR_GROUP_RE = re.compile(r'attributes\s+#\d+\s*=\s*\{([^}]+)\}')


def extract_lang_from_report(text: str, labels: list[str]) -> list[str]:
    tokens = set()
    for name, pat in _LANG_KEYWORDS.items():
        if pat.search(text):
            tokens.add(f'LANG_{name}')
    for name, pat in _DIALECT_TEXT_PATTERNS.items():
        if pat.search(text):
            tokens.add(name)
    # LLVM intrinsics mentioned in report
    for m in _INTRINSIC_RE.finditer(text):
        tokens.add(_normalize_token('LANG_llvm_intr_', _canonical_intrinsic(m.group(1))))
    for m in _IR_OPCODE_RE.finditer(text):
        tokens.add(_normalize_token('OP_', m.group(0)))
    for m in _IR_ATTR_RE.finditer(text):
        tokens.add(_normalize_token('ATTR_', m.group(1)))
    for m in _ATTR_GROUP_RE.finditer(text):
        for attr in re.split(r'\s+', m.group(1)):
            attr = attr.strip(',')
            if not attr:
                continue
            kv = re.match(r'"([\w.-]+)"\s*=\s*"([^"]*)"', attr)
            if kv:
                key = kv.group(1)
                val = kv.group(2)
                tokens.add(_normalize_token('ATTRKV_', key))
                if val and len(val) <= 30:
                    tokens.add(_normalize_token('ATTRKV_', f'{key}_{val}'))
                continue
            simple = re.match(r'([a-z_][\w-]*)', attr)
            if simple:
                tokens.add(_normalize_token('ATTR_', simple.group(1)))
    for m in _CCONV_RE.finditer(text):
        tokens.add(_normalize_token('CCONV_', m.group(0)))
    for m in _IR_TYPE_RE.finditer(text):
        raw = m.group(1)
        if 'target' in raw and m.group(2):
            tokens.add(_normalize_token('TYPE_target_', m.group(2)))
        elif 'addrspace' in raw:
            tokens.add('TYPE_addrspace')
        elif 'vscale' in raw:
            tokens.add('TYPE_scalable_vec')
        else:
            tokens.add('TYPE_fixed_vec')
    for m in _METADATA_NAMED.finditer(text):
        tokens.add(_normalize_token('MD_', m.group(1)))
    for m in _MLIR_DIALECT_RE.finditer(text):
        dialect = m.group(1)
        if dialect in _MLIR_KNOWN_DIALECTS:
            tokens.add(_normalize_token('DIALECT_', dialect))
    # Label-derived subsystem hints (e.g., "clang:frontend", "backend:X86",
    # "flang:codegen"). These are directly on the bug report.
    for lbl in labels:
        if ':' in lbl:
            for seg in lbl.split(':'):
                seg = seg.strip().lower()
                if seg and 2 <= len(seg) <= 30:
                    tokens.add(_normalize_token('LANG_label_', seg))
    return sorted(tokens)


# ---------------------------------------------------------------------------
# 3. Directives / symptom / trace tokens
# ---------------------------------------------------------------------------

_ICE_PASS_RE = re.compile(
    r'(?:during|in)\s+(?:LLVM|IR|codegen|SelectionDAG)?\s*pass:?\s*'
    r'[\'"]?([\w\- ]+?)[\'"]?(?:\son\s|\)|$)',
    re.IGNORECASE,
)

# stack-trace pattern common in LLVM ICEs: 'llvm::SomePass::runOnFunction'
_TRACE_PASS_RE = re.compile(
    r'llvm::([A-Z]\w{3,40}(?:Pass|Optimizer|Combiner|Legalizer|Analysis|'
    r'Vectorizer|Elim|Unroll|Inline|Lowering|Materializer))\b'
)

_STACK_FRAME_RE = re.compile(
    r'#\s*\d+\s+[0-9a-fx]+\s+(?:llvm::)?([\w:<>,~ ]+?)\s+\('
)

_TARGET_TRIPLE_RE = re.compile(
    r'\b(x86_64|i[3-7]86|aarch64|arm64|arm|riscv\d*|mips\d*|powerpc|ppc\d*|'
    r's390x?|sparc|loongarch|avr|bpf|nvptx\d*|amdgcn|wasm\d*|dxil|hexagon|'
    r'thumbv?[57]|spirv?\d*)(?:-\w+)*\b',
    re.I,
)

_SYMPTOM_PATTERNS = {
    'symptom_ice': re.compile(
        r'internal compiler error|clang crash|opt crash|llc crash|ICE\b|'
        r'assertion failed|assert.*failed|LLVM ERROR|UNREACHABLE|segfault|'
        r'segmentation fault|stack dump', re.I),
    'symptom_wrong_code': re.compile(
        r'wrong[- ]code|miscompil|incorrect.{0,20}(?:code|result|output|optimiz)|'
        r'produces? wrong|invalid code generation', re.I),
    'symptom_rejects_valid': re.compile(
        r'rejects[- ]valid|fails to compile|should compile|bogus error|'
        r'incorrectly reject', re.I),
    'symptom_accepts_invalid': re.compile(
        r'accepts[- ]invalid|should.{0,10}reject|missing.{0,10}error|'
        r'no diagnostic', re.I),
    'symptom_infinite_loop': re.compile(
        r'infinite loop|hang\b|timeout|does not terminate|non-terminat', re.I),
    'symptom_memory': re.compile(
        r'excessive memory|memory.{0,10}usage|OOM\b|out of memory|'
        r'memory leak|use-after-free|heap-buffer-overflow', re.I),
    'symptom_verifier': re.compile(
        r'verifier failed|Broken (?:function|module)|Instruction does not dominate',
        re.I),
    'symptom_backend_error': re.compile(
        r'cannot select|LLVM ERROR:|Cannot lower|unsupported instruction',
        re.I),
}

_DIAG_CATEGORIES = {
    'diag_overflow': re.compile(r'overflow', re.I),
    'diag_invalid': re.compile(r'invalid', re.I),
    'diag_uninitialized': re.compile(r'uninitiali[zs]ed', re.I),
    'diag_template': re.compile(
        r'template.{0,30}(?:argument|parameter|deduction|substitution)', re.I),
    'diag_conversion': re.compile(r'conversion', re.I),
    'diag_deprecated': re.compile(r'deprecat', re.I),
    'diag_ambiguous': re.compile(r'ambiguous', re.I),
    'diag_constexpr': re.compile(r'constexpr|constant expression', re.I),
    'diag_not_declared': re.compile(r'not declared|undeclared', re.I),
    'diag_incompatible': re.compile(r'incompatible', re.I),
    'diag_shadow': re.compile(r'shadows?\b', re.I),
    'diag_redeclare': re.compile(r'redeclar|redefin', re.I),
}

_TOOL_MENTION_RE = re.compile(
    r'\b(opt|llc|clang|clang\+\+|clang-cl|clang-tidy|clang-format|'
    r'llvm-mc|llvm-dwarfdump|llvm-objdump|llvm-readobj|llvm-symbolizer|'
    r'mlir-opt|mlir-translate|lld|ld\.lld|flang|flang-new)\b'
)

_LIT_DIRECTIVE_PATTERNS = {
    'DIR_run': re.compile(r';\s*RUN:|//\s*RUN:|#\s*RUN:'),
    'DIR_check': re.compile(r';\s*CHECK:|//\s*CHECK:|#\s*CHECK:'),
    'DIR_check_not': re.compile(r'CHECK-NOT:'),
    'DIR_check_dag': re.compile(r'CHECK-DAG:'),
    'DIR_check_label': re.compile(r'CHECK-LABEL:'),
    'DIR_check_next': re.compile(r'CHECK-NEXT:'),
    'DIR_check_same': re.compile(r'CHECK-SAME:'),
    'DIR_check_count': re.compile(r'CHECK-COUNT:'),
    'DIR_check_empty': re.compile(r'CHECK-EMPTY:'),
    'DIR_expect_error': re.compile(r'expected-error'),
    'DIR_expect_warning': re.compile(r'expected-warning'),
    'DIR_expect_note': re.compile(r'expected-note'),
    'DIR_expect_no_diagnostics': re.compile(r'expected-no-diagnostics'),
    'DIR_xfail': re.compile(r';\s*XFAIL:|//\s*XFAIL:'),
    'DIR_requires': re.compile(r';\s*REQUIRES:|//\s*REQUIRES:'),
    'DIR_unsupported': re.compile(r';\s*UNSUPPORTED:|//\s*UNSUPPORTED:'),
    'DIR_verify': re.compile(r'-verify\b'),
    'DIR_emit_llvm': re.compile(r'-emit-llvm\b'),
    'DIR_emit_obj': re.compile(r'-emit-obj\b'),
    'DIR_emit_asm': re.compile(r'\s-S\b'),
    'DIR_debug_only': re.compile(r'-debug-only='),
    'DIR_analyze': re.compile(r'-analyze\b'),
    'DIR_disable_output': re.compile(r'-disable-output\b'),
    'DIR_split_file': re.compile(r'\bsplit-file\b'),
    'DIR_not_expect_fail': re.compile(r';\s*RUN:\s*not\s'),
}


def extract_directives_from_report(text: str, labels: list[str]) -> list[str]:
    tokens = set()

    for name, pat in _LIT_DIRECTIVE_PATTERNS.items():
        if pat.search(text):
            tokens.add(name)

    # ICE pass mentions
    for m in _ICE_PASS_RE.finditer(text):
        name = m.group(1).strip().lower().replace(' ', '_')
        if 2 <= len(name) <= 40:
            tokens.add(_normalize_token('PASS_report_', name))

    # Stack-trace-derived pass names
    for m in _TRACE_PASS_RE.finditer(text):
        tokens.add(_normalize_token('PASS_report_', m.group(1)))

    # Target triple / arch mentions
    for m in _TARGET_TRIPLE_RE.finditer(text):
        tokens.add(_normalize_token('TARGET_', m.group(1).lower()))

    # Symptom patterns
    for name, pat in _SYMPTOM_PATTERNS.items():
        if pat.search(text):
            tokens.add(f'DIR_{name}')

    # Diagnostic keywords
    label_str = ' '.join(labels)
    full = text + ' ' + label_str
    for name, pat in _DIAG_CATEGORIES.items():
        if pat.search(full):
            tokens.add(f'DIR_{name}')

    # Label-derived symptom
    for lbl in labels:
        low = lbl.lower()
        for kw, tok in {
            'crash': 'DIR_symptom_ice',
            'miscompilation': 'DIR_symptom_wrong_code',
            'wrong-code': 'DIR_symptom_wrong_code',
            'rejects-valid': 'DIR_symptom_rejects_valid',
            'reject-valid': 'DIR_symptom_rejects_valid',
            'accepts-invalid': 'DIR_symptom_accepts_invalid',
            'missed-optimization': 'DIR_missed_optimization',
            'compile-fail': 'DIR_symptom_rejects_valid',
            'hang': 'DIR_symptom_infinite_loop',
            'compile-time': 'DIR_missed_optimization',
        }.items():
            if kw in low:
                tokens.add(tok)

    # Tools appearing in traceback / description
    for m in _TOOL_MENTION_RE.finditer(text):
        canon = m.group(1).replace('-', '_').replace('+', 'p').replace('.', '_')
        tokens.add(_normalize_token('TOOL_', canon))

    return sorted(tokens)


# ---------------------------------------------------------------------------
# Unified interface
# ---------------------------------------------------------------------------

def extract_llvm_report_features(bug: dict) -> LlvmReportFeatures:
    ps = bug.get('problem_statement', '') or ''
    body = bug.get('body', '') or ''
    labels = bug.get('labels') or []
    if isinstance(labels, str):
        labels = [labels]
    text = ps + '\n' + body
    if not text.strip():
        return LlvmReportFeatures([], [], [])
    return LlvmReportFeatures(
        option_tokens=extract_options_from_report(text),
        lang_tokens=extract_lang_from_report(text, labels),
        directive_tokens=extract_directives_from_report(text, labels),
    )


def llvm_report_features_to_text(feat: LlvmReportFeatures) -> str:
    return ' '.join(feat.option_tokens + feat.lang_tokens + feat.directive_tokens)
