"""Helpers for the tests: build a tiny text PDF and a fake LLM (no model download needed)."""

from pathlib import Path


def make_pdf(path, lines):
    """Writes a one-page PDF containing the given lines of text."""
    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    body = "BT /F1 9 Tf 40 760 Td 11 TL\n" + "\n".join(f"({esc(l)}) Tj T*" for l in lines) + "\nET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    Path(path).write_bytes(out.encode("latin-1"))
    return str(path)


BASE_LINES = [
    "CIS Docker Benchmark",
    "Table of Contents",
    "4.1 Ensure that a user for the container has been created (Automated) ........ 80",
    "4 Container Images and Build File Configuration",
    "4.1 Ensure that a user for the container has been created (Automated)",
    "Description: Create a non-root user for the container in the Dockerfile.",
    "4.2 Ensure that containers use only trusted base images (Manual)",
    "Description: Ensure that the container image is written from a trusted base image.",
    "4.3 Ensure that unnecessary packages are not installed in the container (Manual)",
    "Description: Containers should only have the packages they need.",
]
HEALTHCHECK_LINES = [
    "4.6 Ensure that HEALTHCHECK instructions have been added to container images (Automated)",
    "Description: Add a HEALTHCHECK instruction to your Docker container images.",
]


class FakeClient:
    """Stands in for GemmaClient. Looks only at the document part of the prompt."""

    def __init__(self, *args, **kwargs):
        self.calls = 0

    def generate(self, prompt):
        self.calls += 1
        text = prompt.rsplit("Document text:", 1)[-1]
        if "HEALTHCHECK" in text:
            return "ELEMENT: HEALTHCHECK instruction\nREQUIREMENTS:\n- Add a HEALTHCHECK instruction"
        if "trusted base" in text:
            return "ELEMENT: base image\nREQUIREMENTS:\n- Use only trusted base images"
        if "user for the container" in text:
            return "ELEMENT: container user\nREQUIREMENTS:\n- Create a non-root user\n- Add a USER instruction"
        return "ELEMENT: packages\nREQUIREMENTS:\n- Do not install unnecessary packages"

    __call__ = generate
