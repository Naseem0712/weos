"""Validate supplemental quote files without importing or executing them."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile

MAX_FILE = 8 * 1024 * 1024
_MAX_XLSX_EXPANDED = 32 * 1024 * 1024
MAX_MEMBERS = 1000


def validated_quote_file(raw: bytes, filename: str) -> dict[str, str | int]:
    if not raw or len(raw) > MAX_FILE:
        raise ValueError("Upload one PDF or .xlsx file up to 8 MB.")
    name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .") or "Quote"
    ext = PurePosixPath(name).suffix.lower()
    if ext == ".pdf":
        if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
            raise ValueError("The uploaded file is not a valid PDF.")
        mime = "application/pdf"
    elif ext == ".xlsx":
        try:
            with ZipFile(BytesIO(raw)) as package:
                files = package.infolist()
                if (len(files) > MAX_MEMBERS or sum(x.file_size for x in files) > _MAX_XLSX_EXPANDED
                        or any(x.flag_bits & 1 for x in files)):
                    raise ValueError("This workbook is encrypted or too large to accept safely.")
                names = {x.filename for x in files}
                if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(names):
                    raise ValueError("The uploaded file is not an Excel .xlsx workbook.")
                if any(x.lower().startswith(("xl/externallinks/", "xl/embeddings/")) or "vba" in x.lower()
                       for x in names):
                    raise ValueError("Upload an .xlsx without macros, external links or embedded objects.")
        except BadZipFile as exc:
            raise ValueError("The uploaded file is not an Excel .xlsx workbook.") from exc
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raise ValueError("Only PDF and Excel .xlsx files are supported.")
    return {"filename": name[:100-len(ext)].removesuffix(ext)+ext, "contentType": mime,
            "size": len(raw), "sha256": sha256(raw).hexdigest()}
