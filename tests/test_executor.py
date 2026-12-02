import json
import subprocess
from types import SimpleNamespace

import pandas as pd
import pytest

from cisdiff import executor


# ---- Function 1: load_diff_files -----------------------------------------------------
def test_load_diff_files_reads_names_and_requirement_tuples(tmp_path):
    names = tmp_path / "names.txt"
    reqs = tmp_path / "reqs.txt"
    names.write_text("HEALTHCHECK instruction\nbase image\n")
    reqs.write_text('container user,Run as non-root\nHEALTHCHECK instruction,"Add one, always"\n')
    n, r = executor.load_diff_files(names, reqs)
    assert n == ["HEALTHCHECK instruction", "base image"]
    assert r == [("container user", "Run as non-root"), ("HEALTHCHECK instruction", "Add one, always")]

    names.write_text("NO DIFFERENCES IN REGARDS TO ELEMENT NAMES\n")
    reqs.write_text("NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS\n")
    assert executor.load_diff_files(names, reqs) == ([], [])
    with pytest.raises(FileNotFoundError):
        executor.load_diff_files(tmp_path / "missing.txt", reqs)


# ---- Function 2: map_differences_to_rules --------------------------------------------
def test_map_differences_to_rules_three_possible_outputs(tmp_path):
    out = tmp_path / "rules.txt"
    assert executor.map_differences_to_rules([], [], out) == "NO DIFFERENCES FOUND"
    assert out.read_text().strip() == "NO DIFFERENCES FOUND"

    assert executor.map_differences_to_rules(["network bridge"], [("network bridge", "Do not use it")],
                                             out) == "NO MAPPING FOUND"
    assert out.read_text().strip() == "NO MAPPING FOUND"

    rules = executor.map_differences_to_rules(
        ["HEALTHCHECK instruction"], [("container user", "Run as non-root")], out)
    assert rules.split() == ["DL3002", "DL3012", "DL3057"]
    assert out.read_text().split() == ["DL3002", "DL3012", "DL3057"]


# ---- Function 3: run_hadolint --------------------------------------------------------
@pytest.fixture
def fake_hadolint(monkeypatch):
    """Pretends hadolint is installed and reports two findings for the first file."""
    monkeypatch.setattr(executor.shutil, "which", lambda cmd: "hadolint")

    def fake_run(cmd, **kwargs):
        files = cmd[4:]
        findings = []
        for f in files:
            if f.endswith("one.Dockerfile"):
                findings += [
                    {"code": "DL3002", "column": 1, "file": f, "level": "warning", "line": 3, "message": "root"},
                    {"code": "DL3006", "column": 1, "file": f, "level": "warning", "line": 1, "message": "tag"},
                    {"code": "DL3006", "column": 1, "file": f, "level": "warning", "line": 9, "message": "tag"},
                ]
        return SimpleNamespace(returncode=0, stdout=json.dumps(findings), stderr="")

    monkeypatch.setattr(executor.subprocess, "run", fake_run)


def test_run_hadolint_returns_dataframe_and_filters_rules(tmp_path, fake_hadolint):
    docker_dir = tmp_path / "dockerfiles"
    docker_dir.mkdir()
    (docker_dir / "one.Dockerfile").write_text("FROM ubuntu\n")
    (docker_dir / "two.Dockerfile").write_text("FROM alpine\n")
    (docker_dir / "README.md").write_text("not a dockerfile")

    all_rules = tmp_path / "all.txt"
    all_rules.write_text("NO MAPPING FOUND\n")
    df = executor.run_hadolint(all_rules, docker_dir, cache_dir=tmp_path / "cache")
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns) == ["FilePath", "DefaultSeverity", "RULEID", "LINE", "MESSAGE"]
    assert len(df) == 3
    assert df.attrs["files_scanned"] == 2 and df.attrs["failed_files"] == []

    only_one = tmp_path / "some.txt"
    only_one.write_text("DL3002\n")
    df2 = executor.run_hadolint(only_one, docker_dir, cache_dir=tmp_path / "cache")
    assert set(df2["RULEID"]) == {"DL3002"} and len(df2) == 1
    assert df2["FilePath"].iloc[0] == "one.Dockerfile"


def test_run_hadolint_reads_a_zip_and_reports_missing_tool(tmp_path, fake_hadolint, monkeypatch):
    import zipfile

    zpath = tmp_path / "dockerfiles.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("set/one.Dockerfile", "FROM ubuntu\n")
    rules = tmp_path / "r.txt"
    rules.write_text("NO DIFFERENCES FOUND\n")
    df = executor.run_hadolint(rules, zpath, cache_dir=tmp_path / "cache")
    assert len(df) == 3 and df["FilePath"].iloc[0] == "set/one.Dockerfile"

    monkeypatch.setattr(executor.shutil, "which", lambda cmd: None)
    monkeypatch.delenv("HADOLINT_PATH", raising=False)
    with pytest.raises(executor.HadolintError):
        executor.run_hadolint(rules, zpath)


# ---- Function 4: generate_csv --------------------------------------------------------
def test_generate_csv_has_required_headers_and_counts(tmp_path):
    df = pd.DataFrame([
        {"FilePath": "a/Dockerfile", "DefaultSeverity": "warning", "RULEID": "DL3006", "LINE": 1, "MESSAGE": "x"},
        {"FilePath": "a/Dockerfile", "DefaultSeverity": "warning", "RULEID": "DL3006", "LINE": 5, "MESSAGE": "x"},
        {"FilePath": "a/Dockerfile", "DefaultSeverity": "error", "RULEID": "DL3002", "LINE": 2, "MESSAGE": "y"},
    ])
    path = executor.generate_csv(df, tmp_path / "results.csv")
    lines = open(path).read().splitlines()
    assert lines[0] == "FilePath,DefaultSeverity,RULEID,COUNT"
    assert "a/Dockerfile,warning,DL3006,2" in lines
    assert "a/Dockerfile,error,DL3002,1" in lines

    empty = executor.generate_csv(pd.DataFrame(columns=df.columns), tmp_path / "empty.csv")
    assert open(empty).read().strip() == "FilePath,DefaultSeverity,RULEID,COUNT"
