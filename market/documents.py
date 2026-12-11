"""Private storage for verification documents.

A document is written to a directory outside the web root and outside
MEDIA_ROOT. It has no public URL: the storage refuses to build one, and the only
way to read a file is the staff-only download endpoint, which streams it through
Django.

What this design does NOT protect against is written down in the README: backups,
a copy the admin downloads, and whatever the storage provider keeps.
"""

import os
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.utils import timezone

#: what a seller or a rider may upload
ALLOWED_CONTENT_TYPES = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MAX_BYTES = 5 * 1024 * 1024


class PrivateDocumentStorage(FileSystemStorage):
    """Filesystem storage with no URL and a location read from settings each time.

    `location` is a plain property rather than FileSystemStorage's cached one so
    a test (or a deployment) can point the setting somewhere else without
    rebuilding the storage object.
    """

    @property
    def location(self):
        return os.path.abspath(str(settings.VERIFICATION_DOCS_ROOT))

    @property
    def base_location(self):
        return self.location

    def url(self, name):
        raise ValueError("Verification documents have no public URL.")

    def path(self, name):
        root = Path(self.location).resolve()
        target = (root / name).resolve()
        if root not in target.parents and target != root:
            raise ValueError("Refusing a path outside the document root.")
        return str(target)


private_document_storage = PrivateDocumentStorage()


def document_upload_path(instance, filename: str) -> str:
    """`verification/<account id>/<random>.<ext>` - never the seller's filename."""
    suffix = Path(filename).suffix.lower()
    if suffix not in set(ALLOWED_CONTENT_TYPES.values()):
        suffix = ".bin"
    return f"verification/{instance.user_id}/{uuid.uuid4().hex}{suffix}"


def validate_document(file_obj) -> None:
    """PDF or image, and not bigger than the limit."""
    content_type = getattr(file_obj, "content_type", "") or ""
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError(
            {
                "file": "الملف لازم يكون PDF أو صورة (JPG/PNG/WEBP).",
            }
        )
    size = getattr(file_obj, "size", 0) or 0
    limit = getattr(settings, "VERIFICATION_DOCUMENT_MAX_BYTES", MAX_BYTES)
    if size <= 0:
        raise ValidationError({"file": "الملف فاضي."})
    if size > limit:
        raise ValidationError(
            {"file": f"حجم الملف أكبر من {limit // (1024 * 1024)} ميجا."}
        )


def delete_document_file(document, save: bool = True) -> bool:
    """Remove the bytes from disk and leave the row. Idempotent.

    Returns True when this call actually removed a file.
    """
    if not document.file:
        return False
    removed = False
    try:
        document.file.delete(save=False)
        removed = True
    except FileNotFoundError:
        removed = False
    document.file = ""
    document.purged_at = timezone.now()
    if save:
        document.save(update_fields=["file", "purged_at", "updated_at"])
    return removed


class RiderPhotoStorage(PrivateDocumentStorage):
    """The rider's photo: private on disk, served only to the right people."""

    @property
    def location(self):
        return os.path.abspath(str(settings.RIDER_PHOTOS_ROOT))


rider_photo_storage = RiderPhotoStorage()


def rider_photo_path(instance, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in set(ALLOWED_CONTENT_TYPES.values()):
        suffix = ".jpg"
    return f"riders/{instance.user_id}/{uuid.uuid4().hex}{suffix}"


def validate_rider_photo(file_obj) -> None:
    content_type = getattr(file_obj, "content_type", "") or ""
    if not content_type.startswith("image/"):
        raise ValidationError({"photo": "الصورة لازم تكون صورة (JPG/PNG/WEBP)."})
    size = getattr(file_obj, "size", 0) or 0
    limit = getattr(settings, "RIDER_PHOTO_MAX_BYTES", MAX_BYTES)
    if size <= 0:
        raise ValidationError({"photo": "الصورة فاضية."})
    if size > limit:
        raise ValidationError({"photo": f"حجم الصورة أكبر من {limit // (1024 * 1024)} ميجا."})
