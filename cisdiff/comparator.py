"""
Task 2: Comparator

The three required functions:
  1. load_kde_yamls()                    reads the two YAML files from Task 1
  2. compare_element_names()             KDE names that differ         -> TEXT file
  3. compare_element_requirements()      requirements that differ      -> TEXT file (NAME,REQU)
"""

from __future__ import annotations

import csv
import io
import os
import re
from typing import Dict, List, Tuple

import yaml

NO_NAME_DIFFERENCES = "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"
NO_REQ_DIFFERENCES = "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def _read_yaml(path) -> dict:
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError("YAML path must be a string or path")
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"YAML file not found: {path}")
    if not path.lower().endswith((".yaml", ".yml")):
        raise ValueError(f"Expected a .yaml or .yml file: {path}")
    with open(path, "r", encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"Invalid YAML in {path}: {e}") from e
    if data is None:
        data = {}  # an empty file means no elements were found
    if not isinstance(data, dict):
        raise ValueError(f"Expected a mapping of elements in {path}")
    return data


def load_kde_yamls(yaml_path_1, yaml_path_2) -> Tuple[dict, dict]:
    """(Function 1) Reads and validates the two YAML files created in Task 1."""
    return _read_yaml(yaml_path_1), _read_yaml(yaml_path_2)


def _elements(data: dict) -> Dict[str, dict]:
    """{normalized name: {"name": original name, "requirements": {normalized: original}}}"""
    result: Dict[str, dict] = {}
    for value in data.values():
        if not isinstance(value, dict) or not value.get("name"):
            continue
        name = str(value["name"]).strip()
        reqs = value.get("requirements") or []
        if not isinstance(reqs, list):
            reqs = [reqs]
        entry = result.setdefault(_norm(name), {"name": name, "requirements": {}})
        for r in reqs:
            if r is not None and str(r).strip():
                entry["requirements"].setdefault(_norm(r), str(r).strip())
    return result


def compare_element_names(kdes_1: dict, kdes_2: dict, output_path) -> List[str]:
    """(Function 2) Writes the names of the key data elements that are in only one of the
    two YAML files, one per line. If the names are the same in both files, the file
    contains 'NO DIFFERENCES IN REGARDS TO ELEMENT NAMES'. Returns the different names."""
    e1, e2 = _elements(kdes_1), _elements(kdes_2)
    different = sorted(set(e1) ^ set(e2))
    names = [(e1.get(k) or e2.get(k))["name"] for k in different]
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(names) + "\n" if names else NO_NAME_DIFFERENCES + "\n")
    return names


def compare_element_requirements(kdes_1: dict, kdes_2: dict, output_path) -> List[Tuple[str, str]]:
    """(Function 3) Writes the requirements that differ between the two YAML files as
    NAME,REQU lines: every requirement of an element that is in only one file, and the
    requirements that are in only one file for an element that is in both. If nothing
    differs, the file contains 'NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS'.
    Returns the (name, requirement) tuples."""
    e1, e2 = _elements(kdes_1), _elements(kdes_2)
    rows: List[Tuple[str, str]] = []
    for key in sorted(set(e1) | set(e2)):
        r1 = e1.get(key, {}).get("requirements", {})
        r2 = e2.get(key, {}).get("requirements", {})
        name = (e1.get(key) or e2.get(key))["name"]
        for rk in sorted(set(r1) ^ set(r2)):
            rows.append((name, r1.get(rk) or r2.get(rk)))

    with open(output_path, "w", encoding="utf-8", newline="") as f:
        if rows:
            csv.writer(f, lineterminator="\n").writerows(rows)  # quotes a field only if it has a comma
        else:
            f.write(NO_REQ_DIFFERENCES + "\n")
    return rows


def read_requirement_rows(path) -> List[Tuple[str, str]]:
    """Reads the NAME,REQU lines written by compare_element_requirements()."""
    with open(path, "r", encoding="utf-8", newline="") as f:
        content = f.read()
    if content.strip() in ("", NO_REQ_DIFFERENCES):
        return []
    return [(r[0], r[1]) for r in csv.reader(io.StringIO(content)) if len(r) >= 2]
