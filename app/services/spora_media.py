"""Photos and videos attached in SPORA: type checking, storage on disk, clean-up.

* The type comes from the file's own first bytes, never from the name or the type the browser claims.
* Files are stored under a random name in a per-user folder outside the web root; they are only
  served to their owner (see the /media/spora route).
"""
import os
import uuid

from flask import current_app

from app import db

IMAGE_TYPES = {'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}
EXT = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp',
       'video/mp4': '.mp4', 'video/quicktime': '.mov', 'video/webm': '.webm'}
# MP4-family brands that are really still pictures (iPhone HEIC photos etc.): not supported
_PICTURE_BRANDS = {b'heic', b'heix', b'hevc', b'hevx', b'heim', b'heis', b'mif1', b'msf1', b'avif', b'avis'}
UNSUPPORTED_PHOTO = 'That photo format is not supported. Choose a JPEG, PNG or WebP photo.'
UNSUPPORTED = 'Only photos (JPEG, PNG, WebP) and videos (MP4, MOV, WebM) can be attached.'


def detect(head):
    """Return (kind, mime) from the first bytes of a file, or (None, reason)."""
    if head[:3] == b'\xff\xd8\xff':
        return 'image', 'image/jpeg'
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image', 'image/png'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image', 'image/webp'
    if head[:4] == b'\x1a\x45\xdf\xa3':
        return 'video', 'video/webm'
    if head[4:8] == b'ftyp':
        brand = head[8:12]
        if brand in _PICTURE_BRANDS:
            return None, UNSUPPORTED_PHOTO
        return 'video', 'video/quicktime' if brand == b'qt  ' else 'video/mp4'
    return None, UNSUPPORTED


def _user_dir(user_id):
    d = os.path.join(current_app.config['SPORA_UPLOAD_DIR'], str(int(user_id)))
    os.makedirs(d, exist_ok=True)
    return d


def path_for(att):
    """Absolute path of a stored file (stored_name is random hex + extension, so this cannot escape the folder)."""
    return os.path.join(current_app.config['SPORA_UPLOAD_DIR'], str(int(att.user_id)), os.path.basename(att.stored_name))


def new_stored_name(mime):
    return uuid.uuid4().hex + EXT[mime]


def remove_file(att):
    try:
        os.remove(path_for(att))
    except OSError:
        pass


def purge_session_files(session):
    """Delete the files of every attachment in a chat (call before deleting the chat's rows)."""
    for message in session.messages:
        for att in message.attachments:
            remove_file(att)


def purge_stale_unsent(user_id, max_age_hours=24):
    """Uploads that were never sent with a message are removed after a day."""
    from datetime import timedelta
    from app.models.chat import SporaAttachment
    from app.utils import utcnow
    cutoff = utcnow() - timedelta(hours=max_age_hours)
    for att in SporaAttachment.query.filter(SporaAttachment.user_id == user_id,
                                            SporaAttachment.message_id.is_(None),
                                            SporaAttachment.created_at < cutoff).all():
        remove_file(att)
        db.session.delete(att)


def attachment_json(att):
    return {'id': att.id, 'kind': att.kind, 'mime': att.mime, 'size': att.size_bytes,
            'url': f'/media/spora/{att.id}'}


def describe(atts):
    """'photo', 'photos', 'video', 'photos and videos' ... for the reply text."""
    images = sum(1 for a in atts if a.kind == 'image')
    videos = len(atts) - images
    parts = []
    if images:
        parts.append('photo' if images == 1 else 'photos')
    if videos:
        parts.append('video' if videos == 1 else 'videos')
    return ' and '.join(parts)
