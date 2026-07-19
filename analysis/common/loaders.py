"""
Data Loading Module
"""

import json
from typing import Dict, List, Any


def load_instances(file_path: str) -> List[Dict[str, Any]]:
    """Load all instance elements from JSON file"""
    print(f"Loading {file_path}...")
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    if isinstance(data, list):
        instances = data
    else:
        instances = [data]
    
    print(f"  Loaded {len(instances)} instances")
    return instances
