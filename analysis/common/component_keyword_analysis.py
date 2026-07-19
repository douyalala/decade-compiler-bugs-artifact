"""Symptom and tracker-component classification helpers."""

import re
from typing import Dict, List, Any


# =====================================================================
# Symptom text fallback
# =====================================================================
#
# When a bug carries no symptom keyword/label in its structured metadata,
# we optionally scan the bug title (`summary`) for a small set of
# well-known symptom phrases. Only the title is scanned — bug bodies
# frequently reference unrelated bugs, quote stack traces, or discuss
# alternative fixes, which introduces noise.
#
# Patterns are case-insensitive whole-word regexes. They must indicate a
# symptom, not a component, tool, test suite, or build issue. Categories
# are tried in the same order used for metadata classification, so
# Crash > Correctness > Miscompilation > Diagnostic > Misoptimization
# (first-match single-category).
#
# The fallback is controlled by the `use_text_fallback` argument on the
# classifier functions.

SYMPTOM_TEXT_PATTERNS: Dict[str, List[str]] = {
    'Crash': [
        r'\bICE\b',
        r'internal compiler error',
        r'\bUNREACHABLE executed\b',
        r'\bsegfault(?:s|ing|ed)?\b',
        r'\bsegmentation fault',
        r'\bassertion (?:fail(?:ure|ed|s)?|`)',
        r'\bstack overflow\b',
        # Any of the known LLVM/GCC compiler-family tool names "crashes/hangs/panics"
        # (opt, clang, llc, lld, ld, gcc, g++, gfortran, flang, lldb, gdb, ...).
        r'\b(?:opt|clang(?:\+\+|-tidy|-format|-cl|d)?|llc|lld|ld|llvm|gcc|g\+\+|gfortran|flang|lldb|gdb|as|assembler|linker|compiler)\s+(?:crash(?:es|ed|ing)?|hang(?:s|ing|ed)?|panic(?:s|ked|king)?|abort(?:s|ed|ing)?|freeze(?:s|d)?)\b',
        r'\b(?:crash|crashes|crashed|crashing)\b (?:at|when|on|in|during|with|while)',
        r'\b(?:hang|hangs|hanging)\b (?:at|during|on|when|in|while|with)',
        r'infinite loop',
        r'\bpanic(?:s|ked)? (?:at|when|on|in)',
        r'\bproduces broken (?:executable|binary|object)\b',
    ],
    'Correctness': [
        r'\brejects?[- ]valid\b',
        r'\baccepts?[- ]invalid\b',
        r'incorrectly (?:rejects|accepts)',
        r'\bfails to compile (?:valid|a valid)\b',
        r'\bcompiles invalid\b',
        r'should (?:not )?(?:reject|accept)\b',
    ],
    'Miscompilation': [
        r'\bmiscompil(?:e|es|ed|ing|ation)',
        r'\bwrong[- ]code\b',
        r'\bwrong (?:code|result|output|answer|value)\b',
        r'\bwrongly (?:compil|calcul|comput|emit)',
        r'\bincorrect (?:code|result|output|codegen|code generation|value)\b',
        r'produces? (?:wrong|incorrect) (?:code|result|output|value)',
        r'\bbad (?:code(?:gen)?|codegen)\b',
        r'\bundefined behavior\b (?:introduced|generated)',
    ],
    'Diagnostic': [
        r'\b(?:false|spurious|bogus) (?:positive|negative|warning|error)\b',
        r'\b(?:missing|misleading|incorrect|wrong) (?:warning|diagnostic|error message)\b',
        r'\bwrong debug\b',
        r'debug (?:info|information) (?:is |)(?:wrong|incorrect|missing)',
    ],
    'Misoptimization': [
        r'\bmissed optimization\b',
        r'\bmissing optimization\b',
        r'\bsuboptimal (?:code|codegen|output)\b',
        r'\bpoor(?:er)? code(?:gen)?\b',
        r'\bshould (?:be )?optimize',
        r'\bfails? to (?:vectorize|inline|optimize)\b',
        r'not (?:being )?vectorized',
    ],
}

_COMPILED_SYMPTOM_TEXT_PATTERNS = {
    cat: [re.compile(p, re.IGNORECASE) for p in pats]
    for cat, pats in SYMPTOM_TEXT_PATTERNS.items()
}


def _classify_by_summary_text(instance: Dict[str, Any]) -> str:
    """First-match category over the bug title.

    Returns the category name (one of the five), or empty string if no
    pattern fires.
    """
    text = instance.get('summary') or ''
    if not text:
        return ''
    for cat, patterns in _COMPILED_SYMPTOM_TEXT_PATTERNS.items():
        for p in patterns:
            if p.search(text):
                return cat
    return ''



def classify_instances_by_keywords(instances: List[Dict[str, Any]],
                                    use_text_fallback: bool = True) -> Dict[str, Any]:
    """
    Classify instances into 5 categories based on keywords (first-match,
    single-category assignment: Crash > Correctness > Miscompilation > Diagnostic > Misoptimization).

    If ``use_text_fallback`` is True (default), bugs whose keywords do not
    match any category are additionally scanned via
    ``_classify_by_summary_text`` on the bug title. Set to False to reproduce
    a metadata-only classification.

    Returns: {
        'Crash': {'instances': [...], 'count': N, 'percentage': X},
        'Correctness': {...},
        'Miscompilation': {...},
        'Diagnostic': {...},
        'Misoptimization': {...},
        'Uncategorized': {'instances': [...], 'count': N, 'percentage': X}
    }
    """
    # Define categories and corresponding keywords
    categories = {
        'Crash': ['ice-on-valid-code', 'ice-on-invalid-code', 'ice-checking', 'error-recovery',
                  'compile-time-hog', 'memory-hog',
                  'assemble-failure', 'link-failure', 'compare-debug-failure'],
        'Correctness': ['accepts-invalid', 'rejects-valid'],
        'Miscompilation': ['wrong-code'],
        'Diagnostic': ['diagnostic', 'false-negative', 'false-positive', 'wrong-debug',
                      'btf-debug', 'ctf-debug', 'dwarf-debug'],
        'Misoptimization': ['missed-optimization', 'ra', 'tail-call', 'code-size']
    }
    
    # Initialize results
    result = {}
    for category in categories:
        result[category] = {
            'instances': [],
            'count': 0,
            'percentage': 0.0
        }
    result['Uncategorized'] = {
        'instances': [],
        'count': 0,
        'percentage': 0.0
    }
    
    total = len(instances)
    
    for instance in instances:
        instance_keywords = instance.get('keywords', [])
        if not isinstance(instance_keywords, list):
            if instance_keywords:
                instance_keywords = [instance_keywords]
            else:
                instance_keywords = []

        # Convert keywords to set for fast lookup
        keyword_set = set(instance_keywords)

        # Check which categories the instance belongs to (first-match, single-category).
        # If a bug carries multiple keywords spanning categories (e.g. wrong-code + ice-on-valid-code),
        # we assign it to the first matching category following the order defined in `categories`
        # (Crash > Correctness > Miscompilation > Diagnostic > Misoptimization). This mirrors the
        # single-category assignment used for LLVM below.
        categorized = False
        for category, keywords in categories.items():
            # If contains any keyword of this category, belongs to this category
            if any(kw in keyword_set for kw in keywords):
                result[category]['instances'].append(instance.get('instance_id', ''))
                result[category]['count'] += 1
                categorized = True
                break

        # Metadata missed. Optionally fall back to bug-title text.
        if not categorized and use_text_fallback:
            text_cat = _classify_by_summary_text(instance)
            if text_cat:
                result[text_cat]['instances'].append(instance.get('instance_id', ''))
                result[text_cat]['count'] += 1
                categorized = True

        # If doesn't belong to any category, classify as Uncategorized
        if not categorized:
            result['Uncategorized']['instances'].append(instance.get('instance_id', ''))
            result['Uncategorized']['count'] += 1
    
    # Calculate percentages
    for category in result:
        if total > 0:
            result[category]['percentage'] = round((result[category]['count'] / total) * 100, 2)
    
    return result


# LLVM component prefix list (labels starting with these prefixes are considered components)
LLVM_COMPONENT_PREFIXES = [
    'clang:', 'llvm:', 'backend:', 'flang:', 'mlir:', 'lld:', 'openmp:',
    'libc:', 'libunwind:', 'polly:', 'bolt:', 'lldb:', 'compiler-rt:'
]

# LLVM standalone component list (these labels themselves are components)
LLVM_STANDALONE_COMPONENTS = [
    'libc++', 'clang-tidy', 'clangd', 'clang-format', 'HLSL', 'vectorizers',
    'debuginfo', 'sanitizers', 'PGO', 'LTO', 'ThinLTO', 'coroutines',
    'TableGen', 'MC', 'linker'
]

# LLVM non-component labels (these are status, metadata, etc., not components)
LLVM_NON_COMPONENT_LABELS = [
    'bugzilla', 'confirmed', 'bug', 'duplicate', 'invalid', 'wontfix',
    'release:backport', 'release:merged', 'release:blocker',
    'good first issue', 'beginner', 'documentation', 'enhancement',
    'c++', 'c++11', 'c++14', 'c++17', 'c++20', 'c++23', 'c99', 'c11', 'c17', 'c23',
    'question', 'needs-bisection', 'needs-reduction', 'needs-investigation',
    'platform:windows', 'platform:linux', 'platform:macos',
    # Symptom keywords (these are not components, they are symptoms)
    'crash', 'crash-on-valid', 'crash-on-invalid', 'hang', 'infinite-loop',
    'missed-optimization', 'miscompilation', 'wrong-code',
    'accepts-invalid', 'rejects-valid', 'reject-valid',
    'false-positive', 'false-negative',
    'regression', 'slow-compile', 'memory-usage',
    # Namespaced symptom labels are still symptoms, not subsystem assignments.
    'llvm:crash', 'llvm:hang', 'llvm:codesize', 'clang:to-be-triaged'
]


def is_llvm_component(label: str) -> bool:
    """
    Determine if a LLVM label is a component
    """
    if not label or not isinstance(label, str):
        return False
    
    label_lower = label.lower()
    
    # Check if in non-component list
    if label_lower in [x.lower() for x in LLVM_NON_COMPONENT_LABELS]:
        return False
    
    # Check if starts with component prefix
    for prefix in LLVM_COMPONENT_PREFIXES:
        if label.startswith(prefix):
            return True
    
    # Check if is standalone component
    if label in LLVM_STANDALONE_COMPONENTS:
        return True
    
    return False


def metadata_components(instance: Dict[str, Any], compiler: str) -> List[str]:
    """Return explicit tracker component assignments for one bug.

    GCC has one Bugzilla ``component`` field. LLVM has no corresponding
    field, so component-bearing GitHub labels are retained verbatim. Status,
    release, platform, and symptom labels are filtered by
    :func:`is_llvm_component`. Multiple LLVM component labels remain multiple
    assignments; this helper never chooses or synthesizes a dominant one.
    """
    compiler = compiler.lower()
    if compiler == 'gcc':
        component = instance.get('component')
        if component is None:
            return []
        component = str(component).strip()
        return [component] if component else []
    if compiler != 'llvm':
        raise ValueError(f'unknown compiler: {compiler}')

    labels = instance.get('label') or []
    if isinstance(labels, str):
        labels = [labels]
    if not isinstance(labels, list):
        return []
    return sorted({
        label.strip()
        for label in labels
        if isinstance(label, str) and is_llvm_component(label.strip())
    })



def classify_llvm_instances_by_labels(instances: List[Dict[str, Any]],
                                       use_text_fallback: bool = True) -> Dict[str, Any]:
    """
    Classify LLVM instances into 5 categories based on labels (first-match,
    single-category: Crash > Correctness > Miscompilation > Diagnostic > Misoptimization).

    If ``use_text_fallback`` is True (default), issues whose labels do not
    match any category are additionally scanned via
    ``_classify_by_summary_text`` on the issue title.

    Returns: {
        'Crash': {'instances': [...], 'count': N, 'percentage': X},
        'Correctness': {...},
        'Miscompilation': {...},
        'Diagnostic': {...},
        'Misoptimization': {...},
        'Uncategorized': {'instances': [...], 'count': N, 'percentage': X}
    }
    """
    # Define LLVM label to GCC five major symptoms mapping
    categories = {
        'Crash': ['crash', 'crash-on-valid', 'crash-on-invalid', 'llvm:crash',
                  'hang', 'llvm:hang'],
        'Correctness': ['accepts-invalid', 'rejects-valid', 'compile-fail'],
        'Miscompilation': ['miscompilation', 'wrong-code',
                          'invalid-code-generation', 'miscompilation:undef'],
        'Diagnostic': ['clang:diagnostics', 'debuginfo', 'wrong-debug',
                      'false-positive', 'false-negative'],
        'Misoptimization': ['missed-optimization', 'slow-compile',
                           'performance', 'code-quality']
    }
    
    # Initialize results
    result = {}
    for category in categories:
        result[category] = {
            'instances': [],
            'count': 0,
            'percentage': 0.0
        }
    result['Uncategorized'] = {
        'instances': [],
        'count': 0,
        'percentage': 0.0
    }
    
    total = len(instances)
    
    for instance in instances:
        instance_labels = instance.get('label', [])
        if not isinstance(instance_labels, list):
            if instance_labels:
                instance_labels = [instance_labels]
            else:
                instance_labels = []
        
        # Convert labels to set for fast lookup (including lowercase matching)
        label_set = set(instance_labels)
        label_set_lower = set(l.lower() for l in instance_labels if isinstance(l, str))
        
        # Check which categories the instance belongs to
        categorized = False
        for category, keywords in categories.items():
            # If contains any keyword of this category, belongs to this category
            for kw in keywords:
                if kw in label_set or kw.lower() in label_set_lower:
                    result[category]['instances'].append(instance.get('instance_id', ''))
                    result[category]['count'] += 1
                    categorized = True
                    break
            if categorized:
                break

        # Metadata missed. Optionally fall back to bug-title text.
        if not categorized and use_text_fallback:
            text_cat = _classify_by_summary_text(instance)
            if text_cat:
                result[text_cat]['instances'].append(instance.get('instance_id', ''))
                result[text_cat]['count'] += 1
                categorized = True

        # If doesn't belong to any category, classify as Uncategorized
        if not categorized:
            result['Uncategorized']['instances'].append(instance.get('instance_id', ''))
            result['Uncategorized']['count'] += 1
    
    # Calculate percentages
    for category in result:
        if total > 0:
            result[category]['percentage'] = round((result[category]['count'] / total) * 100, 2)
    
    return result
