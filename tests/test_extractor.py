import pytest

from cisdiff import extractor
from tests.helpers import BASE_LINES, FakeClient, make_pdf


# ---- Function 1: load_documents ------------------------------------------------------
def test_load_documents_reads_pdfs_and_rejects_bad_input(tmp_path):
    pdf = make_pdf(tmp_path / "docker-cis-v0.pdf", BASE_LINES)
    doc1, doc2 = extractor.load_documents(pdf, pdf)  # the same file twice is allowed
    assert doc1.name == "docker-cis-v0"
    assert [r.number for r in doc1.requirements] == ["4.1", "4.2", "4.3"]
    assert "non-root user" in doc1.requirements[0].text

    with pytest.raises(FileNotFoundError):
        extractor.load_documents(tmp_path / "missing.pdf", pdf)
    (tmp_path / "notes.txt").write_text("hello")
    with pytest.raises(ValueError):
        extractor.load_documents(tmp_path / "notes.txt", pdf)
    (tmp_path / "fake.pdf").write_text("this is not a pdf")
    with pytest.raises(ValueError):
        extractor.load_documents(tmp_path / "fake.pdf", pdf)
    (tmp_path / "empty.pdf").write_bytes(b"")
    with pytest.raises(ValueError):
        extractor.load_documents(pdf, tmp_path / "empty.pdf")
    with pytest.raises(TypeError):
        extractor.load_documents(123, pdf)


# ---- Functions 2-4: the three prompts ------------------------------------------------
def test_zero_shot_prompt_has_instructions_but_no_examples():
    p = extractor.build_zero_shot_prompt("4.1 Ensure a user exists")
    assert isinstance(p, str)
    assert "key data elements" in p and "4.1 Ensure a user exists" in p
    assert "Example 1" not in p
    with pytest.raises(ValueError):
        extractor.build_zero_shot_prompt("   ")


def test_few_shot_prompt_contains_examples():
    p = extractor.build_few_shot_prompt("4.1 Ensure a user exists")
    assert "Example 1" in p and "Example 2" in p
    assert p.rstrip().endswith('"""') and "4.1 Ensure a user exists" in p


def test_chain_of_thought_prompt_asks_for_steps():
    p = extractor.build_chain_of_thought_prompt("4.1 Ensure a user exists")
    assert "Think step by step" in p and "FINAL ANSWER" in p
    assert "4.1 Ensure a user exists" in p


# ---- Function 5: identify_kdes -------------------------------------------------------
def test_identify_kdes_returns_nested_dict_and_writes_yaml(tmp_path):
    import yaml

    pdf = make_pdf(tmp_path / "docker-cis-v0.pdf", BASE_LINES)
    doc, _ = extractor.load_documents(pdf, pdf)
    log = []
    kdes = extractor.identify_kdes(doc, FakeClient(), output_dir=tmp_path, log=log)

    names = {v["name"] for v in kdes.values()}
    assert names == {"container user", "base image", "packages"}
    assert kdes["element1"]["requirements"]  # a list of requirements per element
    assert len(log) == 3 * len(doc.requirements)  # 3 prompt types x 3 requirements

    saved = yaml.safe_load((tmp_path / "docker-cis-v0-kdes.yaml").read_text())
    assert saved == kdes
    for t in extractor.PROMPT_TYPES:
        assert (tmp_path / f"docker-cis-v0-{t}-kdes.yaml").exists()


def test_parse_llm_output_handles_chain_of_thought_and_bold():
    out = "REASONING: it is about users.\nFINAL ANSWER:\n**ELEMENT:** container user\nREQUIREMENTS:\n- a\n- b"
    assert extractor.parse_llm_output(out) == [("container user", ["a", "b"])]
    assert extractor.parse_llm_output("no structure here") == []


# ---- Function 6: dump_llm_outputs ----------------------------------------------------
def test_dump_llm_outputs_uses_required_format(tmp_path):
    log = [{"llm": extractor.LLM_NAME, "document": "d", "requirement": "4.1",
            "prompt": "PROMPT TEXT", "prompt_type": "few-shot", "output": "OUTPUT TEXT"}]
    path = extractor.dump_llm_outputs(log, tmp_path / "out.txt")
    text = open(path, encoding="utf-8").read()
    order = [text.index(h) for h in ("*LLM Name*", "*Prompt Used*", "*Prompt Type*", "*LLM Output*")]
    assert order == sorted(order)
    assert "google/gemma-3-1b-it" in text and "PROMPT TEXT" in text
    assert "few-shot" in text and "OUTPUT TEXT" in text
