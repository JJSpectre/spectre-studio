"""Read course notes, including OCR text from raster images embedded in PDFs."""

import os
import hashlib
import json
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, __version__ as PILLOW_VERSION
from pypdf import PdfReader, __version__ as PYPDF_VERSION

NOTES_DIR = Path(__file__).resolve().parent / "notes"
CHUNK_SIZE = 500
OVERLAP = 50
OCR_CACHE = NOTES_DIR.parent / ".ocr_cache"
# Change this when extract_image_text() changes, so old OCR results aren't reused.
OCR_SETTINGS = "ocr-v1-eng-psm3"
# Change this when the text parse_pdf() returns changes, so old saved PDFs aren't reused.
PDF_CACHE_VERSION = "pdf-v1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class OCRError(RuntimeError):
    pass


class UnreadablePDF(Exception):
    """A whole PDF that can't be opened, or whose page text can't be read."""


def short_reason(error):
    text = " ".join(str(getattr(error, "strerror", None) or error).split())
    return f"{type(error).__name__}: {text}"[:200] if text else type(error).__name__


def find_tesseract():
    executable = shutil.which("tesseract")
    if executable:
        return executable
    if os.name == "nt":
        for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            folder = os.environ.get(variable)
            if folder:
                candidate = Path(folder) / "Tesseract-OCR" / "tesseract.exe"
                if candidate.is_file():
                    return str(candidate)
    raise SystemExit(
        "Tesseract OCR was not found. Install it in the default location "
        "or make tesseract available on PATH before indexing PDF images."
    )


def ocr_state():
    """Whether OCR can run: ready, no-english, missing, or unavailable if it can't be checked."""
    try:
        tesseract = find_tesseract()
    except SystemExit:
        return "missing"
    try:
        result = subprocess.run([tesseract, "--list-langs"], stdin=subprocess.DEVNULL,
                                capture_output=True, creationflags=NO_WINDOW, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    if result.returncode != 0:
        return "unavailable"
    # Older versions list the languages on stderr.
    return "ready" if b"eng" in (result.stdout + b"\n" + result.stderr).split() else "no-english"


def extract_image_text(image, tesseract):
    """Convert a PDF image to a clean PNG and OCR it locally."""
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, "white")
        image = Image.alpha_composite(background, rgba)

    image = ImageOps.grayscale(image)
    scale = min(3, 1800 / image.width, 2600 / image.height)
    if scale != 1:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(size, Image.Resampling.LANCZOS)

    with BytesIO() as png:
        image.save(png, format="PNG")
        result = subprocess.run(
            [tesseract, "stdin", "stdout", "-l", "eng", "--psm", "3"],
            input=png.getvalue(),
            capture_output=True,
            creationflags=NO_WINDOW,
            timeout=90,
        )

    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Tesseract exited with code {result.returncode}: {detail}")
    return result.stdout.decode("utf-8", errors="replace").strip()


def write_cache(target, text):
    """Save a cache file in one step. If it can't be saved, it is just redone next time."""
    tmp = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(text)
        tmp.replace(target)
    except OSError:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def cached_image_text(image_file, tesseract, cache):
    executable = Path(tesseract).stat()
    key = hashlib.sha256()
    key.update(f"{OCR_SETTINGS}:{executable.st_size}:{executable.st_mtime_ns}:".encode())
    key.update(image_file.data)
    target = cache / (key.hexdigest() + ".txt")
    try:
        return target.read_text(encoding="utf-8")
    except OSError:
        pass
    text = extract_image_text(image_file.image, tesseract)
    write_cache(target, text)
    return text


def pdf_cache_file(data, cache):
    """Name the cache file after the PDF's bytes and every tool that affects the result."""
    try:
        executable = Path(find_tesseract()).stat()
        tesseract = f"{executable.st_size}:{executable.st_mtime_ns}"
    except (SystemExit, OSError):
        # Text-only PDFs don't need Tesseract. parse_pdf() reports it if a PDF does.
        tesseract = "none"
    key = hashlib.sha256()
    key.update(f"{PDF_CACHE_VERSION}:{OCR_SETTINGS}:pypdf-{PYPDF_VERSION}:"
               f"pillow-{PILLOW_VERSION}:{tesseract}:".encode())
    key.update(data)
    return cache / f"pdf-{key.hexdigest()}.json"


def load_pdf_cache(target):
    """Return extracted pages, images, raw skips and any page recovery outcomes."""
    try:
        saved = json.loads(target.read_text(encoding="utf-8"))
        pages = [(page, text) for page, text in saved["pages"]]
        image_texts = [(page, image, text) for page, image, text in saved["image_texts"]]
        # Files saved before images could be skipped have no list.
        skipped = [(page, image, reason) for page, image, reason in saved.get("skipped", [])]
        recovery = {item["page"]: item for item in saved.get("recovery", [])
                    if isinstance(item, dict) and type(item.get("page")) is int
                    and item.get("state") in ("added", "no-extra", "uncertain", "failed")}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for *numbers, text in pages + image_texts + skipped:
        if not isinstance(text, str) or not all(type(number) is int for number in numbers):
            return None
    return pages, image_texts, skipped, recovery


def recover_skips(path, pages, images, skipped, recovery, *, force, progress):
    """Try each skipped physical page once unless the user retries unresolved pages."""
    from page_recovery import RECOVERY_VERSION, RecoveryError, recover_page

    image_numbers = {}
    for page, number, _ in skipped:
        image_numbers.setdefault(page, set()).add(number)
    pending = sorted(page for page in image_numbers if
                     recovery.get(page, {}).get("version") != RECOVERY_VERSION
                     or (force and recovery[page]["state"] in ("uncertain", "failed")))
    if not pending:
        return False
    existing = dict(pages)
    extra = {page: text for page, number, text in images if number == -1}
    for page, _, text in images:
        if page in pending:
            existing[page] = existing.get(page, "") + "\n" + text
    for page in pending:
        if progress is not None:
            progress(f"Recovering {path.name} · PDF page {page}")
        try:
            text, uncertain = recover_page(path, page, existing.get(page, ""), sorted(image_numbers[page]))
        except RecoveryError as error:
            recovery[page] = {"page": page, "state": "failed", "detail": str(error),
                              "version": RECOVERY_VERSION}
            continue
        if text:
            extra[page] = "\n".join(filter(None, (extra.get(page), text)))
        state = "uncertain" if uncertain else "added" if page in extra else "no-extra"
        recovery[page] = {"page": page, "state": state, "added": page in extra,
                          "version": RECOVERY_VERSION}
    images[:] = [(page, number, text) for page, number, text in images if number != -1]
    images.extend((page, -1, text) for page, text in sorted(extra.items()))
    return True


def read_pdf(path, *, cache=OCR_CACHE, progress=None, track=None, prepared=None, recover=True, force=False):
    """Read or reuse a PDF, then recover skipped images through bounded page OCR."""
    from index_report import fingerprint, write_report

    try:
        fingerprint_before = fingerprint(path)
        if prepared is not None and prepared[0] == fingerprint_before:
            _, target, saved = prepared
        else:
            data = Path(path).read_bytes()
            target = pdf_cache_file(data, cache)
            saved = load_pdf_cache(target)
    except OSError as exc:
        raise UnreadablePDF(f"couldn't be opened ({short_reason(exc)})") from exc
    if saved is None:
        pages, images, skipped = parse_pdf(path, data, cache=cache, progress=progress, track=track)
        recovery = {}
    else:
        pages, images, skipped, recovery = saved
    recovered = recover and os.name == "nt" and bool(skipped) and recover_skips(
        path, pages, images, skipped, recovery, force=force, progress=progress)
    try:
        changed = fingerprint(path) != fingerprint_before
    except OSError:
        changed = True
    if changed:
        raise UnreadablePDF("changed while it was being indexed")
    if saved is None or recovered:
        data = {"pages": pages, "image_texts": images, "skipped": skipped,
                "recovery": list(recovery.values())}
        if recovered:
            target.parent.mkdir(parents=True, exist_ok=True)
            write_report(target, data)
        else:
            write_cache(target, json.dumps(data))
    unresolved = [item for item in skipped if recovery.get(item[0], {}).get("state") not in ("added", "no-extra")]
    return pages, images, unresolved, recovery


def parse_pdf(path, data, *, cache=OCR_CACHE, progress=None, track=None):
    """Keep original PDF text separate from OCR, with page numbers on OCR.

    An image that can't be decoded is listed in skipped as (page, image, reason) and keeps
    its number, so the other images' numbers don't move. Image 0 means all of the page's images.
    """
    try:
        reader = PdfReader(BytesIO(data))
        page_count = len(reader.pages)
    except MemoryError:
        raise
    except Exception as exc:
        raise UnreadablePDF(f"couldn't be opened ({short_reason(exc)})") from exc
    pages = []
    image_texts = []
    skipped = []
    tesseract = None

    for page_number in range(1, page_count + 1):
        if track is not None:
            track(page_number, page_count)
        try:
            page = reader.pages[page_number - 1]
            pages.append((page_number, page.extract_text() or ""))
        except MemoryError:
            raise
        except Exception as exc:
            raise UnreadablePDF(f"page {page_number}'s text couldn't be read ({short_reason(exc)})") from exc
        # pypdf and Pillow raise many kinds of errors for a bad image.
        try:
            images = page.images
            keys = images.keys()
        except MemoryError:
            raise
        except Exception as exc:
            skipped.append((page_number, 0, short_reason(exc)))
            continue
        for image_number, key in enumerate(keys, 1):
            try:
                image_file = images[key]
                image = image_file.image
                if image is None:
                    raise ValueError("pypdf couldn't decode the image")
            except MemoryError:
                raise
            except Exception as exc:
                skipped.append((page_number, image_number, short_reason(exc)))
                continue
            try:
                if min(image.size) < 24:
                    continue
                if tesseract is None:
                    tesseract = find_tesseract()
                if progress is not None:
                    progress(f"Reading {path.name} · page {page_number} of {page_count}")
                text = cached_image_text(image_file, tesseract, cache)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                raise OCRError(
                    f"OCR failed in {path.name}, PDF page {page_number}, "
                    f"image {image_number}: {exc}"
                ) from exc
            if text:
                image_texts.append((page_number, image_number, text))

    return pages, image_texts, skipped


def word_spans(count, size=CHUNK_SIZE, overlap=OVERLAP):
    """Yield the start and exclusive end of each overlapping chunk."""
    step = size - overlap
    for start in range(0, count, step):
        end = min(start + size, count)
        yield start, end
        if end == count:
            break


def chunk_words(text, size=CHUNK_SIZE, overlap=OVERLAP):
    words = text.split()
    return [" ".join(words[start:end])
            for start, end in word_spans(len(words), size, overlap)]


def chunk_pages(pages, size=CHUNK_SIZE, overlap=OVERLAP):
    """Return text chunks with the PDF pages of their first and last words."""
    words, word_pages = [], []
    for page_number, text in pages:
        page_words = text.split()
        words.extend(page_words)
        word_pages.extend([page_number] * len(page_words))
    return [(" ".join(words[start:end]), word_pages[start], word_pages[end - 1])
            for start, end in word_spans(len(words), size, overlap)]


def count_pages(data):
    """How many pages a PDF has, or 0 if it can't be opened. parse_pdf() reports that."""
    try:
        return len(PdfReader(BytesIO(data)).pages)
    except Exception:
        return 0


def check_pdfs(notes_dir, cache):
    """Each PDF's saved result, and the page count of each one that still has to be read."""
    saved, unread = {}, {}
    from index_report import fingerprint
    for path in sorted(notes_dir.glob("*/**/*")):
        if path.suffix.lower() == ".pdf" and path.is_file():
            try:
                before = fingerprint(path)
                data = path.read_bytes()
                target = pdf_cache_file(data, cache)
                cached = load_pdf_cache(target)
                if cached is not None and fingerprint(path) == before:
                    saved[path] = (before, target, cached)
            except OSError:
                data = b""
            if path not in saved:
                unread[path] = count_pages(data)
    return saved, unread


def load_chunks(notes_dir=NOTES_DIR, *, progress=None, track=None, on_skip=None,
                on_recovery=None, retry_path=None):
    """Read every course's notes. track gets each step and how far it is, for a progress bar.

    on_skip gets (source, page, image, reason) for each skipped image. Page 0 is a whole file.
    """
    all_chunks = []
    cache = notes_dir.parent / ".ocr_cache"
    saved, unread, done = {}, {}, 0
    if track is not None:
        track("counting")
        saved, unread = check_pdfs(notes_dir, cache)
    order, total = list(unread), sum(unread.values())
    for course_dir in sorted(notes_dir.iterdir()):
        if not course_dir.is_dir():
            continue
        course = course_dir.name

        for path in sorted(course_dir.rglob("*")):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            source = path.relative_to(notes_dir).as_posix()
            if ext == ".pdf":
                def on_page(page, pages, path=path, done=done):
                    if track is not None and path in unread:
                        track("reading", file=order.index(path) + 1, files=len(order), name=path.name,
                              page=page, pages=pages, done=min(done + page - 1, total), total=total)
                try:
                    pages, image_texts, skipped, recovery = read_pdf(
                        path, cache=cache, progress=progress, track=on_page, prepared=saved.pop(path, None),
                        # Recovery runs only on Documents' Retry for this file, never on Update index.
                        recover=source == retry_path, force=source == retry_path)
                except UnreadablePDF as exc:
                    if on_skip is not None:
                        on_skip(source, 0, 0, str(exc))
                    continue
                finally:
                    done += unread.get(path, 0)
                if recovery and on_recovery is not None:
                    on_recovery(source, list(recovery.values()))
                if on_skip is not None:
                    for page_number, image_number, reason in skipped:
                        on_skip(source, page_number, image_number, reason)
                text_chunks = chunk_pages(pages)
            elif ext in (".txt", ".md"):
                text = path.read_text(encoding="utf-8", errors="ignore")
                text_chunks = [(chunk, None, None) for chunk in chunk_words(text)]
                image_texts = []
            else:
                continue

            for i, (chunk, first, last) in enumerate(text_chunks):
                entry = {
                    "id": f"{source}#{i}",
                    "text": chunk,
                    "course": course,
                    "source": source,
                    "chunk_index": i,
                }
                if first is not None:
                    entry["page_start"], entry["page_end"] = first, last
                    if first == last:
                        entry["source"] = f"{source} (PDF page {first})"
                    else:
                        entry["source"] = f"{source} (PDF pages {first}–{last})"
                all_chunks.append(entry)

            for page_number, image_number, text in image_texts:
                for i, chunk in enumerate(chunk_words(text)):
                    all_chunks.append({
                        "id": f"{source}#ocr-p{page_number}-i{image_number}-{i}",
                        "text": (
                            "[Unverified OCR from a PDF image. Check the original "
                            "page for exact formulas and symbols.] " + chunk
                        ),
                        "course": course,
                        "source": f"{source} (PDF page {page_number}, OCR)",
                        "chunk_index": i,
                        "pdf_page": page_number,
                        "page_start": page_number,
                        "page_end": page_number,
                    })

    return all_chunks


if __name__ == "__main__":
    if not NOTES_DIR.is_dir():
        raise SystemExit(f"Create a notes folder next to ingest.py: {NOTES_DIR}")

    chunks = load_chunks()
    ocr_chunks = [chunk for chunk in chunks if "pdf_page" in chunk]
    print(f"Total chunks: {len(chunks)}")
    print(f"OCR chunks: {len(ocr_chunks)}")
    courses = {}
    for chunk in chunks:
        course = chunk["course"]
        courses[course] = courses.get(course, 0) + 1
    for course, count in courses.items():
        print(f"  {course}: {count} chunks")
    if ocr_chunks or chunks:
        first = (ocr_chunks or chunks)[0]
        print("\nSample source:", first["source"])
        print(first["text"][:300], "...")
