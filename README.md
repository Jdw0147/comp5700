# cisdiff: changes in CIS Docker Benchmarks -> Hadolint

## Team

| Name | Banner ID | University email |
|------|-----------|------------------|
|  David Wheeler | 904229635 | jdw0147@auburn.edu |

## LLM used in Task 1

**google/gemma-3-1b-it** (Gemma-3-1B, instruction tuned), run locally with Hugging Face `transformers`.
The model is gated: accept the license on https://huggingface.co/google/gemma-3-1b-it and log in with
`huggingface-cli login` (or set the `HF_TOKEN` environment variable) before the first run.

## What it does

1. **Extractor** (`cisdiff/extractor.py`): reads two CIS benchmark PDFs, splits them into numbered
   recommendations, and asks Gemma-3-1B (zero-shot, few-shot and chain-of-thought prompts, see `PROMPT.md`)
   for the key data elements (KDEs) of each. Writes `<document>-kdes.yaml` for each document and
   `llm-outputs.txt` with every prompt and answer.
2. **Comparator** (`cisdiff/comparator.py`): compares the two YAML files and writes
   `element-name-differences.txt` and `element-requirement-differences.txt` (`NAME,REQU` lines).
3. **Executor** (`cisdiff/executor.py`): maps the differences to [Hadolint rules](https://github.com/hadolint/hadolint#rules)
   (`hadolint-rules.txt`), runs Hadolint on a folder or zip of Dockerfiles, and writes
   `hadolint-results.csv` (`FilePath,DefaultSeverity,RULEID,COUNT`).

Results are written to `output/<doc1>__<doc2>/`.

## Setup

```
python -m venv comp5700-venv
comp5700-venv\Scripts\activate          # Linux/macOS: source comp5700-venv/bin/activate
pip install -r requirements.txt
```

Install Hadolint (https://github.com/hadolint/hadolint/releases) and make sure `hadolint` is on your PATH
(on Windows name the file `hadolint.exe`), or set the `HADOLINT_PATH` environment variable.

## Run

```
python main.py docker-cis-v0.pdf docker-cis-v1.pdf --dockerfiles dockerfiles.zip
python main.py docker-cis-v1.pdf docker-cis-v1.pdf --dockerfiles dockerfiles.zip --prompt-types few-shot
```

Or build the binary and run all five input combinations: `python install.py --pdf-dir <folder with the PDFs> --dockerfiles dockerfiles.zip`
(builds `dist/cisdiff/cisdiff` with PyInstaller).

LLM answers are cached in `output/.llm_cache`, so a run that was stopped continues where it stopped, and
repeated documents are not processed twice. To try things quickly you can limit the work with
`CISDIFF_SECTIONS=4` (only recommendations 4.x, the Dockerfile section) or `CISDIFF_MAX_REQUIREMENTS=20`.

## Tests

```
python -m pytest -v
```

The tests use a fake LLM and a fake Hadolint, so they run in seconds and need no model download.
They also run automatically on GitHub (`.github/workflows/tests.yml`) on every push and pull request.

## Status and known limitations

- **Dockerfile dataset not available:** I could not access `dockerfiles.zip` (the download link was
  locked), so the Hadolint scan and `hadolint-results.csv` were **not run on the real dataset**.
  The Task 3 code is covered by unit tests that use a mocked Hadolint (`tests/test_executor.py`), and it
  is written to work when `--dockerfiles dockerfiles.zip` is provided and Hadolint is installed.
- **Task 1 outputs:**
  (a) the YAML files and `llm-outputs.txt` in `output/` were produced by running Gemma-3-1B on our
  machine; or
- The Hadolint rule mapping below is keyword based and approximate.

## Hadolint rule mapping

Only CIS recommendations that relate to Dockerfiles (section 4) are mapped, using the key-value table
`RULE_MAP` in `cisdiff/executor.py`:

| CIS recommendation | Hadolint rules |
|--------------------|----------------|
| 4.1 user for the container | DL3002 |
| 4.2 trusted base images | DL3026 |
| 4.3 no unnecessary packages | DL3015 |
| 4.6 HEALTHCHECK | DL3057, DL3012 |
| 4.9 COPY instead of ADD | DL3020 |
