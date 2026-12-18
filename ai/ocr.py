"""License plate reading from an uploaded photo (part of the NEURAL NETWORKS direction).

Text is recognised by the Tesseract OCR engine (its recogniser is an LSTM neural network),
then our own post-processing fixes look-alike characters by position and validates the
Georgian plate format LL-DDD-LL (e.g. AB-123-CD).
Works best on a photo cropped to the plate. Needs the `tesseract` program installed;
without it the gate falls back to typing the plate.
"""
import io
import re
import shutil
import subprocess
import tempfile

PLATE = re.compile(r"^[A-Z]{2}\d{3}[A-Z]{2}$")
TO_DIGIT = str.maketrans("OQDIZSBG", "00012586")
TO_LETTER = str.maketrans("01258", "OIZSB")


class OCRUnavailable(Exception):
    pass


def normalize(text):
    """'ab 123 cd' → 'AB-123-CD'; other formats (foreign plates) are kept as upper-case letters/digits."""
    s = re.sub(r"[^A-Z0-9]", "", text.upper())
    return f"{s[:2]}-{s[2:5]}-{s[5:]}" if PLATE.match(s) else s


def fix_plate(raw):
    """Read LL-DDD-LL, fixing look-alike characters by position. Dash/space-separated groups are
    trusted first; otherwise any 7-character window of the text is tried."""
    up = raw.upper()
    grouped = ["".join(m) for m in re.findall(r"\b([A-Z0-9]{2})[-\s]([A-Z0-9]{3})[-\s]([A-Z0-9]{2})\b", up)]
    s = re.sub(r"[^A-Z0-9]", "", up)
    for w in grouped + [s[i:i + 7] for i in range(len(s) - 6)]:
        cand = w[:2].translate(TO_LETTER) + w[2:5].translate(TO_DIGIT) + w[5:].translate(TO_LETTER)
        if PLATE.match(cand):
            return normalize(cand)
    return None


def _prepare(image_bytes):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return image_bytes  # shortcut: no Pillow → send the photo as-is, OCR is less reliable
    img = ImageOps.autocontrast(ImageOps.grayscale(Image.open(io.BytesIO(image_bytes))))
    if img.width < 1000:
        img = img.resize((img.width * 2, img.height * 2))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _language():
    """'eng' if installed, else any other installed pack: plates only use A-Z and 0-9."""
    if not shutil.which("tesseract"):
        return None
    out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10).stdout.splitlines()
    langs = [x.strip() for x in out[1:] if x.strip() not in ("", "osd")]  # first line is a header; osd is not a recogniser
    return "eng" if "eng" in langs else (langs[0] if langs else None)


def read_plate(image_bytes):
    lang = _language()
    if not lang:
        raise OCRUnavailable()
    raw = ""
    for data in (image_bytes, _prepare(image_bytes)):  # the photo as-is first, then enhanced
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            for psm in ("7", "6", "11"):  # single line, block, sparse text
                raw = subprocess.run(["tesseract", f.name, "stdout", "-l", lang, "--psm", psm, "-c",
                                      "tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"],
                                     capture_output=True, text=True, timeout=20).stdout
                plate = fix_plate(raw)
                if plate:
                    return plate, raw.strip()
    return None, raw.strip()
