"""
Task 3: Executor

The four required functions:
  1. load_diff_files()               reads the two TEXT files from Task 2
  2. map_differences_to_rules()      decides which Hadolint rules match the differences
  3. run_hadolint()                  runs Hadolint on the Dockerfiles -> pandas DataFrame
  4. generate_csv()                  writes FilePath,DefaultSeverity,RULEID,COUNT

Hadolint must be installed (https://github.com/hadolint/hadolint). If it is not on PATH,
set the environment variable HADOLINT_PATH to the executable.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

from .comparator import NO_NAME_DIFFERENCES, NO_REQ_DIFFERENCES, read_requirement_rows

NO_DIFFERENCES = "NO DIFFERENCES FOUND"
NO_MAPPING = "NO MAPPING FOUND"

# ---------------------------------------------------------------------------
# Key-value table: words in the differences -> Hadolint rules.
# Only CIS Docker Benchmark recommendations that relate to Dockerfiles (section 4,
# "Container Images and Build File Configuration") are mapped. Edit this table to
# change the mapping.
# ---------------------------------------------------------------------------
RULE_MAP: List[Tuple[List[str], List[str], str]] = [
    # (regular expressions to look for, Hadolint rules, CIS recommendation)
    ([r"non-?root", r"container user", r"\buser (?:for|in) (?:the )?container",
      r"\buser instruction", r"\broot user"],
     ["DL3002"], "4.1 a user for the container has been created"),
    ([r"trusted base image", r"\bbase images?\b"],
     ["DL3026"], "4.2 containers use only trusted base images"),
    ([r"unnecessary packages", r"additional packages", r"no-install-recommends"],
     ["DL3015"], "4.3 unnecessary packages are not installed"),
    ([r"health ?check"],
     ["DL3057", "DL3012"], "4.6 HEALTHCHECK instructions have been added"),
    ([r"\bcopy\b[^.\n]*\badd\b", r"\badd\b instructions?"],
     ["DL3020"], "4.9 COPY is used instead of ADD"),
]


# ---------------------------------------------------------------------------
# 1. Read the two TEXT files from Task 2
# ---------------------------------------------------------------------------
def load_diff_files(names_file, requirements_file) -> Tuple[List[str], List[Tuple[str, str]]]:
    """(Function 1) Reads the element-name differences and the NAME,REQU differences.

    Returns (names, requirement_rows). Both lists are empty when the files only contain
    the 'NO DIFFERENCES ...' sentence.
    """
    for p in (names_file, requirements_file):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Difference file not found: {p}")
    with open(names_file, "r", encoding="utf-8") as f:
        lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    names = [] if lines in ([], [NO_NAME_DIFFERENCES]) else lines
    return names, read_requirement_rows(requirements_file)


# ---------------------------------------------------------------------------
# 2. Map the differences to Hadolint rules
# ---------------------------------------------------------------------------
def map_differences_to_rules(names: List[str], requirements: List[Tuple[str, str]],
                             output_path) -> str:
    """(Function 2) Writes a TEXT file that contains exactly one of:
         NO DIFFERENCES FOUND                    (nothing differs)
         NO MAPPING FOUND                        (differences, but no Hadolint rule matches)
         the Hadolint rule IDs, one per line     (rules that map to the differences)
    Returns the text that was written."""
    if not names and not requirements:
        content = NO_DIFFERENCES
    else:
        text = " \n".join(list(names) + [f"{n} {r}" for n, r in requirements]).lower()
        rules: List[str] = []
        for patterns, rule_ids, _ in RULE_MAP:
            if any(re.search(p, text) for p in patterns):
                rules += [r for r in rule_ids if r not in rules]
        content = "\n".join(sorted(rules)) if rules else NO_MAPPING
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content + "\n")
    return content


# ---------------------------------------------------------------------------
# 3. Run Hadolint
# ---------------------------------------------------------------------------
class HadolintError(RuntimeError):
    pass


def _read_rule_filter(rules_file) -> Optional[set]:
    """None means 'use all rules'; otherwise the set of rule IDs to keep."""
    with open(rules_file, "r", encoding="utf-8") as f:
        content = f.read().strip()
    if content in (NO_DIFFERENCES, NO_MAPPING, ""):
        return None
    ids = set(re.findall(r"\b(?:DL|SC)\d{4}\b", content))
    return ids or None


def _find_hadolint(cmd: str = "hadolint") -> str:
    exe = os.environ.get("HADOLINT_PATH") or shutil.which(cmd)
    if not exe:
        raise HadolintError(
            "Hadolint was not found. Install it from https://github.com/hadolint/hadolint "
            "and put it on PATH (on Windows name it hadolint.exe), or set HADOLINT_PATH."
        )
    return exe


def _is_dockerfile(name: str) -> bool:
    low = name.lower()
    return low == "dockerfile" or low.startswith("dockerfile") or low.endswith(".dockerfile")


def collect_dockerfiles(source, cache_dir=None) -> Tuple[Path, List[Path]]:
    """Returns (root folder, list of Dockerfiles) for a .zip file or a folder."""
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f"Dockerfiles location not found: {source}")
    if source.is_file() and source.suffix.lower() == ".zip":
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
        base = Path(cache_dir) if cache_dir else Path(tempfile.gettempdir())
        root = base / f"dockerfiles-{digest}"
        if not root.exists():
            root.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(source) as zf:
                for member in zf.infolist():
                    target = (root / member.filename).resolve()
                    if root.resolve() not in target.parents and target != root.resolve():
                        continue  # ignore paths that try to leave the folder
                    if member.is_dir() or member.filename.startswith("__MACOSX"):
                        continue
                    zf.extract(member, root)
    elif source.is_dir():
        root = source
    else:
        raise ValueError(f"Expected a .zip file or a folder: {source}")

    everything = [p for p in sorted(root.rglob("*"))
                  if p.is_file() and not p.name.startswith("._") and "__MACOSX" not in p.parts]
    files = [p for p in everything if _is_dockerfile(p.name)] or everything
    return root, files


def _scan(exe: str, files: List[Path]) -> Dict[str, List[dict]]:
    """Runs Hadolint (all rules) on some files; returns {file path: findings}."""
    proc = subprocess.run([exe, "--no-fail", "--format", "json", *map(str, files)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = proc.stdout.strip()
    if not out:
        if proc.returncode != 0:
            raise HadolintError(proc.stderr.strip() or f"hadolint exited with {proc.returncode}")
        return {str(f): [] for f in files}
    try:
        items = json.loads(out)
    except json.JSONDecodeError as e:
        raise HadolintError(f"Could not read Hadolint output: {e}") from e
    result: Dict[str, List[dict]] = {str(f): [] for f in files}
    for item in items:
        result.setdefault(item.get("file", ""), []).append(
            {"code": item.get("code"), "level": item.get("level"),
             "line": item.get("line"), "message": item.get("message")})
    return result


def run_hadolint(rules_file, dockerfiles, cache_dir=None, hadolint_cmd: str = "hadolint",
                 batch_size: int = 40) -> pd.DataFrame:
    """(Function 3) Runs Hadolint on the Dockerfiles, based on the TEXT file from Function 2.

    If the file says NO DIFFERENCES FOUND or NO MAPPING FOUND, all Hadolint rules are
    used. Otherwise only the findings of the listed rules are kept.

    Hadolint always checks every file with all rules once (results are cached by file
    content when cache_dir is given, so repeated runs are fast); the rule list is then
    applied to those findings.

    Returns a DataFrame with the columns FilePath, DefaultSeverity, RULEID, LINE,
    MESSAGE. df.attrs["files_scanned"] and df.attrs["failed_files"] describe the scan.
    """
    wanted = _read_rule_filter(rules_file)
    exe = _find_hadolint(hadolint_cmd)
    root, files = collect_dockerfiles(dockerfiles, cache_dir)

    cache: Dict[str, List[dict]] = {}
    cache_path = None
    if cache_dir:
        cache_path = Path(cache_dir) / "hadolint-cache.json"
        if cache_path.exists():
            cache = json.loads(cache_path.read_text(encoding="utf-8"))

    hashes = {f: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    todo = [f for f in files if hashes[f] not in cache]
    failed: List[str] = []

    def scan_group(group: List[Path]) -> None:
        try:
            results = _scan(exe, group)
        except HadolintError:
            if len(group) == 1:
                failed.append(str(group[0]))
                return
            for f in group:  # find out which file is the problem
                scan_group([f])
            return
        for f in group:
            cache[hashes[f]] = results.get(str(f), [])

    for i in range(0, len(todo), batch_size):
        scan_group(todo[i:i + batch_size])
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache), encoding="utf-8")

    rows = []
    for f in files:
        for item in cache.get(hashes[f], []):
            if wanted is None or item["code"] in wanted:
                rows.append({"FilePath": f.relative_to(root).as_posix(),
                             "DefaultSeverity": item["level"], "RULEID": item["code"],
                             "LINE": item["line"], "MESSAGE": item["message"]})
    df = pd.DataFrame(rows, columns=["FilePath", "DefaultSeverity", "RULEID", "LINE", "MESSAGE"])
    df.attrs["files_scanned"] = len(files) - len(failed)
    df.attrs["failed_files"] = failed
    return df


# ---------------------------------------------------------------------------
# 4. CSV file
# ---------------------------------------------------------------------------
def generate_csv(df: pd.DataFrame, output_path) -> str:
    """(Function 4) Writes a CSV file with the headers FilePath, DefaultSeverity, RULEID,
    COUNT. COUNT is how many times the rule was reported for that file."""
    columns = ["FilePath", "DefaultSeverity", "RULEID"]
    if len(df) == 0:
        out = pd.DataFrame(columns=columns + ["COUNT"])
    else:
        out = df.groupby(columns, as_index=False).size().rename(columns={"size": "COUNT"})
        out = out.sort_values(columns).reset_index(drop=True)
    out.to_csv(output_path, index=False)
    return str(output_path)
