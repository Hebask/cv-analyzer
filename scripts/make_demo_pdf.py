from __future__ import annotations

import argparse
from pathlib import Path

LINES = (
    "Fictional CV - Demo Candidate",
    "",
    "Backend developer building Python services and data pipelines.",
    "",
    "PROJECTS",
    "Built a small library catalog API with HTTP validation and SQLite.",
    "Wrote regression tests for search, indexing, and missing records.",
    "Documented local installation and release checks for contributors.",
    "",
    "SKILLS",
    "Python, SQL, HTTP APIs, automated testing, Docker, and Git.",
    "",
    "This document is fictional. It exists only to exercise PDF extraction.",
)


def make_pdf() -> bytes:
    content = ["BT", "/F1 14 Tf", "23 TL", "54 738 Td"]
    for index, line in enumerate(LINES):
        if index:
            content.append("T*")
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content.append(f"({escaped}) Tj")
    content.append("ET")
    stream = ("\n".join(content) + "\n").encode("ascii")
    stream_header = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        stream_header + stream + b"endstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a fictional native-text CV PDF.")
    parser.add_argument("output", type=Path, help="path to write the PDF")
    args = parser.parse_args()

    try:
        with args.output.open("xb") as output:
            output.write(make_pdf())
    except FileExistsError:
        parser.error(f"output already exists: {args.output}")


if __name__ == "__main__":
    main()
