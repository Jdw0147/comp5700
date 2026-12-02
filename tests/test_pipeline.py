"""End-to-end test of main.run() with a fake LLM (no model download, no Hadolint)."""

import main
from cisdiff import extractor
from tests.helpers import BASE_LINES, HEALTHCHECK_LINES, FakeClient, make_pdf


def test_pipeline_finds_the_added_requirement(tmp_path, monkeypatch):
    monkeypatch.setattr(extractor, "GemmaClient", FakeClient)
    v0 = make_pdf(tmp_path / "docker-cis-v0.pdf", BASE_LINES)
    v1 = make_pdf(tmp_path / "docker-cis-v1.pdf", BASE_LINES + HEALTHCHECK_LINES)

    out = main.run(v0, v1, dockerfiles=None, output_dir=tmp_path / "output")
    assert (out / "docker-cis-v0-kdes.yaml").exists()
    assert (out / "docker-cis-v1-kdes.yaml").exists()
    assert (out / "llm-outputs.txt").exists()
    assert "HEALTHCHECK instruction" in (out / "element-name-differences.txt").read_text()
    assert "HEALTHCHECK instruction,Add a HEALTHCHECK instruction" in \
        (out / "element-requirement-differences.txt").read_text()
    assert (out / "hadolint-rules.txt").read_text().split() == ["DL3012", "DL3057"]


def test_pipeline_same_document_twice_has_no_differences(tmp_path, monkeypatch):
    monkeypatch.setattr(extractor, "GemmaClient", FakeClient)
    v1 = make_pdf(tmp_path / "docker-cis-v1.pdf", BASE_LINES + HEALTHCHECK_LINES)

    out = main.run(v1, v1, dockerfiles=None, output_dir=tmp_path / "output")
    assert (out / "element-name-differences.txt").read_text().strip() == \
        "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"
    assert (out / "element-requirement-differences.txt").read_text().strip() == \
        "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"
    assert (out / "hadolint-rules.txt").read_text().strip() == "NO DIFFERENCES FOUND"
