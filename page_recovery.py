"""Read a bounded rendering of one skipped PDF page and find extra OCR text."""

import csv
import io
import os
import re
import subprocess
import tempfile
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image
from ingest import NO_WINDOW, find_tesseract, short_reason

RENDER_SCRIPT = Path(__file__).with_name("render_pdf_page.ps1")
MIN_CONFIDENCE = 70


class RecoveryError(RuntimeError):
    """The page could not be rendered or read in the retry."""


def _run(command, step, timeout):
    try:
        return subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True,
            creationflags=NO_WINDOW, timeout=timeout, check=True,
        ).stdout
    except subprocess.TimeoutExpired as error:
        raise RecoveryError(f"{step} timed out.") from error
    except (OSError, subprocess.CalledProcessError) as error:
        raise RecoveryError(f"{step} failed ({short_reason(error)}).") from error


def _words(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.findall(r"[^\W_]+", text)


def additional_lines(tsv, existing):
    """Return new lines and whether any candidate text was too uncertain to add."""
    lines = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        word = (row.get("text") or "").strip()
        if row.get("level") != "5" or not word:
            continue
        key = tuple(row.get(field) for field in ("page_num", "block_num", "par_num", "line_num"))
        try:
            score = float(row["conf"])
        except (TypeError, ValueError, KeyError):
            score = -1
        lines.setdefault(key, []).append((word, score))

    known = _words(existing)
    vocabulary = set(known)
    known_text = " " + " ".join(known) + " "
    fresh = []
    uncertain = not lines
    for line in lines.values():
        text = " ".join(word for word, _ in line)
        words = _words(text)
        if not words or " " + " ".join(words) + " " in known_text:
            continue
        if sum(score for _, score in line) / len(line) < MIN_CONFIDENCE:
            uncertain = True
            continue
        # Require a meaningful phrase when OCR and PDF text disagree. Isolated
        # character changes in otherwise matching text are often OCR mistakes.
        unfamiliar = {word for word in words if word not in vocabulary}
        if len(words) < 3 or len(unfamiliar) < 2:
            uncertain = True
            continue
        for offset, word in enumerate(known):
            if word != words[0]:
                continue
            if SequenceMatcher(None, words, known[offset:offset + len(words)], autojunk=False).ratio() >= 0.8:
                break
        else:
            fresh.append(text)
            known.extend(words)
            vocabulary.update(words)
            known_text += " ".join(words) + " "
    return "\n".join(fresh), uncertain


def recover_page(pdf, page, existing):
    """Return (additional text, uncertain) using only local Windows tools."""
    if os.name != "nt" or not RENDER_SCRIPT.is_file():
        raise RecoveryError("The Windows PDF renderer is unavailable.")
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        tesseract = find_tesseract()
    except SystemExit as error:
        raise RecoveryError(str(error)) from error

    with tempfile.TemporaryDirectory(prefix="spectre-page-") as work:
        image = Path(work) / "page.png"
        _run([str(powershell), "-NoProfile", "-NonInteractive", "-File", str(RENDER_SCRIPT),
              "-PdfPath", str(pdf), "-PageNumber", str(page), "-OutputPath", str(image)],
             "PDF rendering", 35)
        try:
            with Image.open(image) as preview:
                if preview.format != "PNG" or not (1 <= preview.width <= 1800 and 1 <= preview.height <= 2400):
                    raise RecoveryError("The rendered page exceeded the image bounds.")
                preview.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise RecoveryError("The rendered page was unreadable.") from error
        output = _run([tesseract, str(image), "stdout", "-l", "eng", "--psm", "3", "tsv"],
                      "Page OCR", 35)
    return additional_lines(output.decode("utf-8", errors="replace"), existing)
