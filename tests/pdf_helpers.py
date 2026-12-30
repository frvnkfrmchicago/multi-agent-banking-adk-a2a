"""Helpers for building small PDF files without any external library.

``make_minimal_pdf`` writes a valid single-page PDF containing one line of
text. The GCS document loader is tested with such a file, so the real
``pypdf`` extraction path is exercised offline.
"""

from __future__ import annotations


def make_minimal_pdf(text: str) -> bytes:
  """Returns the bytes of a one-page PDF whose only text is ``text``."""
  escaped = (
      text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
  )
  stream = f"BT /F1 18 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
  objects = [
      b"<< /Type /Catalog /Pages 2 0 R >>",
      b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
      (
          b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
          b" /Resources << /Font << /F1 5 0 R >> >> >>"
      ),
      b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
      b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ]

  out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
  offsets = []
  for number, body in enumerate(objects, start=1):
    offsets.append(len(out))
    out += b"%d 0 obj\n" % number + body + b"\nendobj\n"

  xref_offset = len(out)
  out += b"xref\n0 %d\n" % (len(objects) + 1)
  out += b"0000000000 65535 f \n"
  for offset in offsets:
    out += b"%010d 00000 n \n" % offset
  out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
      len(objects) + 1,
      xref_offset,
  )
  return bytes(out)
