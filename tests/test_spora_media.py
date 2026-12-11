"""Photos and videos attached in SPORA (the + button)."""
import io
import os

from conftest import make_plot

JPEG = b'\xff\xd8\xff\xe0\x00\x10JFIF' + b'\x00' * 200
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 100
MP4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 200
MOV = b'\x00\x00\x00\x14ftypqt  ' + b'\x00' * 200
WEBM = b'\x1a\x45\xdf\xa3' + b'\x00' * 100
HEIC = b'\x00\x00\x00\x18ftypheic' + b'\x00' * 100


def upload(client, data, name='file.bin'):
    return client.c.post('/api/spora/attachments', data={'file': (io.BytesIO(data), name)},
                         headers={'X-CSRFToken': client.token()}, content_type='multipart/form-data')


def files_on_disk(app):
    root = app.config['SPORA_UPLOAD_DIR']
    return [f for _, _, fs in os.walk(root) for f in fs] if os.path.isdir(root) else []


def test_photo_and_video_are_accepted_by_their_content(alice):
    for data, kind, mime in [(JPEG, 'image', 'image/jpeg'), (PNG, 'image', 'image/png'),
                             (MP4, 'video', 'video/mp4'), (MOV, 'video', 'video/quicktime'),
                             (WEBM, 'video', 'video/webm')]:
        r = upload(alice, data, 'whatever.txt')            # the name is ignored
        assert r.status_code == 201, r.get_json()
        a = r.get_json()['attachment']
        assert a['kind'] == kind and a['mime'] == mime and a['url'] == f'/media/spora/{a["id"]}'


def test_other_files_are_refused(alice, app):
    assert upload(alice, b'<script>alert(1)</script>', 'x.jpg').status_code == 415   # renamed html
    assert upload(alice, b'%PDF-1.4 ...', 'x.mp4').status_code == 415
    r = upload(alice, HEIC, 'x.heic')
    assert r.status_code == 415 and 'JPEG' in r.get_json()['message']
    assert files_on_disk(app) == []


def test_size_limits_are_enforced(alice, app):
    app.config['SPORA_MAX_IMAGE_BYTES'] = 1000
    app.config['SPORA_MAX_VIDEO_BYTES'] = 3000
    assert upload(alice, JPEG + b'0' * 2000).status_code == 413          # photo over its limit
    assert upload(alice, MP4 + b'0' * 2000).status_code == 201           # same size is fine for a video
    assert upload(alice, MP4 + b'0' * 5000).status_code == 413
    assert len(files_on_disk(app)) == 1                                   # refused uploads leave nothing behind


def test_attachment_goes_with_the_message_and_shows_in_history(alice):
    att = upload(alice, JPEG).get_json()['attachment']
    r = alice.post('/api/spora', {'message': 'Is my soil good?', 'attachment_ids': [att['id']]})
    assert r.status_code == 200
    body = r.get_json()
    assert 'cannot look inside' in body['reply']                          # honest: no image analysis
    chat = alice.get(f'/api/spora/chats/{body["chat_id"]}').get_json()['chat']
    user_msg = [m for m in chat['messages'] if m['role'] == 'user'][0]
    assert user_msg['attachments'][0]['id'] == att['id']


def test_photo_alone_is_a_valid_message(alice):
    att = upload(alice, MP4).get_json()['attachment']
    r = alice.post('/api/spora', {'message': '', 'attachment_ids': [att['id']]})
    assert r.status_code == 200
    assert 'received your video' in r.get_json()['reply'] and 'tell me what you see' in r.get_json()['reply']
    chats = alice.get('/api/spora/chats').get_json()['chats']
    assert chats[0]['title'] == 'Video'
    assert alice.post('/api/spora', {'message': ''}).status_code == 400   # still needs text or a file


def test_an_attachment_can_only_be_sent_once_and_only_by_its_owner(alice, bob):
    att = upload(alice, JPEG).get_json()['attachment']
    assert bob.post('/api/spora', {'message': 'hi', 'attachment_ids': [att['id']]}).status_code == 400
    assert alice.post('/api/spora', {'message': 'a', 'attachment_ids': [att['id']]}).status_code == 200
    assert alice.post('/api/spora', {'message': 'b', 'attachment_ids': [att['id']]}).status_code == 400
    too_many = [att['id']] * 9
    assert alice.post('/api/spora', {'message': 'c', 'attachment_ids': too_many}).status_code == 400


def test_files_are_private_to_the_owner(alice, bob, make_client):
    att = upload(alice, JPEG).get_json()['attachment']
    ok = alice.get(att['url'])
    assert ok.status_code == 200 and ok.mimetype == 'image/jpeg' and ok.data == JPEG
    assert bob.get(att['url']).status_code == 404
    assert make_client().get(att['url']).status_code == 401              # not signed in


def test_videos_can_be_played_in_parts(alice):
    att = upload(alice, MP4).get_json()['attachment']
    r = alice.c.get(att['url'], headers={'Range': 'bytes=0-9'})
    assert r.status_code == 206 and len(r.data) == 10


def test_unsent_upload_can_be_removed_but_sent_one_cannot(alice, app):
    a = upload(alice, JPEG).get_json()['attachment']
    assert alice.post(f'/api/spora/attachments/{a["id"]}', method='delete').status_code == 200
    assert files_on_disk(app) == []
    b = upload(alice, JPEG).get_json()['attachment']
    alice.post('/api/spora', {'message': 'x', 'attachment_ids': [b['id']]})
    assert alice.post(f'/api/spora/attachments/{b["id"]}', method='delete').status_code == 409


def test_deleting_a_chat_deletes_its_files(alice, app):
    a = upload(alice, JPEG).get_json()['attachment']
    chat_id = alice.post('/api/spora', {'message': 'x', 'attachment_ids': [a['id']]}).get_json()['chat_id']
    assert len(files_on_disk(app)) == 1
    assert alice.post(f'/api/spora/chats/{chat_id}', method='delete').status_code == 200
    assert files_on_disk(app) == []
    assert alice.get(a['url']).status_code == 404


def test_logging_out_removes_temporary_chats_with_their_photos(alice, app):
    a = upload(alice, JPEG).get_json()['attachment']
    alice.post('/api/spora', {'message': 'x', 'attachment_ids': [a['id']], 'temporary': True})
    keep = upload(alice, PNG).get_json()['attachment']
    alice.post('/api/spora', {'message': 'y', 'attachment_ids': [keep['id']]})
    assert len(files_on_disk(app)) == 2
    assert alice.post('/api/auth/logout').status_code == 200
    assert len(files_on_disk(app)) == 1                                   # only the saved chat's photo remains


def test_microphone_is_allowed_for_hold_to_talk(alice):
    r = alice.get('/')
    assert 'microphone=(self)' in r.headers['Permissions-Policy']
