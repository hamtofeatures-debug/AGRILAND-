"""A chat exists only once a message was sent; chats (and their photos) can be deleted."""
import io

from app import db
from app.models.chat import ChatSession

JPEG = b'\xff\xd8\xff\xe0\x00\x10JFIF' + b'\x00' * 200


def chats(client):
    return client.get('/api/spora/chats').get_json()['chats']


def files_on_disk(app):
    import os
    root = app.config['SPORA_UPLOAD_DIR']
    return [f for _, _, fs in os.walk(root) for f in fs] if os.path.isdir(root) else []


def upload(client):
    return client.c.post('/api/spora/attachments', data={'file': (io.BytesIO(JPEG), 'f.jpg')},
                         headers={'X-CSRFToken': client.token()}, content_type='multipart/form-data').get_json()['attachment']


def test_starting_a_chat_saves_nothing(alice, app):
    r = alice.post('/api/spora/chats', {})
    assert r.get_json()['saved'] is False and r.get_json()['chat'] is None
    assert chats(alice) == []
    with app.app_context():
        assert ChatSession.query.count() == 0


def test_the_chat_is_saved_by_the_first_message(alice):
    alice.post('/api/spora', {'message': 'Is my soil good?'})
    rows = chats(alice)
    assert len(rows) == 1 and rows[0]['title'] == 'Is my soil good?'


def test_empty_chats_left_by_older_versions_are_removed(alice, app):
    uid = alice.get('/api/auth/me').get_json()['user']['id']
    with app.app_context():
        db.session.add(ChatSession(user_id=uid, title='New chat'))
        db.session.add(ChatSession(user_id=uid, title='Temporary chat', is_temporary=True))
        db.session.commit()
    kept = alice.post('/api/spora', {'message': 'hello'}).get_json()['chat_id']
    rows = chats(alice)
    assert [c['id'] for c in rows] == [kept]
    with app.app_context():
        assert ChatSession.query.count() == 1


def test_delete_one_chat(alice, app):
    a = alice.post('/api/spora', {'message': 'first'}).get_json()['chat_id']
    b = alice.post('/api/spora', {'message': 'second', 'chat_id': None}).get_json()['chat_id']
    assert alice.post(f'/api/spora/chats/{a}', method='delete').status_code == 200
    assert [c['id'] for c in chats(alice)] == [b]


def test_delete_all_chats_removes_photos_too_and_only_mine(alice, bob, app):
    att = upload(alice)
    alice.post('/api/spora', {'message': 'with photo', 'attachment_ids': [att['id']]})
    alice.post('/api/spora', {'message': 'second chat'})
    alice.post('/api/spora', {'message': 'temporary one', 'temporary': True})
    bob.post('/api/spora', {'message': 'bob chat'})
    assert len(files_on_disk(app)) == 1
    r = alice.post('/api/spora/chats', method='delete')
    assert r.status_code == 200 and r.get_json()['deleted'] == 3
    assert chats(alice) == [] and files_on_disk(app) == []
    assert len(chats(bob)) == 1                                           # bob's chats are untouched


def test_delete_all_needs_login(make_client):
    c = make_client()
    r = c.c.delete('/api/spora/chats', headers={'X-CSRFToken': c.token()})
    assert r.status_code in (401, 403)
