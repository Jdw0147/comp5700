"""
Task 1: Extractor

The six required functions:
  1. load_documents()                  input validation + reading the two PDFs
  2. build_zero_shot_prompt()
  3. build_few_shot_prompt()
  4. build_chain_of_thought_prompt()
  5. identify_kdes()                   asks Gemma-3-1B for the key data elements (KDEs)
  6. dump_llm_outputs()                writes every prompt and answer to a TEXT file

Each requirement (recommendation) of a document is sent to the LLM on its own. Answers
are cached on disk, so (a) an unchanged requirement gets exactly the same answer in
every document version, and (b) a run that was stopped can be started again and
continues where it stopped.

Optional environment variables to make test runs faster:
  CISDIFF_SECTIONS=4                only requirements whose number starts with 4.
  CISDIFF_MAX_REQUIREMENTS=20       only the first 20 requirements of each document
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence

import yaml

LLM_NAME = "google/gemma-3-1b-it"
PROMPT_TYPES = ("zero-shot", "few-shot", "chain-of-thought")
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_REQUIREMENT_CHARS = 1200

# ---------------------------------------------------------------------------
# Prompt templates ({DOCUMENT_TEXT} is replaced by one requirement of the document).
# PROMPT.md is generated from these strings, so it always matches the code.
# ---------------------------------------------------------------------------
TASK_DESCRIPTION = (
    "You are a security analyst reading part of a security requirements document "
    "(a CIS Docker Benchmark).\n"
    "Task: identify the key data elements (KDEs) in the text. A key data element is a "
    "security-relevant item, setting, component or artifact that the requirements are "
    "about, for example \"container user\", \"base image\" or \"HEALTHCHECK instruction\". "
    "For each key data element, list the requirements in the text that apply to it. "
    "One key data element can have several requirements."
)

OUTPUT_FORMAT = (
    "Use exactly this format and nothing else:\n"
    "ELEMENT: <name of the key data element>\n"
    "REQUIREMENTS:\n"
    "- <requirement 1>\n"
    "- <requirement 2>"
)

ZERO_SHOT_TEMPLATE = (
    TASK_DESCRIPTION + "\n\n" + OUTPUT_FORMAT + "\n\n"
    "Document text:\n\"\"\"\n{DOCUMENT_TEXT}\n\"\"\"\n"
)

FEW_SHOT_EXAMPLES = (
    "Example 1\n"
    "Document text:\n\"\"\"\n"
    "4.1 Ensure that a user for the container has been created. Containers should run "
    "as a non-root user. Add a USER instruction to the Dockerfile.\n"
    "\"\"\"\n"
    "ELEMENT: container user\n"
    "REQUIREMENTS:\n"
    "- Create a user for the container\n"
    "- Run the container as a non-root user\n"
    "- Add a USER instruction to the Dockerfile\n"
    "\n"
    "Example 2\n"
    "Document text:\n\"\"\"\n"
    "4.6 Ensure that HEALTHCHECK instructions have been added to container images. "
    "4.9 Ensure that COPY is used instead of ADD in Dockerfiles.\n"
    "\"\"\"\n"
    "ELEMENT: HEALTHCHECK instruction\n"
    "REQUIREMENTS:\n"
    "- Add a HEALTHCHECK instruction to container images\n"
    "ELEMENT: COPY and ADD instructions\n"
    "REQUIREMENTS:\n"
    "- Use COPY instead of ADD in Dockerfiles\n"
)

FEW_SHOT_TEMPLATE = (
    TASK_DESCRIPTION + "\n\n" + OUTPUT_FORMAT + "\n\n"
    "Here are two examples of the expected input and output.\n\n"
    + FEW_SHOT_EXAMPLES + "\n"
    "Now do the same for this document text.\n"
    "Document text:\n\"\"\"\n{DOCUMENT_TEXT}\n\"\"\"\n"
)

CHAIN_OF_THOUGHT_TEMPLATE = (
    TASK_DESCRIPTION + "\n\n"
    "Think step by step:\n"
    "Step 1: Read the text and find each requirement or recommendation.\n"
    "Step 2: For each requirement, decide what security-relevant item it is about.\n"
    "Step 3: Group requirements that are about the same item under one key data element.\n"
    "Step 4: Give each key data element a short name.\n\n"
    "First write your short reasoning after the word REASONING:. "
    "Then write FINAL ANSWER: followed by the result in this format:\n"
    "ELEMENT: <name of the key data element>\n"
    "REQUIREMENTS:\n"
    "- <requirement 1>\n"
    "- <requirement 2>\n\n"
    "Document text:\n\"\"\"\n{DOCUMENT_TEXT}\n\"\"\"\n"
)


# ---------------------------------------------------------------------------
# 1. Input validation and reading the documents
# ---------------------------------------------------------------------------
class Requirement(NamedTuple):
    number: str
    text: str


@dataclass
class Document:
    name: str                      # file name without .pdf, e.g. docker-cis-v0
    path: str
    text: str
    requirements: List[Requirement] = field(default_factory=list)


_HEADING = re.compile(r"^(\d+(?:\.\d+){1,3})\s+([A-Z].{8,})$")
_TOC_LINE = re.compile(r"(\.\s?){4,}|\.{2,}\s*\d+\s*$")


def _read_pdf_text(path: str) -> str:
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError(f"Path must be a string or path, got {type(path).__name__}")
    path = os.fspath(path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Input file not found: {path}")
    if not os.path.isfile(path):
        raise ValueError(f"Input is not a file: {path}")
    if not path.lower().endswith(".pdf"):
        raise ValueError(f"Input must be a .pdf file: {path}")
    size = os.path.getsize(path)
    if size == 0:
        raise ValueError(f"Input file is empty: {path}")
    if size > MAX_PDF_BYTES:
        raise ValueError(f"Input file is larger than {MAX_PDF_BYTES // (1024 * 1024)} MB: {path}")
    with open(path, "rb") as f:
        if f.read(5) != b"%PDF-":
            raise ValueError(f"File does not look like a PDF (bad header): {path}")

    from pypdf import PdfReader

    try:
        reader = PdfReader(path)
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as e:  # damaged or encrypted PDF
        raise ValueError(f"Could not read PDF {path}: {e}") from e
    text = "\n".join(pages).replace("\x00", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ValueError(f"No text could be extracted from: {path}")
    return text


def parse_requirements(text: str) -> List[Requirement]:
    """Splits a CIS benchmark into its numbered recommendations (4.1, 4.2, ...).

    Table-of-contents lines are skipped. If a number appears several times (summary
    table at the end), the longest block is kept because it is the real recommendation.
    If no numbered recommendations are found, the text is split into plain chunks.
    """
    lines = text.splitlines()
    marks = []
    for i, line in enumerate(lines):
        s = line.strip()
        m = _HEADING.match(s)
        if m and not _TOC_LINE.search(s):
            marks.append((i, m.group(1)))

    best: Dict[str, tuple] = {}
    for k, (i, number) in enumerate(marks):
        end = marks[k + 1][0] if k + 1 < len(marks) else len(lines)
        body = re.sub(r"[ \t]+", " ", "\n".join(lines[i:end]).strip())
        if number not in best or len(body) > len(best[number][1]):
            best[number] = (i, body)

    if len(best) >= 3:
        ordered = sorted(best.items(), key=lambda kv: kv[1][0])
        return [Requirement(num, body[:MAX_REQUIREMENT_CHARS]) for num, (_, body) in ordered]

    # Fallback for documents without numbered recommendations
    chunks, current, size = [], [], 0
    for line in lines:
        if current and size + len(line) > 3000:
            chunks.append("\n".join(current).strip())
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        chunks.append("\n".join(current).strip())
    return [Requirement(f"chunk-{n}", c) for n, c in enumerate(chunks, 1) if c]


def load_documents(pdf_path_1: str, pdf_path_2: str) -> tuple:
    """(Function 1) Validates the two input PDFs and reads them.

    Checks: the path is a string/path, the file exists, it is a non-empty .pdf file under
    100 MB, it starts with the PDF header and has extractable text. The two paths may be
    the same file. Returns (Document, Document). Raises FileNotFoundError, TypeError or
    ValueError for bad input.
    """
    docs = []
    for path in (pdf_path_1, pdf_path_2):
        text = _read_pdf_text(path)
        name = Path(os.fspath(path)).stem
        docs.append(Document(name=name, path=os.fspath(path), text=text,
                             requirements=parse_requirements(text)))
    return docs[0], docs[1]


# ---------------------------------------------------------------------------
# 2-4. Prompt builders
# ---------------------------------------------------------------------------
def _check_text(document_text: str) -> str:
    if not isinstance(document_text, str) or not document_text.strip():
        raise ValueError("document_text must be a non-empty string")
    return document_text


def build_zero_shot_prompt(document_text: str) -> str:
    """(Function 2) Zero-shot prompt: instructions only, no examples."""
    return ZERO_SHOT_TEMPLATE.replace("{DOCUMENT_TEXT}", _check_text(document_text))


def build_few_shot_prompt(document_text: str) -> str:
    """(Function 3) Few-shot prompt: instructions plus two worked examples."""
    return FEW_SHOT_TEMPLATE.replace("{DOCUMENT_TEXT}", _check_text(document_text))


def build_chain_of_thought_prompt(document_text: str) -> str:
    """(Function 4) Chain-of-thought prompt: asks for step-by-step reasoning first."""
    return CHAIN_OF_THOUGHT_TEMPLATE.replace("{DOCUMENT_TEXT}", _check_text(document_text))


PROMPT_BUILDERS: Dict[str, Callable[[str], str]] = {
    "zero-shot": build_zero_shot_prompt,
    "few-shot": build_few_shot_prompt,
    "chain-of-thought": build_chain_of_thought_prompt,
}


# ---------------------------------------------------------------------------
# The LLM: Gemma-3-1B (loaded only when first used)
# ---------------------------------------------------------------------------
class GemmaClient:
    """Calls google/gemma-3-1b-it. Answers are cached in cache_dir (if given).

    The model is gated on Hugging Face: accept the license on the model page and log in
    (huggingface-cli login) or set the HF_TOKEN environment variable first.
    """

    def __init__(self, model_name: str = LLM_NAME, max_new_tokens: int = 256,
                 cache_dir: Optional[os.PathLike] = None):
        self.model_name = model_name
        self.max_new_tokens = max_new_tokens
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._tokenizer = None
        self._model = None
        self.calls = 0
        self.cache_hits = 0

    def _cache_file(self, prompt: str) -> Optional[Path]:
        if not self.cache_dir:
            return None
        key = hashlib.sha256(f"{self.model_name}|{self.max_new_tokens}|{prompt}".encode()).hexdigest()
        return self.cache_dir / f"{key}.json"

    def _load(self) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
        use_cuda = torch.cuda.is_available()
        dtype = torch.bfloat16 if use_cuda else torch.float32
        try:
            model = AutoModelForCausalLM.from_pretrained(self.model_name, dtype=dtype)
        except TypeError:  # older transformers call it torch_dtype
            model = AutoModelForCausalLM.from_pretrained(self.model_name, torch_dtype=dtype)
        self._model = model.to("cuda" if use_cuda else "cpu").eval()

    def generate(self, prompt: str) -> str:
        self.calls += 1
        cache_file = self._cache_file(prompt)
        if cache_file and cache_file.exists():
            self.cache_hits += 1
            return json.loads(cache_file.read_text(encoding="utf-8"))["output"]

        import torch

        if self._model is None:
            self._load()
        inputs = self._tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}], add_generation_prompt=True,
            tokenize=True, return_dict=True, return_tensors="pt",
        ).to(self._model.device)
        with torch.no_grad():
            out = self._model.generate(**inputs, max_new_tokens=self.max_new_tokens, do_sample=False)
        text = self._tokenizer.decode(out[0][inputs["input_ids"].shape[-1]:],
                                      skip_special_tokens=True).strip()
        if cache_file:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"output": text}), encoding="utf-8")
        return text

    __call__ = generate


# ---------------------------------------------------------------------------
# Reading the LLM answer
# ---------------------------------------------------------------------------
def parse_llm_output(output: str) -> List[tuple]:
    """Turns 'ELEMENT: ... REQUIREMENTS: - ...' text into [(name, [requirements])].

    For chain-of-thought answers only the text after 'FINAL ANSWER:' is read. Lines that
    do not follow the format are ignored.
    """
    if not output:
        return []
    parts = re.split(r"final answer\s*:", output, flags=re.I)
    text = parts[-1] if len(parts) > 1 else output

    results: List[tuple] = []
    name: Optional[str] = None
    reqs: List[str] = []
    for raw in text.splitlines():
        line = raw.strip().replace("**", "").replace("`", "")
        if not line:
            continue
        m = re.match(r"^ELEMENT\s*:\s*(.+)$", line, flags=re.I)
        if m:
            if name:
                results.append((name, reqs))
            name, reqs = m.group(1).strip(), []
            continue
        m = re.match(r"^REQUIREMENTS?\s*:\s*(.*)$", line, flags=re.I)
        if m:
            if m.group(1).strip() and name:
                reqs.append(m.group(1).strip()[:300])
            continue
        m = re.match(r"^(?:[-*•]|\d+[.)])\s+(.+)$", line)
        if m and name:
            reqs.append(m.group(1).strip()[:300])
    if name:
        results.append((name, reqs))
    return results


def _merge(target: Dict[str, dict], parsed: List[tuple]) -> None:
    for name, reqs in parsed:
        key = re.sub(r"\s+", " ", name).strip().lower()
        if not key:
            continue
        entry = target.setdefault(key, {"name": name.strip(), "requirements": []})
        for r in reqs:
            if r and r not in entry["requirements"]:
                entry["requirements"].append(r)


def _numbered(merged: Dict[str, dict]) -> Dict[str, dict]:
    return {f"element{n}": entry for n, entry in enumerate(merged.values(), 1)}


def save_kdes_yaml(kdes: Dict[str, dict], path: os.PathLike) -> str:
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(kdes, f, sort_keys=False, allow_unicode=True, width=1000)
    return str(path)


def _selected_requirements(doc: Document) -> List[Requirement]:
    reqs = list(doc.requirements)
    sections = [s.strip() for s in os.environ.get("CISDIFF_SECTIONS", "").split(",") if s.strip()]
    if sections:
        reqs = [r for r in reqs if any(r.number == s or r.number.startswith(s + ".") for s in sections)]
    limit = os.environ.get("CISDIFF_MAX_REQUIREMENTS", "").strip()
    if limit.isdigit() and int(limit) > 0:
        reqs = reqs[:int(limit)]
    return reqs


# ---------------------------------------------------------------------------
# 5. Identify the key data elements
# ---------------------------------------------------------------------------
def identify_kdes(
    doc: Document,
    client,
    prompt_types: Sequence[str] = PROMPT_TYPES,
    output_dir: os.PathLike = ".",
    log: Optional[List[dict]] = None,
) -> Dict[str, dict]:
    """(Function 5) Finds the key data elements (KDEs) of one document with the LLM.

    For every prompt type and every requirement of the document, the matching prompt is
    built and sent to the LLM (client.generate). The answers are merged into a nested
    dictionary and saved as YAML in output_dir:
        <doc.name>-<prompt type>-kdes.yaml   one file per prompt type
        <doc.name>-kdes.yaml                 all prompt types combined (used by Task 2)
    Every LLM call is appended to `log` for dump_llm_outputs().

    The result looks like:
        {"element1": {"name": "container user", "requirements": ["req1", "req2"]}, ...}
    """
    for p in prompt_types:
        if p not in PROMPT_BUILDERS:
            raise ValueError(f"Unknown prompt type {p!r}; use one of {PROMPT_TYPES}")
    if log is None:
        log = []
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    requirements = _selected_requirements(doc)
    combined: Dict[str, dict] = {}
    for prompt_type in prompt_types:
        builder = PROMPT_BUILDERS[prompt_type]
        per_type: Dict[str, dict] = {}
        for i, req in enumerate(requirements, 1):
            prompt = builder(req.text)
            output = client.generate(prompt)
            log.append({"llm": LLM_NAME, "document": doc.name, "requirement": req.number,
                        "prompt": prompt, "prompt_type": prompt_type, "output": output})
            parsed = parse_llm_output(output)
            _merge(per_type, parsed)
            _merge(combined, parsed)
            if i % 10 == 0 or i == len(requirements):
                print(f"    [{doc.name}] {prompt_type}: {i}/{len(requirements)} requirements",
                      flush=True)
        save_kdes_yaml(_numbered(per_type), out_dir / f"{doc.name}-{prompt_type}-kdes.yaml")

    kdes = _numbered(combined)
    save_kdes_yaml(kdes, out_dir / f"{doc.name}-kdes.yaml")
    return kdes


# ---------------------------------------------------------------------------
# 6. Collect all LLM outputs in a TEXT file
# ---------------------------------------------------------------------------
def dump_llm_outputs(log: List[dict], path: os.PathLike) -> str:
    """(Function 6) Writes every LLM call to a TEXT file in this format:

        *LLM Name*
        ...
        *Prompt Used*
        ...
        *Prompt Type*
        ...
        *LLM Output*
        ...
    """
    with open(path, "w", encoding="utf-8") as f:
        for r in log:
            f.write(f"=== {r['document']} / requirement {r['requirement']} ===\n")
            f.write(f"*LLM Name*\n{r['llm']}\n\n")
            f.write(f"*Prompt Used*\n{r['prompt']}\n\n")
            f.write(f"*Prompt Type*\n{r['prompt_type']}\n\n")
            f.write(f"*LLM Output*\n{r['output']}\n\n")
    return str(path)


def write_prompt_md(path: str = "PROMPT.md") -> str:
    """Generates PROMPT.md (zero-shot, few-shot, chain-of-thought) from the templates."""
    parts = [
        "# Prompts\n",
        "These are the prompts used with `google/gemma-3-1b-it`. "
        "`{DOCUMENT_TEXT}` is replaced with one requirement (recommendation) of the document.\n",
        "## zero-shot\n\n```text\n" + ZERO_SHOT_TEMPLATE + "```\n",
        "## few-shot\n\n```text\n" + FEW_SHOT_TEMPLATE + "```\n",
        "## chain-of-thought\n\n```text\n" + CHAIN_OF_THOUGHT_TEMPLATE + "```\n",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    return path
