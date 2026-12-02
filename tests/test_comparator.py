import pytest
import yaml

from cisdiff import comparator

V0 = {
    "element1": {"name": "container user", "requirements": ["Create a user", "Run as non-root"]},
    "element2": {"name": "base image", "requirements": ["Use trusted images"]},
}
V1 = {
    "element1": {"name": "Container User", "requirements": ["Create a user", "Add a USER instruction"]},
    "element2": {"name": "base image", "requirements": ["Use trusted images"]},
    "element3": {"name": "HEALTHCHECK instruction", "requirements": ["Add a HEALTHCHECK, always"]},
}


def write_yaml(path, data):
    path.write_text(yaml.safe_dump(data))
    return path


# ---- Function 1: load_kde_yamls ------------------------------------------------------
def test_load_kde_yamls_reads_both_files_and_validates(tmp_path):
    a = write_yaml(tmp_path / "a-kdes.yaml", V0)
    b = write_yaml(tmp_path / "b-kdes.yaml", V1)
    k1, k2 = comparator.load_kde_yamls(a, b)
    assert k1 == V0 and k2 == V1
    with pytest.raises(FileNotFoundError):
        comparator.load_kde_yamls(a, tmp_path / "nope.yaml")
    (tmp_path / "c.txt").write_text("x")
    with pytest.raises(ValueError):
        comparator.load_kde_yamls(a, tmp_path / "c.txt")
    (tmp_path / "bad.yaml").write_text("- just\n- a list\n")
    with pytest.raises(ValueError):
        comparator.load_kde_yamls(a, tmp_path / "bad.yaml")


# ---- Function 2: compare_element_names -----------------------------------------------
def test_compare_element_names_lists_only_different_names(tmp_path):
    out = tmp_path / "names.txt"
    names = comparator.compare_element_names(V0, V1, out)
    assert names == ["HEALTHCHECK instruction"]  # 'Container User' vs 'container user' is the same
    assert out.read_text().strip() == "HEALTHCHECK instruction"


def test_compare_element_names_reports_no_differences(tmp_path):
    out = tmp_path / "names.txt"
    assert comparator.compare_element_names(V0, V0, out) == []
    assert out.read_text().strip() == "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"


# ---- Function 3: compare_element_requirements ----------------------------------------
def test_compare_element_requirements_writes_name_requ_tuples(tmp_path):
    out = tmp_path / "reqs.txt"
    rows = comparator.compare_element_requirements(V0, V1, out)
    assert ("container user", "Run as non-root") in rows
    assert ("container user", "Add a USER instruction") in rows
    assert ("HEALTHCHECK instruction", "Add a HEALTHCHECK, always") in rows
    assert len(rows) == 3
    lines = out.read_text().splitlines()
    assert "container user,Run as non-root" in lines
    assert 'HEALTHCHECK instruction,"Add a HEALTHCHECK, always"' in lines  # comma is quoted
    assert comparator.read_requirement_rows(out) == rows  # round trip


def test_compare_element_requirements_reports_no_differences(tmp_path):
    out = tmp_path / "reqs.txt"
    assert comparator.compare_element_requirements(V1, V1, out) == []
    assert out.read_text().strip() == "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"
