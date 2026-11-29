from pathlib import Path
import re
import xml.etree.ElementTree as ET

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

MAX_LOGO_BYTES = 2 * 1024 * 1024
ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".svg"}

def validate_company_logo(upload):
    """Validate small raster logos and accept only conservative, non-active SVG markup."""
    name = (getattr(upload, "name", "") or "").lower()
    suffix = Path(name).suffix
    if suffix not in ALLOWED_LOGO_EXTENSIONS:
        raise ValidationError("Upload a PNG, JPG, JPEG or SVG logo.")
    if getattr(upload, "size", 0) > MAX_LOGO_BYTES:
        raise ValidationError("The logo must be 2 MB or smaller.")

    position = upload.tell() if hasattr(upload, "tell") else 0
    try:
        upload.seek(0)
        content = upload.read()
        if suffix in {".png", ".jpg", ".jpeg"}:
            try:
                from io import BytesIO
                image = Image.open(BytesIO(content))
                image.verify()
                if suffix == ".png" and image.format != "PNG":
                    raise ValidationError("The file content does not match a PNG image.")
                if suffix in {".jpg", ".jpeg"} and image.format != "JPEG":
                    raise ValidationError("The file content does not match a JPEG image.")
            except (UnidentifiedImageError, OSError, ValueError):
                raise ValidationError("The uploaded file is not a valid PNG or JPEG image.")
        else:
            upper_content = content.upper()
            if b'<!DOCTYPE' in upper_content or b'<!ENTITY' in upper_content:
                raise ValidationError('SVG document types and entities are not allowed.')
            try:
                root = ET.fromstring(content)
            except ET.ParseError:
                raise ValidationError("The uploaded SVG file is not valid XML.")
            if root.tag.split("}")[-1].lower() != "svg":
                raise ValidationError("The uploaded SVG must have an svg root element.")
            forbidden_elements = {"script", "style", "foreignobject", "iframe", "object", "embed", "audio", "video", "image", "use"}
            for element in root.iter():
                tag = element.tag.split("}")[-1].lower()
                if tag in forbidden_elements:
                    raise ValidationError("This SVG contains active or embedded content and cannot be uploaded.")
                for key, value in element.attrib.items():
                    attr = key.split("}")[-1].lower()
                    val = value.strip().lower()
                    if attr.startswith("on") or "javascript:" in val or "url(" in val:
                        raise ValidationError("This SVG contains unsafe attributes or references.")
                    if attr in {"href", "src"} and val and not val.startswith("#"):
                        raise ValidationError("SVG logos cannot load external or embedded resources.")
    finally:
        try:
            upload.seek(position)
        except Exception:
            pass
