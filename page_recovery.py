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
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from ingest import NO_WINDOW, find_tesseract, short_reason

RENDER_SCRIPT = Path(__file__).with_name("render_pdf_page.ps1")
MIN_CONFIDENCE = 70
RECOVERY_VERSION = 2
MAX_JPEG_BYTES = 20 * 1024 * 1024
MAX_SOURCE_PIXELS = 64_000_000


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


def _ocr_lines(tsv):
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

    return list(lines.values())


def additional_lines(tsv, existing):
    """Return new lines and whether any candidate text was too uncertain to add."""
    lines = _ocr_lines(tsv)
    known = _words(existing)
    vocabulary = set(known)
    known_text = " " + " ".join(known) + " "
    fresh = []
    uncertain = not lines
    for line in lines:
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


def _read_tsv(tesseract, image, mode):
    return _run([tesseract, str(image), "stdout", "-l", "eng", "--psm", str(mode), "tsv"],
                "Page OCR", 35).decode("utf-8", errors="replace")


def _embedded_jpegs(pdf, page_number, image_numbers, folder):
    """Expose bounded JPEG images without asking pypdf to decode their pixels."""
    converted = []
    with pdf.open("rb") as file:
        page = PdfReader(file).pages[page_number - 1]
        keys = page.images.keys()
        for number in image_numbers:
            if not 1 <= number <= len(keys):
                continue
            key = keys[number - 1]
            objects = page["/Resources"]["/XObject"]
            for part in key if isinstance(key, tuple) else (key,):
                stream = objects[part]
                if stream.get("/Subtype") == "/Form":
                    objects = stream["/Resources"]["/XObject"]
            # A single DCT filter returns compressed JPEG bytes, not a full raster.
            if stream.get("/Filter") != "/DCTDecode":
                continue
            compressed = stream.get_data()
            if len(compressed) > MAX_JPEG_BYTES:
                continue
            try:
                with Image.open(io.BytesIO(compressed)) as image:
                    if image.format != "JPEG" or image.width * image.height > MAX_SOURCE_PIXELS:
                        continue
                    image.draft("RGB", (1400, 1400))
                    if image.width * image.height > 12_000_000:
                        continue
                    image.thumbnail((2300, 2300))
                    target = folder / f"embedded-{number}.png"
                    image.convert("RGB").save(target)
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
            converted.append(target)
    return converted


def corroborated_labels(sparse, dense, existing):
    """Keep short labels only if both segmentation passes read the same words."""
    known = _words(existing)
    known_text = " " + " ".join(known) + " "
    dense_lines = _ocr_lines(dense)
    dense_text = " " + " ".join(
        token for line in dense_lines for word, score in line if score >= 80
        for token in _words(word)
    ) + " "
    high_confidence_words = {token for line in dense_lines for word, score in line if score >= 90
                             for token in _words(word)}
    accepted = []
    for line in _ocr_lines(sparse):
        text = " ".join(word for word, _ in line)
        words = _words(text)
        if not words or sum(map(len, words)) < 5 or len(words) > 12 or not any(c.isalpha() for c in text):
            continue
        phrase = " " + " ".join(words) + " "
        if phrase in known_text or phrase not in dense_text or min(score for _, score in line) < 83:
            continue
        if len(words) == 1 and (min(score for _, score in line) < 90 or words[0] not in high_confidence_words):
            continue
        candidates = {offset - position for position, token in enumerate(words[:2])
                      for offset, word in enumerate(known) if word == token and offset >= position}
        if len(words) > 1 and any(SequenceMatcher(None, " ".join(words),
                               " ".join(known[offset:offset + len(words)]), autojunk=False).ratio() >= 0.9
               for offset in candidates):
            continue
        accepted.append(text)
        known_text += phrase
    return "\n".join(accepted)


def recover_page(pdf, page, existing, image_numbers=()):
    """Return (additional text, uncertain) using only local Windows tools."""
    if os.name != "nt" or not RENDER_SCRIPT.is_file():
        raise RecoveryError("The Windows PDF renderer is unavailable.")
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        tesseract = find_tesseract()
    except SystemExit as error:
        raise RecoveryError(str(error)) from error

    with tempfile.TemporaryDirectory(prefix="spectre-page-") as work:
        folder = Path(work)
        image = folder / "page.png"
        command = [str(powershell), "-NoProfile", "-NonInteractive", "-File", str(RENDER_SCRIPT),
                   "-PdfPath", str(pdf), "-PageNumber", str(page)]
        extra = []
        try:
            images = _embedded_jpegs(Path(pdf), page, image_numbers, folder) if image_numbers else []
        except (OSError, PyPdfError, ValueError, KeyError, TypeError, IndexError, RuntimeError):
            images = []
        for embedded in images:
            try:
                labels = corroborated_labels(_read_tsv(tesseract, embedded, 11),
                                              _read_tsv(tesseract, embedded, 6),
                                              existing + "\n" + "\n".join(extra))
            except RecoveryError:
                continue
            if labels:
                extra.append(labels)
        try:
            _run([*command, "-OutputPath", str(image)], "PDF rendering", 35)
        except RecoveryError:
            if extra:
                return "\n".join(extra), True
            raise
        try:
            with Image.open(image) as preview:
                if preview.format != "PNG" or not (1 <= preview.width <= 1800 and 1 <= preview.height <= 2400):
                    raise RecoveryError("The rendered page exceeded the image bounds.")
                preview.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise RecoveryError("The rendered page was unreadable.") from error
        try:
            output = _read_tsv(tesseract, image, 3)
        except RecoveryError:
            if extra:
                return "\n".join(extra), True
            raise
        text, uncertain = additional_lines(output, existing + "\n" + "\n".join(extra))
        if text:
            extra.append(text)
        if image_numbers and (uncertain or len(images) != len(image_numbers)):
            try:
                prefix = folder / "tile"
                _run([*command, "-OutputPath", str(prefix), "-Tiles"], "Tiled PDF rendering", 45)
                for tile in sorted(folder.glob("tile-*.png")):
                    labels = corroborated_labels(_read_tsv(tesseract, tile, 11),
                                                  _read_tsv(tesseract, tile, 6),
                                                  existing + "\n" + "\n".join(extra))
                    if labels:
                        extra.append(labels)
            except RecoveryError:
                uncertain = True
            # Crops can recover more labels, but do not prove every region is readable.
            uncertain = True
    return "\n".join(extra), uncertain
