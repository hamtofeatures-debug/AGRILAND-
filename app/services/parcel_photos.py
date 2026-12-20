"""Private parcel photos used on the Land Investment Passport."""
import os
import uuid
from io import BytesIO

from flask import current_app
from PIL import Image

from app.services.spora_media import EXT

IMAGE_MIME_TYPES = {'image/jpeg', 'image/png', 'image/webp'}
UNSUPPORTED_PHOTO = 'Choose a JPEG, PNG or WebP photo.'


def upload_dir():
    path = current_app.config['PARCEL_PHOTO_UPLOAD_DIR']
    os.makedirs(path, exist_ok=True)
    return path


def path_for(photo):
    return os.path.join(upload_dir(), os.path.basename(photo.stored_name))


def remove_path(path):
    try:
        os.remove(path)
    except OSError:
        pass


def store(data, mime):
    stored_name = uuid.uuid4().hex + EXT[mime]
    path = os.path.join(upload_dir(), stored_name)
    with open(path, 'xb') as handle:
        handle.write(data)
    return stored_name


def valid_image(data):
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
        return True
    except Exception:
        return False


def read_bytes(photo):
    with open(path_for(photo), 'rb') as handle:
        return handle.read()


def photo_json(photo):
    return {
        'id': photo.id,
        'plot_id': photo.plot_id,
        'mime': photo.mime,
        'size_bytes': photo.size_bytes,
        'created_at': photo.created_at.isoformat() if photo.created_at else None,
        'url': f'/api/plots/{photo.plot_id}/photo',
    }
