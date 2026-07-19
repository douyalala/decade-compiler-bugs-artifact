"""
LLVM-side structured test features (analogous to GCC's structured_features.py).

Extracts three-dimensional tokens from LLVM lit-based test patches:

1. Compiler options (OPT_*): flags in ``RUN:`` lines
   - ``-passes=<name>`` (opt pass pipeline)
   - ``-mtriple=/-march=/-mattr=`` (target)
   - ``-O0/1/2/3/z/s``
   - ``-fXXX`` / ``-mXXX`` / ``-WXXX`` / ``-std=XXX`` for clang RUN lines
   - Emitted-formatted tools that reveal subsystem: ``opt``, ``llc``, ``clang``,
     ``clang_cc1``, ``mlir-opt``, ``llvm-mc``, ``lld``, ``clang-tidy``, etc.

2. Language features (LANG_*):
   - Reuse GCC's word-level dictionary for C/C++/Fortran keywords appearing in
     .c/.cpp/.hpp/.f/... test files
   - Plus LLVM-specific dialect tags:
     * ``LANG_llvm_ir``  (any .ll file in the test patch)
     * ``LANG_mlir``     (any .mlir file)
     * ``LANG_llvm_intr_<name>`` for common intrinsics ``@llvm.<name>`` (top-K by frequency)
     * ``LANG_cuda`` / ``LANG_opencl`` / ``LANG_hlsl`` / ``LANG_openmp`` / ``LANG_openacc``
     * ``LANG_polly``  (polly-related tests)

3. Test oracles / directives (DIR_*):
   - ``DIR_run``                          (has RUN line)
   - ``DIR_check`` / ``DIR_check_not`` / ``DIR_check_dag`` / ``DIR_check_label`` /
     ``DIR_check_next`` / ``DIR_check_same``
   - ``DIR_expect_error`` / ``DIR_expect_warning`` / ``DIR_expect_note``
   - ``DIR_xfail`` / ``DIR_requires`` / ``DIR_unsupported``
   - ``DIR_emit_llvm`` / ``DIR_emit_obj`` / ``DIR_S`` (emit assembly)
   - ``DIR_verify``  (clang ``-verify``)
   - ``PASS_<name>`` for -passes= entries (e.g. ``PASS_instcombine``,
     ``PASS_slp_vectorizer``)
   - ``TOOL_<name>`` for the top-level lit driver (opt / llc / clang_cc1 /
     mlir_opt / llvm_mc / clang_tidy / ...)
"""

from __future__ import annotations
import re
from typing import NamedTuple

# Reuse GCC's LANG_KEYWORDS dictionary for word-level LANG_* features so that
# C/C++/Fortran features stay comparable across compilers.
from .gcc_structured_features import (  # noqa: E402
    _LANG_PATTERNS,
    _DIFF_META_PREFIXES,
    _normalize_token,
)

# Multiline-aware diff header expressions.
_DIFF_HEADER_RE = re.compile(r'^diff --git a/(.+?) b/(.+?)$', re.MULTILINE)
_DIFF_HEADER_LINE_RE = re.compile(r'^diff --git a/(.+?) b/(.+?)$')


class LlvmStructuredFeatures(NamedTuple):
    option_tokens: list[str]
    lang_tokens: list[str]
    directive_tokens: list[str]


# -----------------------------------------------------------------------------
# Helpers over the diff
# -----------------------------------------------------------------------------

def _extract_added_test_lines(patch: str) -> list[str]:
    """Return the ``+`` lines that belong to files under a test-suite directory."""
    lines = []
    in_test = False
    for line in patch.split('\n'):
        m = _DIFF_HEADER_LINE_RE.match(line)
        if m:
            fpath = m.group(2)
            in_test = ('test' in fpath.lower())
            continue
        if not in_test:
            continue
        if line.startswith(_DIFF_META_PREFIXES):
            continue
        if not line.startswith('+'):
            continue
        c = line[1:]
        if not c.strip():
            continue
        lines.append(c)
    return lines


def _extract_test_paths(patch: str) -> list[str]:
    paths = []
    for m in _DIFF_HEADER_RE.finditer(patch):
        p = m.group(2)
        if 'test' in p.lower():
            paths.append(p)
    return paths


# -----------------------------------------------------------------------------
# 1. Compiler options
# -----------------------------------------------------------------------------

_RUN_LINE_RE = re.compile(r'(?:^|\s);\s*RUN:|(?:^|\s)//\s*RUN:|(?:^|\s)#\s*RUN:')
_PASSES_RE = re.compile(r"-passes=['\"]?([\w,\-\.<>{}=+()\s|]+?)['\"]?(?=\s|$)")
_MTRIPLE_RE = re.compile(r'-mtriple=([\w\-\.]+)')
_MARCH_RE = re.compile(r'-march=([\w\-\.]+)')
_MATTR_RE = re.compile(r'-mattr=([+\-\w,]+)')
_MCPU_RE = re.compile(r'-mcpu=([\w\-\.]+)')
_OPT_LEVEL_RE = re.compile(r'\s-(O[0-3zs])\b')
_FLAG_RE = re.compile(r'-(?:f[\w\-]+|W[\w\-]+|g[\w\-]*|std=[\w+]+)')
_XCLANG_FLAG_RE = re.compile(r'-cl-[\w\-]+|-fno?-[\w\-]+')
_IR_TARGET_TRIPLE_RE = re.compile(r'target\s+triple\s*=\s*"([^"]+)"')
_IR_TARGET_DATALAYOUT_RE = re.compile(r'target\s+datalayout\s*=\s*"([^"]+)"')


def extract_llvm_compiler_options(added_lines: list[str]) -> list[str]:
    tokens = set()
    text = '\n'.join(added_lines)
    # Target triple / datalayout inside LLVM IR file body (independent of RUN)
    for m in _IR_TARGET_TRIPLE_RE.finditer(text):
        arch = m.group(1).split('-')[0]
        tokens.add(_normalize_token('OPT_ir_triple_', arch))
    if _IR_TARGET_DATALAYOUT_RE.search(text):
        tokens.add('OPT_ir_has_datalayout')
    for line in added_lines:
        if not _RUN_LINE_RE.search(line):
            continue
        for m in _OPT_LEVEL_RE.finditer(line):
            tokens.add(_normalize_token('OPT_', m.group(1)))
        for m in _FLAG_RE.finditer(line):
            tokens.add(_normalize_token('OPT_', m.group(0).lstrip('-')))
        for m in _MTRIPLE_RE.finditer(line):
            triple = m.group(1)
            arch = triple.split('-')[0]
            tokens.add(_normalize_token('OPT_mtriple_', arch))
        for m in _MARCH_RE.finditer(line):
            tokens.add(_normalize_token('OPT_march_', m.group(1)))
        for m in _MATTR_RE.finditer(line):
            for feat in m.group(1).split(','):
                feat = feat.strip('+-').strip()
                if feat and len(feat) <= 30:
                    tokens.add(_normalize_token('OPT_mattr_', feat))
        for m in _MCPU_RE.finditer(line):
            tokens.add(_normalize_token('OPT_mcpu_', m.group(1)))
    return sorted(tokens)


# -----------------------------------------------------------------------------
# 2. Language features
# -----------------------------------------------------------------------------

_INTRINSIC_RE = re.compile(r'@llvm\.([\w]+(?:\.[\w]+){0,2})')
_INTRINSIC_STRIP_SUFFIX_RE = re.compile(
    r'\.(?:p\d+i?\w*|v\d+\w+|nxv\d+\w+|i\d+|f\d+|v\d+f\d+).*$'
)


def _canonical_intrinsic(name: str) -> str:
    # trim numeric/type suffixes but keep the semantic prefix (aarch64.sve.xxx)
    name = _INTRINSIC_STRIP_SUFFIX_RE.sub('', name)
    return name


_DIALECT_MARKERS = {
    'LANG_llvm_ir': re.compile(r'\.ll$'),
    'LANG_mlir': re.compile(r'\.mlir$'),
    'LANG_tblgen': re.compile(r'\.td$'),
    'LANG_asm_test': re.compile(r'\.s$|\.asm$'),
    'LANG_llvm_bc': re.compile(r'\.bc$'),
}

_CODE_LANG_MARKERS = {
    'LANG_cuda': re.compile(r'__device__|__global__|\bcuda\b|\.cu\b', re.I),
    'LANG_opencl': re.compile(r'\bkernel\s+void\b|__kernel|SPIR-V|opencl', re.I),
    'LANG_hlsl': re.compile(r'\bhlsl\b|\.hlsl\b|dxil|SV_Target|register\s*\(', re.I),
    'LANG_openmp': re.compile(r'#\s*pragma\s+omp\b|\bomp\.\w+\b'),
    'LANG_openacc': re.compile(r'#\s*pragma\s+acc\b'),
    'LANG_polly': re.compile(r'-polly-|polly:'),
    'LANG_flang': re.compile(r'\bfir\.\w+|\bhlfir\.\w+'),
}

# LLVM IR / MLIR body signals: opcodes, attribute set, type surface, metadata,
# target features. These carry root-cause information that RUN-line options alone
# do not (e.g. presence of atomicrmw or vector types binds a fix into
# codegen/target subsystems).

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

_METADATA_RE = re.compile(r'![\w.]+')
_METADATA_NAMED = re.compile(
    r'!(dbg|tbaa|loop|prof|range|alias\.scope|noalias|nosanitize|'
    r'callees|kcfi_type|absolute_symbol|associated|section_prefix)\b'
)

_FUNCTION_ATTR_RE = re.compile(r'\battributes\s+#\d+\s*=\s*\{([^}]*)\}')

_MLIR_DIALECT_RE = re.compile(r'\b([a-z_][a-z0-9_]*)\.[a-z_][a-z0-9_.]*\s*(?=[\(\{]|:)')
_MLIR_KNOWN_DIALECTS = {
    'affine', 'arith', 'bufferization', 'cf', 'complex', 'emitc', 'func',
    'gpu', 'index', 'linalg', 'llvm', 'math', 'memref', 'nvgpu', 'nvvm',
    'omp', 'pdl', 'pdl_interp', 'quant', 'rocdl', 'scf', 'shape', 'spirv',
    'tensor', 'tosa', 'transform', 'vector', 'x86vector',
}

# LLVM test-suite path signatures. Each triggering test lives under a directory
# that is itself a strong subsystem indicator (llvm/test/CodeGen/X86 -> X86
# backend, clang/test/OpenMP -> OpenMP frontend, etc.). We emit one SUITE_*
# token per matching prefix, most specific first.
_SUITE_PATH_PREFIXES = [
    ('libcxx/test/std/containers', 'libcxx_containers'),
    ('libcxx/test/std', 'libcxx_std'),
    ('libcxx/test', 'libcxx'),
    ('libcxxabi/test', 'libcxxabi'),
    ('libc/test/src', 'libc_src'),
    ('libc/test', 'libc'),
    ('llvm/test/CodeGen/X86', 'codegen_x86'),
    ('llvm/test/CodeGen/AArch64', 'codegen_aarch64'),
    ('llvm/test/CodeGen/AMDGPU', 'codegen_amdgpu'),
    ('llvm/test/CodeGen/ARM', 'codegen_arm'),
    ('llvm/test/CodeGen/RISCV', 'codegen_riscv'),
    ('llvm/test/CodeGen/PowerPC', 'codegen_ppc'),
    ('llvm/test/CodeGen/NVPTX', 'codegen_nvptx'),
    ('llvm/test/CodeGen/WebAssembly', 'codegen_wasm'),
    ('llvm/test/CodeGen/SystemZ', 'codegen_systemz'),
    ('llvm/test/CodeGen/Hexagon', 'codegen_hexagon'),
    ('llvm/test/CodeGen/Mips', 'codegen_mips'),
    ('llvm/test/CodeGen/SPIRV', 'codegen_spirv'),
    ('llvm/test/CodeGen/DirectX', 'codegen_dxil'),
    ('llvm/test/CodeGen', 'codegen_generic'),
    ('llvm/test/Transforms/SLPVectorizer', 'xf_slp'),
    ('llvm/test/Transforms/LoopVectorize', 'xf_loopvec'),
    ('llvm/test/Transforms/InstCombine', 'xf_instcombine'),
    ('llvm/test/Transforms/SimplifyCFG', 'xf_simplifycfg'),
    ('llvm/test/Transforms/Attributor', 'xf_attributor'),
    ('llvm/test/Transforms/OpenMP', 'xf_openmp'),
    ('llvm/test/Transforms/Coroutines', 'xf_coroutines'),
    ('llvm/test/Transforms/LoopUnroll', 'xf_loop_unroll'),
    ('llvm/test/Transforms/LoopIdiom', 'xf_loop_idiom'),
    ('llvm/test/Transforms/AtomicExpand', 'xf_atomic_expand'),
    ('llvm/test/Transforms/GVN', 'xf_gvn'),
    ('llvm/test/Transforms/SROA', 'xf_sroa'),
    ('llvm/test/Transforms/DeadStoreElimination', 'xf_dse'),
    ('llvm/test/Transforms/LICM', 'xf_licm'),
    ('llvm/test/Transforms', 'xf_generic'),
    ('llvm/test/MC/AArch64', 'mc_aarch64'),
    ('llvm/test/MC/X86', 'mc_x86'),
    ('llvm/test/MC/AMDGPU', 'mc_amdgpu'),
    ('llvm/test/MC', 'mc_generic'),
    ('llvm/test/Analysis', 'analysis'),
    ('llvm/test/DebugInfo', 'debuginfo'),
    ('llvm/test/Instrumentation', 'instrumentation'),
    ('llvm/test/tools/llvm-mca', 'tools_llvm_mca'),
    ('llvm/test/tools/dsymutil', 'tools_dsymutil'),
    ('llvm/test/tools', 'tools_generic'),
    ('llvm/test/Verifier', 'verifier'),
    ('llvm/test/Bitcode', 'bitcode'),
    ('llvm/test/Assembler', 'assembler'),
    ('llvm/test/Linker', 'linker'),
    ('llvm/test/ThinLTO', 'thinlto'),
    ('llvm/test/LTO', 'lto'),
    ('llvm/test', 'llvm_test_other'),
    ('clang/test/CodeGen/aarch64-sve-intrinsics', 'clang_codegen_sve'),
    ('clang/test/CodeGenHLSL', 'clang_codegen_hlsl'),
    ('clang/test/CodeGenCXX', 'clang_codegen_cxx'),
    ('clang/test/CodeGenOpenCL', 'clang_codegen_ocl'),
    ('clang/test/CodeGenCUDA', 'clang_codegen_cuda'),
    ('clang/test/CodeGen', 'clang_codegen'),
    ('clang/test/SemaCXX', 'clang_sema_cxx'),
    ('clang/test/SemaTemplate', 'clang_sema_template'),
    ('clang/test/SemaObjC', 'clang_sema_objc'),
    ('clang/test/SemaOpenCL', 'clang_sema_ocl'),
    ('clang/test/Sema', 'clang_sema'),
    ('clang/test/CXX', 'clang_cxx_conformance'),
    ('clang/test/OpenMP', 'clang_openmp'),
    ('clang/test/Parser', 'clang_parser'),
    ('clang/test/Modules', 'clang_modules'),
    ('clang/test/Analysis', 'clang_analysis'),
    ('clang/test/Driver', 'clang_driver'),
    ('clang/test/Preprocessor', 'clang_preprocessor'),
    ('clang/test/AST', 'clang_ast'),
    ('clang/test/Format', 'clang_format'),
    ('clang/test', 'clang_test_other'),
    ('clang-tools-extra/test/clang-tidy', 'clang_tidy'),
    ('clang-tools-extra/test/clangd', 'clangd'),
    ('clang-tools-extra/test', 'clang_tools_other'),
    ('mlir/test/Dialect', 'mlir_dialect'),
    ('mlir/test/Conversion', 'mlir_conversion'),
    ('mlir/test/Transforms', 'mlir_transforms'),
    ('mlir/test/Target', 'mlir_target'),
    ('mlir/test', 'mlir_test_other'),
    ('flang/test/Semantics', 'flang_semantics'),
    ('flang/test/Lower', 'flang_lower'),
    ('flang/test/HLFIR', 'flang_hlfir'),
    ('flang/test/Fir', 'flang_fir'),
    ('flang/test', 'flang_test_other'),
    ('lld/test/ELF', 'lld_elf'),
    ('lld/test/MachO', 'lld_macho'),
    ('lld/test/COFF', 'lld_coff'),
    ('lld/test/wasm', 'lld_wasm'),
    ('lld/test', 'lld_other'),
    ('lldb/test', 'lldb_test'),
    ('polly/test', 'polly_test'),
    ('bolt/test', 'bolt_test'),
    ('compiler-rt/test', 'compiler_rt_test'),
    ('openmp/', 'openmp_project'),
    ('offload/', 'offload_project'),
]

# LLVM IR calling conventions
_CCONV_RE = re.compile(
    r'\b(?:fastcc|coldcc|x86_intrcc|x86_fastcallcc|x86_stdcallcc|x86_thiscallcc|'
    r'x86_regcallcc|arm_apcscc|arm_aapcscc|arm_aapcs_vfpcc|aarch64_vector_pcs|'
    r'aarch64_sve_vector_pcs|amdgpu_kernel|amdgpu_ps|amdgpu_cs|amdgpu_vs|amdgpu_gs|'
    r'amdgpu_hs|amdgpu_ls|amdgpu_es|spir_kernel|spir_func|swiftcc|swifttailcc|'
    r'tailcc|ghccc|hhvmcc|preserve_mostcc|preserve_allcc|cxx_fast_tlscc|'
    r'cfguard_checkcc|webkit_jscc|anyregcc)\b'
)

# Extended intrinsic canonicalization: keep up to 3 segments before any type
# suffix, so aarch64.sve.convert.from stays intact instead of collapsing to
# aarch64.sve.
_INTRINSIC_STRIP_TYPE_RE = re.compile(
    r'\.(?:p\d+i?\w*|v\d+\w+|nxv\d+\w+|i\d+|f\d+|v\d+f\d+).*$'
)


def _canonical_intrinsic(name: str) -> str:
    name = _INTRINSIC_STRIP_TYPE_RE.sub('', name)
    parts = name.split('.')
    return '.'.join(parts[:3])


_ATTR_GROUP_RE = re.compile(r'attributes\s+#\d+\s*=\s*\{([^}]+)\}')
_ATTR_MEMBER_RE = re.compile(
    r'"([\w-]+)"\s*=\s*"[^"]*"|\b([a-z_][\w]{2,30})\b'
)


def extract_llvm_language_features(added_lines: list[str],
                                   test_paths: list[str]) -> list[str]:
    tokens = set()

    # Reuse GCC keyword dictionary on code lines (skipping RUN/CHECK meta)
    meta_re = re.compile(r'^\s*(?://|;|#)\s*(?:RUN|CHECK|XFAIL|REQUIRES|UNSUPPORTED)')
    code_lines = [l for l in added_lines if not meta_re.match(l)]
    code_text = '\n'.join(code_lines)
    for name, pattern in _LANG_PATTERNS.items():
        if pattern.search(code_text):
            tokens.add(f'LANG_{name}')

    for path in test_paths:
        for tok, pat in _DIALECT_MARKERS.items():
            if pat.search(path):
                tokens.add(tok)

    # SUITE_* tokens from test path (subsystem-level classifier)
    for path in test_paths:
        for prefix, suite in _SUITE_PATH_PREFIXES:
            if path.startswith(prefix):
                tokens.add(f'SUITE_{suite}')
                break

    all_text = '\n'.join(added_lines)
    for tok, pat in _CODE_LANG_MARKERS.items():
        if pat.search(all_text):
            tokens.add(tok)

    # LLVM intrinsics (canonical, up to 3 segments)
    for m in _INTRINSIC_RE.finditer(all_text):
        canon = _canonical_intrinsic(m.group(1))
        tokens.add(_normalize_token('LANG_llvm_intr_', canon))

    # LLVM IR opcodes
    for m in _IR_OPCODE_RE.finditer(all_text):
        tokens.add(_normalize_token('OP_', m.group(0)))

    # Function/parameter attributes
    for m in _IR_ATTR_RE.finditer(all_text):
        tokens.add(_normalize_token('ATTR_', m.group(1)))

    # Attribute-group members (both flag-style and "key"="value")
    for m in _ATTR_GROUP_RE.finditer(all_text):
        body = m.group(1)
        for a in re.split(r'\s+', body):
            if not a:
                continue
            a = a.strip(',')
            if a.startswith('"') and a.endswith('"') and '=' not in a:
                # "hlsl.shader"="compute" split; keep both sides
                continue
            kv = re.match(r'"([\w.-]+)"\s*=\s*"([^"]*)"', a)
            if kv:
                key = kv.group(1)
                val = kv.group(2)
                tokens.add(_normalize_token('ATTRKV_', key))
                if val and len(val) <= 30:
                    tokens.add(_normalize_token('ATTRKV_', f'{key}_{val}'))
            else:
                simple = re.match(r'([a-z_][\w-]*)', a)
                if simple:
                    tokens.add(_normalize_token('ATTR_', simple.group(1)))

    # Calling conventions
    for m in _CCONV_RE.finditer(all_text):
        tokens.add(_normalize_token('CCONV_', m.group(0)))

    # Type-surface hints (vector, addrspace, target-ext types)
    for m in _IR_TYPE_RE.finditer(all_text):
        raw = m.group(1)
        if 'target' in raw and m.group(2):
            tokens.add(_normalize_token('TYPE_target_', m.group(2)))
        elif 'addrspace' in raw:
            tokens.add('TYPE_addrspace')
        elif 'vscale' in raw:
            tokens.add('TYPE_scalable_vec')
        else:
            tokens.add('TYPE_fixed_vec')

    # Named metadata categories
    for m in _METADATA_NAMED.finditer(all_text):
        tokens.add(_normalize_token('MD_', m.group(1)))

    # MLIR dialects (only if this is an MLIR test)
    if any(p.endswith('.mlir') for p in test_paths):
        for m in _MLIR_DIALECT_RE.finditer(all_text):
            d = m.group(1)
            if d in _MLIR_KNOWN_DIALECTS:
                tokens.add(_normalize_token('DIALECT_', d))

    return sorted(tokens)


# -----------------------------------------------------------------------------
# 3. Directives / oracles
# -----------------------------------------------------------------------------

_DIRECTIVE_PATTERNS = {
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

_TOOL_RE = re.compile(r';\s*RUN:\s*(?:.*?\|\s*)?(\S+)|//\s*RUN:\s*(?:.*?\|\s*)?(\S+)')
_KNOWN_TOOLS = {
    'opt', 'llc', 'clang', '%clang_cc1', '%clang', '%clang_pp', 'clang++',
    'mlir-opt', 'mlir-translate', 'llvm-mc', 'llvm-as', 'llvm-dis',
    'llvm-objdump', 'llvm-dwarfdump', 'llvm-symbolizer', 'llvm-link',
    'lld', 'ld.lld', 'lld-link', 'wasm-ld',
    'clang-tidy', '%check_clang_tidy',
    'clang-format', 'clang-scan-deps',
    'llvm-cov', 'llvm-profdata', 'llvm-readobj',
    'flang', 'flang-new', '%flang',
    'FileCheck', 'not', 'split-file',
}

_TOOL_ALIASES = {
    '%clang_cc1': 'clang_cc1', '%clang': 'clang', '%clang_pp': 'clang_pp',
    '%check_clang_tidy': 'clang_tidy', '%flang': 'flang',
}


def extract_llvm_directives(added_lines: list[str]) -> list[str]:
    tokens = set()
    text = '\n'.join(added_lines)
    for name, pattern in _DIRECTIVE_PATTERNS.items():
        if pattern.search(text):
            tokens.add(name)

    # Passes
    for line in added_lines:
        if not _RUN_LINE_RE.search(line):
            continue
        for m in _PASSES_RE.finditer(line):
            passes = m.group(1)
            for p in re.split(r'[,\s]+', passes):
                p = p.strip("'\"")
                if p and 2 <= len(p) <= 40 and re.match(r'[a-zA-Z][\w\-]+', p):
                    tokens.add(_normalize_token('PASS_', p))

    # Tools
    for line in added_lines:
        if not _RUN_LINE_RE.search(line):
            continue
        # split the pipeline
        parts = re.split(r'\|\s*', line)
        for seg in parts:
            m = re.search(r'(?:RUN:)?\s*(\S+)', seg)
            if not m:
                continue
            tool = m.group(1)
            # strip trailing punctuation
            tool = tool.rstrip('();,')
            if tool in _KNOWN_TOOLS:
                canon = _TOOL_ALIASES.get(tool, tool)
                tokens.add(_normalize_token('TOOL_', canon))
    return sorted(tokens)


# -----------------------------------------------------------------------------
# Unified interface
# -----------------------------------------------------------------------------

def extract_llvm_structured_features(test_patch: str) -> LlvmStructuredFeatures:
    if not test_patch:
        return LlvmStructuredFeatures([], [], [])
    lines = _extract_added_test_lines(test_patch)
    paths = _extract_test_paths(test_patch)
    if not lines:
        return LlvmStructuredFeatures([], [], [])
    return LlvmStructuredFeatures(
        option_tokens=extract_llvm_compiler_options(lines),
        lang_tokens=extract_llvm_language_features(lines, paths),
        directive_tokens=extract_llvm_directives(lines),
    )


def llvm_features_to_text(feat: LlvmStructuredFeatures) -> str:
    return ' '.join(feat.option_tokens + feat.lang_tokens + feat.directive_tokens)
