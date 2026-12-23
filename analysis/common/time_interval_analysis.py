"""Lifecycle timestamp parsing and classification helpers."""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import numpy as np


SOURCE_TIMEZONE = timezone(timedelta(hours=8))

# Try to import ruptures
try:
    import ruptures as rpt
    HAS_RUPTURES = True
except ImportError:
    HAS_RUPTURES = False
    print("Warning: ruptures library not installed, cannot detect T3")


# GCC version release time mapping
GCC_VERSION_RELEASES = """GCC 15.2	August 8, 2025
GCC 12.5	July 11, 2025
GCC 13.4	June 20, 2025
GCC 15.1	April 25, 2025
GCC 11.6	April 25, 2025
GCC 14.3	April 25, 2025
GCC 14.2	August 1, 2024
GCC 11.5	July 19, 2024
GCC 12.4	June 20, 2024
GCC 13.3	May 21, 2024
GCC 14.1	May 7, 2024
GCC 13.2	July 27, 2023
GCC 11.4	May 29, 2023
GCC 12.3	May 8, 2023
GCC 13.1	April 26, 2023
GCC 10.5	July 7, 2023
GCC 12.2	August 19, 2022
GCC 10.4	June 28, 2022
GCC 11.3	April 21, 2022
GCC 12.1	May 6, 2022
GCC 9.5	May 27, 2022
GCC 11.2	July 28, 2021
GCC 9.4	June 1, 2021
GCC 10.3	April 8, 2021
GCC 11.1	April 27, 2021
GCC 8.5	May 14, 2021
GCC 10.2	July 23, 2020
GCC 9.3	March 12, 2020
GCC 8.4	March 4, 2020
GCC 10.1	May 7, 2020
GCC 7.5	November 14, 2019
GCC 9.2	August 12, 2019
GCC 8.3	February 22, 2019
GCC 9.1	May 3, 2019
GCC 7.4	December 6, 2018
GCC 6.5	October 26, 2018
GCC 8.2	July 26, 2018
GCC 8.1	May 2, 2018
GCC 5.5	October 10, 2017
GCC 7.2	August 14, 2017
GCC 6.4	July 4, 2017
GCC 7.1	May 2, 2017
GCC 4.9.4	August 3, 2016
GCC 6.2	August 22, 2016
GCC 5.4	June 3, 2016
GCC 6.1	April 27, 2016
GCC 5.3	December 4, 2015
GCC 4.8.5	June 23, 2015
GCC 5.2	July 16, 2015
GCC 4.9.3	June 26, 2015
GCC 5.1	April 22, 2015
GCC 4.8.4	December 19, 2014
GCC 4.9.2	October 30, 2014
GCC 4.9.1	July 16, 2014
GCC 4.8.3	May 22, 2014
GCC 4.7.4	June 12, 2014
GCC 4.9.0	April 22, 2014
GCC 4.8.2	October 16, 2013
GCC 4.7.3	April 11, 2013
GCC 4.6.4	April 12, 2013
GCC 4.8.1	May 31, 2013
GCC 4.8.0	March 22, 2013
GCC 4.7.2	September 20, 2012
GCC 4.5.4	July 2, 2012
GCC 4.7.1	June 14, 2012
GCC 4.6.3	March 1, 2012
GCC 4.7.0	March 22, 2012
GCC 4.4.7	March 13, 2012
GCC 4.6.2	October 26, 2011
GCC 4.5.3	April 28, 2011
GCC 4.6.1	June 27, 2011
GCC 4.4.6	April 16, 2011
GCC 4.6.0	March 25, 2011
GCC 4.3.6	June 27, 2011
GCC 4.5.2	December 16, 2010
GCC 4.4.5	October 1, 2010
GCC 4.5.1	July 31, 2010
GCC 4.3.5	May 22, 2010
GCC 4.4.4	April 29, 2010
GCC 4.5.0	April 14, 2010
GCC 4.4.3	January 21, 2010
GCC 4.3.4	August 4, 2009
GCC 4.4.2	October 15, 2009
GCC 4.4.1	July 22, 2009
GCC 4.4.0	April 21, 2009
GCC 4.3.3	January 24, 2009
GCC 4.3.2	August 27, 2008
GCC 4.2.4	May 19, 2008
GCC 4.3.1	June 6, 2008
GCC 4.3.0	March 5, 2008
GCC 4.2.3	February 1, 2008
GCC 4.1.2	February 13, 2007
GCC 4.2.2	October 7, 2007
GCC 4.2.1	July 18, 2007
GCC 4.2.0	May 13, 2007
GCC 4.0.4	January 31, 2007
GCC 4.1.1	May 24, 2006
GCC 4.0.3	March 10, 2006
GCC 3.4.6	March 6, 2006
GCC 4.1.0	February 28, 2006
GCC 4.0.2	September 28, 2005
GCC 3.4.5	November 30, 2005
GCC 4.0.1	July 7, 2005
GCC 3.4.4	May 18, 2005
GCC 3.3.6	May 3, 2005
GCC 4.0.0	April 20, 2005
GCC 3.4.3	November 4, 2004
GCC 3.3.5	September 30, 2004
GCC 3.4.2	September 6, 2004
GCC 3.4.1	July 1, 2004
GCC 3.3.4	May 31, 2004
GCC 3.4.0	April 18, 2004
GCC 3.3.3	February 14, 2004
GCC 3.3.2	October 17, 2003
GCC 3.3.1	August 8, 2003
GCC 3.3	May 13, 2003
GCC 3.2.3	April 22, 2003
GCC 3.2.2	February 5, 2003
GCC 3.2.1	November 19, 2002
GCC 3.2	August 14, 2002
GCC 3.1.1	July 25, 2002
GCC 3.1	May 15, 2002
GCC 3.0.4	February 20, 2002
GCC 3.0.3	December 20, 2001
GCC 3.0.2	October 25, 2001
GCC 3.0.1	August 20, 2001
GCC 3.0	June 18, 2001"""


def build_gcc_version_map() -> Dict[str, datetime]:
    """Build GCC version to release time mapping"""
    version_map = {}
    
    for line in GCC_VERSION_RELEASES.strip().split('\n'):
        parts = line.split('\t')
        if len(parts) != 2:
            continue
        
        version_str = parts[0].strip().replace('GCC ', '')
        date_str = parts[1].strip()
        
        try:
            release_date = datetime.strptime(date_str, '%B %d, %Y')
            version_map[version_str] = release_date
        except ValueError:
            continue
    
    return version_map


def parse_datetime(value) -> Optional[datetime]:
    """Parse various timestamp formats"""
    if value is None:
        return None
    
    if isinstance(value, (int, float)):
        if value == 0:
            return None
        try:
            return datetime.fromtimestamp(value, SOURCE_TIMEZONE).replace(tzinfo=None)
        except (OSError, ValueError):
            return None
    
    if isinstance(value, str):
        formats = [
            '%Y-%m-%d',
            '%Y-%m-%d %H:%M:%S',
            '%Y-%m-%d %H:%M:%S UTC',
            '%a %b %d %H:%M:%S UTC %Y',
        ]
        for fmt in formats:
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    
    return None



def extract_comment_timestamps(comment_details: List[Dict]) -> List[datetime]:
    """Extract timestamp list from comment_details"""
    timestamps = []
    
    for comment in comment_details:
        time_str = comment.get('Time')
        if not time_str:
            continue
        
        dt = parse_datetime(time_str)
        if dt:
            timestamps.append(dt)
    
    return sorted(timestamps)


def compute_arrival_intervals(timestamps: List[datetime]) -> List[float]:
    """Compute time intervals between adjacent comments (in seconds)"""
    if len(timestamps) < 2:
        return []
    
    intervals = []
    for i in range(1, len(timestamps)):
        delta = (timestamps[i] - timestamps[i-1]).total_seconds()
        intervals.append(delta)
    
    return intervals


def get_first_acceleration_time(timestamps: List[datetime], penalty: float = None, min_size: int = 2, *, strict: bool = False) -> Optional[datetime]:
    """
    Use PELT algorithm to detect the first acceleration point (point where comment interval suddenly becomes shorter)
    Returns the timestamp corresponding to the acceleration point
    
    Args:
        timestamps: List of comment timestamps
        penalty: PELT penalty parameter. If None, uses BIC-type penalty: p * log(n), 
                 where p=1 (detecting mean change) and n is the data length.
        min_size: Minimum segment size for PELT algorithm
        strict: Propagate detector errors during validation
    """
    if not HAS_RUPTURES:
        return None
    
    if len(timestamps) < 5:
        return None
    
    intervals = compute_arrival_intervals(timestamps)
    if len(intervals) < 4:
        return None
    
    # Convert inter-comment intervals to hours.
    intervals_hours = [i / 3600.0 for i in intervals]
    signal = np.array(intervals_hours).reshape(-1, 1)
    
    # Use BIC-type penalty if not specified: penalty = p * log(n)
    # For l2 model (mean change detection), p = 1
    n = len(signal)
    if penalty is None:
        penalty = np.log(n)  # BIC penalty with p=1
    
    try:
        # Detect mean shifts with the l2 cost model.
        algo = rpt.Pelt(model="l2", min_size=min_size, jump=5).fit(signal)
        result = algo.predict(pen=penalty)
        
        # result contains the last point, need to exclude it
        changepoints = [cp for cp in result if cp < len(intervals)]
        
        if not changepoints:
            return None
        
        # Find the first acceleration point (point where interval becomes shorter)
        for cp_idx in sorted(changepoints):
            if cp_idx <= 0 or cp_idx >= len(intervals):
                continue
            
            before_intervals = intervals_hours[max(0, cp_idx-3):cp_idx]
            after_intervals = intervals_hours[cp_idx:min(len(intervals), cp_idx+3)]
            
            if not before_intervals or not after_intervals:
                continue
            
            avg_before = np.mean(before_intervals)
            avg_after = np.mean(after_intervals)
            
            # If interval after change is shorter (faster response)
            if avg_after < avg_before and avg_before > 0:
                timestamp_idx = cp_idx + 1
                if timestamp_idx < len(timestamps):
                    return timestamps[timestamp_idx]
        
        return None
        
    except Exception:
        if strict:
            raise
        return None


def classify_by_symptom_category_gcc(keywords: List[str]) -> List[str]:
    """GCC: Classify by keywords into 5 symptom categories"""
    categories = {
        'Crash': ['ice-on-valid-code', 'ice-on-invalid-code', 'ice-checking', 'error-recovery'],
        'Correctness': ['accepts-invalid', 'rejects-valid'],
        'Miscompilation': ['wrong-code'],
        'Diagnostic': ['diagnostic', 'false-negative', 'false-positive', 'wrong-debug', 
                      'btf-debug', 'ctf-debug', 'dwarf-debug'],
        'Misoptimization': ['missed-optimization', 'ra', 'tail-call', 'code-size']
    }
    
    keyword_set = set(keywords)
    matched = []
    
    for category, kw_list in categories.items():
        if any(kw in keyword_set for kw in kw_list):
            matched.append(category)
    
    return matched if matched else ['Uncategorized']


def classify_by_symptom_category_llvm(labels: List[str]) -> List[str]:
    """LLVM: Classify by label into 5 symptom categories"""
    categories = {
        'Crash': ['crash', 'crash-on-valid', 'crash-on-invalid', 'llvm:crash', 
                  'hang', 'infinite-loop', 'assertion', 'segfault'],
        'Correctness': ['accepts-invalid', 'rejects-valid', 'reject-valid'],
        'Miscompilation': ['miscompilation', 'wrong-code', 'miscompilation:unclassified'],
        'Diagnostic': ['clang:diagnostics', 'false-positive', 'false-negative', 
                      'debuginfo', 'wrong-debug'],
        'Misoptimization': ['missed-optimization', 'slow-compile', 'compile-time',
                           'code-size', 'performance']
    }
    
    label_set = set(labels)
    label_set_lower = set(l.lower() for l in labels if isinstance(l, str))
    matched = []
    
    for category, kw_list in categories.items():
        for kw in kw_list:
            if kw in label_set or kw.lower() in label_set_lower:
                matched.append(category)
                break
    
    return matched if matched else ['Uncategorized']


"""LLVM release dates for qualified T1 results; excluded RC labels omitted."""
from datetime import datetime

LLVM_VERSION_RELEASES = """LLVM 2.6.0	October 23, 2009
LLVM 2.7.0	April 27, 2010
LLVM 2.8.0	October 05, 2010
LLVM 2.9.0	April 06, 2011
LLVM 3.0.0	December 01, 2011
LLVM 3.1.0	May 22, 2012
LLVM 3.2.0	December 20, 2012
LLVM 3.3.0	June 17, 2013
LLVM 3.4.0	January 02, 2014
LLVM 3.4.1	May 07, 2014
LLVM 3.5.0	September 03, 2014
LLVM 3.5.1	January 20, 2015
LLVM 3.5.2	April 02, 2015
LLVM 3.6.0	February 27, 2015
LLVM 3.6.1	May 26, 2015
LLVM 3.6.2	July 16, 2015
LLVM 3.7.0	September 01, 2015
LLVM 3.7.1	January 05, 2016
LLVM 3.8.0	March 08, 2016
LLVM 3.8.1	July 11, 2016
LLVM 3.9.0	September 02, 2016
LLVM 3.9.1	December 23, 2016
LLVM 4.0.0	March 13, 2017
LLVM 4.0.1	July 04, 2017
LLVM 5.0.0	September 07, 2017
LLVM 5.0.1	December 21, 2017
LLVM 5.0.2	May 16, 2018
LLVM 6.0.0	March 08, 2018
LLVM 6.0.1	July 05, 2018
LLVM 7.0.0	September 19, 2018
LLVM 7.0.1	December 21, 2018
LLVM 7.1.0	May 10, 2019
LLVM 8.0.0	March 20, 2019
LLVM 8.0.1	July 19, 2019
LLVM 9.0.0	September 19, 2019
LLVM 9.0.1	December 20, 2019
LLVM 10.0.0	March 24, 2020
LLVM 10.0.1	August 06, 2020
LLVM 11.0.0	October 12, 2020
LLVM 11.0.1	January 14, 2021
LLVM 11.1.0	February 25, 2021
LLVM 12.0.0	April 14, 2021
LLVM 12.0.1	July 08, 2021
LLVM 13.0.0	October 04, 2021
LLVM 13.0.1	February 07, 2022
LLVM 14.0.0	March 25, 2022
LLVM 14.0.1	April 12, 2022
LLVM 14.0.2	April 26, 2022
LLVM 14.0.3	April 29, 2022
LLVM 14.0.4	May 24, 2022
LLVM 14.0.5	June 10, 2022
LLVM 14.0.6	June 24, 2022
LLVM 15.0.0	September 06, 2022
LLVM 15.0.1	September 20, 2022
LLVM 15.0.2	October 04, 2022
LLVM 15.0.3	October 18, 2022
LLVM 15.0.4	November 02, 2022
LLVM 15.0.5	November 16, 2022
LLVM 15.0.6	November 29, 2022
LLVM 15.0.7	January 12, 2023
LLVM 16.0.0	March 17, 2023
LLVM 16.0.1	April 05, 2023
LLVM 16.0.2	April 19, 2023
LLVM 16.0.3	May 03, 2023
LLVM 16.0.4	May 16, 2023
LLVM 16.0.5	June 02, 2023
LLVM 16.0.6	June 13, 2023
LLVM 17.0.1	September 09, 2023
LLVM 17.0.2	October 03, 2023
LLVM 17.0.3	October 17, 2023
LLVM 17.0.4	October 31, 2023
LLVM 17.0.5	November 14, 2023
LLVM 17.0.6	November 28, 2023
LLVM 18.1.1	March 08, 2024
LLVM 18.1.2	March 19, 2024
LLVM 18.1.3	April 04, 2024
LLVM 18.1.4	April 17, 2024
LLVM 18.1.5	May 02, 2024
LLVM 18.1.6	May 18, 2024
LLVM 18.1.7	June 06, 2024
LLVM 18.1.8	June 20, 2024
LLVM 19.1.0	September 17, 2024
LLVM 19.1.1	October 01, 2024
LLVM 19.1.2	October 15, 2024
LLVM 19.1.3	October 30, 2024
LLVM 19.1.4	November 19, 2024
LLVM 19.1.5	December 03, 2024
LLVM 19.1.6	December 17, 2024
LLVM 19.1.7	January 14, 2025
LLVM 20.1.0	March 04, 2025
LLVM 20.1.1	March 18, 2025
LLVM 20.1.2	April 02, 2025
LLVM 20.1.3	April 16, 2025
LLVM 20.1.4	April 30, 2025
LLVM 20.1.5	May 14, 2025
LLVM 20.1.6	May 28, 2025
LLVM 20.1.7	June 13, 2025
LLVM 20.1.8	July 09, 2025
LLVM 21.1.0	August 26, 2025
LLVM 21.1.1	September 10, 2025
LLVM 21.1.2	September 23, 2025
LLVM 21.1.3	October 07, 2025
LLVM 21.1.4	October 21, 2025
LLVM 21.1.5	November 04, 2025
LLVM 21.1.6	November 18, 2025
LLVM 21.1.7	December 02, 2025
LLVM 21.1.8	December 16, 2025
LLVM 22.1.0	February 24, 2026
LLVM 22.1.1	March 10, 2026
LLVM 22.1.2	March 24, 2026
LLVM 22.1.3	April 07, 2026
LLVM 22.1.4	April 21, 2026
LLVM 22.1.5	May 05, 2026
LLVM 22.1.6	May 19, 2026
LLVM 22.1.7	June 02, 2026
LLVM 22.1.8	June 16, 2026
LLVM 23.1.0	July 25, 2026
LLVM 23.1.1	September 08, 2026
LLVM 23.1.2	September 22, 2026
LLVM 23.1.3	October 06, 2026
LLVM 23.1.4	October 20, 2026
LLVM 23.1.5	November 03, 2026
LLVM 23.1.6	November 17, 2026
LLVM 23.1.7	December 02, 2026"""

def build_llvm_version_map():
    return {version.removeprefix("LLVM "): datetime.strptime(date, "%B %d, %Y")
            for version, date in (line.split("\t") for line in LLVM_VERSION_RELEASES.splitlines())}
