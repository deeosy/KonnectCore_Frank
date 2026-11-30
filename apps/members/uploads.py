"""Validation and storage-size normalisation for member images."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile

ALLOWED_IMAGE_FORMATS = {
    "JPEG": {".jpg", ".jpeg"},
    "PNG": {".png"},
    "WEBP": {".webp"},
}
ALLOWED_CONTENT_TYPES = {
    "image/jpeg", "image/png", "image/webp",
}

# A large phone photo is accepted for processing, but only a compact copy is
# stored. The browser applies the same limits so the upload itself is smaller.
MAX_SOURCE_IMAGE_BYTES = 20 * 1024 * 1024
MAX_STORED_IMAGE_BYTES = 5 * 1024 * 1024
TARGET_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_EDGE = 1600


def max_id_image_bytes() -> int:
    return int(getattr(settings, "MAX_ID_IMAGE_BYTES", 5 * 1024 * 1024))


def _size_message(limit: int) -> str:
    return f"{limit // (1024 * 1024)} MB or smaller"


def validate_id_image(uploaded, label: str, max_bytes: int | None = None):
    """Check size, declared type, extension and actual image content.

    Pillow verifies the file bytes, so an executable renamed to ``.png`` is
    rejected. The uploaded stream is rewound for Django's ImageField after
    verification. ``max_bytes`` lets the resizing helper accept a larger source
    while still enforcing the normal stored-file limit everywhere else.
    """
    if uploaded is None:
        return uploaded
    limit = max_bytes if max_bytes is not None else max_id_image_bytes()
    size = getattr(uploaded, "size", 0) or 0
    if size > limit:
        raise ValidationError(f"{label} image must be {_size_message(limit)}.")

    suffix = Path(uploaded.name or "").suffix.lower()
    allowed_suffixes = {item for suffixes in ALLOWED_IMAGE_FORMATS.values() for item in suffixes}
    if suffix not in allowed_suffixes:
        raise ValidationError(f"Upload a JPEG, PNG or WebP image for the {label.lower()} image.")

    content_type = (getattr(uploaded, "content_type", "") or "").lower()
    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError(f"Upload a JPEG, PNG or WebP image for the {label.lower()} image.")

    try:
        from PIL import Image

        uploaded.seek(0)
        with Image.open(uploaded) as image:
            image_format = image.format
            image.verify()
    except Exception as exc:
        raise ValidationError(f"The {label.lower()} image is not a valid image file.") from exc

    if image_format not in ALLOWED_IMAGE_FORMATS or suffix not in ALLOWED_IMAGE_FORMATS[image_format]:
        raise ValidationError(f"Upload a JPEG, PNG or WebP image for the {label.lower()} image.")
    uploaded.seek(0)
    return uploaded


def prepare_member_image(uploaded, label: str):
    """Return a validated image reduced to a practical storage size.

    Oversized dimensions or files above the target size are re-encoded as a
    progressive JPEG with a white background. Small PNG/WebP uploads are kept
    unchanged, so existing workflows and transparency are preserved.
    """
    if uploaded is None:
        return uploaded
    uploaded = validate_id_image(uploaded, label, max_bytes=MAX_SOURCE_IMAGE_BYTES)

    try:
        from PIL import Image, ImageOps
    except ImportError:
        return uploaded

    uploaded.seek(0)
    with Image.open(uploaded) as opened:
        image = ImageOps.exif_transpose(opened)
        image.load()
        width, height = image.size

    needs_resize = max(width, height) > MAX_IMAGE_EDGE or uploaded.size > TARGET_IMAGE_BYTES
    if not needs_resize:
        uploaded.seek(0)
        return uploaded

    scale = min(1.0, MAX_IMAGE_EDGE / max(width, height))
    data = b""
    for attempt in range(8):
        target = (max(1, round(width * scale)), max(1, round(height * scale)))
        resized = image.copy()
        resized.thumbnail(target, Image.Resampling.LANCZOS)
        if resized.mode not in ("RGB", "L"):
            background = Image.new("RGB", resized.size, "white")
            if resized.mode in ("RGBA", "LA"):
                background.paste(resized, mask=resized.getchannel("A"))
            else:
                background.paste(resized.convert("RGB"))
            resized = background
        else:
            resized = resized.convert("RGB")

        buffer = BytesIO()
        resized.save(
            buffer, format="JPEG",
            quality=max(45, 85 - attempt * 6),
            optimize=True, progressive=True,
        )
        data = buffer.getvalue()
        if len(data) <= TARGET_IMAGE_BYTES:
            break
        scale *= 0.82

    if len(data) > MAX_STORED_IMAGE_BYTES:
        raise ValidationError(f"The {label.lower()} image could not be reduced below 5 MB.")

    stem = Path(uploaded.name or "image").stem or "image"
    return SimpleUploadedFile(f"{stem}.jpg", data, content_type="image/jpeg")


def validate_document_file(uploaded):
    """Validate attached documents by extension and real file signature."""
    max_bytes = 10 * 1024 * 1024
    if (getattr(uploaded, "size", 0) or 0) > max_bytes:
        raise ValidationError("Document must be 10 MB or smaller.")

    suffix = Path(uploaded.name or "").suffix.lower()
    allowed_suffixes = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
    if suffix not in allowed_suffixes:
        raise ValidationError("Upload a PDF or image file.")

    uploaded.seek(0)
    head = uploaded.read(5)
    uploaded.seek(0)
    if suffix == ".pdf":
        if not head.startswith(b"%PDF-"):
            raise ValidationError("The PDF file is not a valid PDF document.")
        return uploaded
    return validate_id_image(uploaded, "Document")
