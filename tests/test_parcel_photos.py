import os
from io import BytesIO

from PIL import Image

from app import db
from app.models import ParcelPhoto
from conftest import make_plot


def image_bytes(fmt='JPEG', color='green'):
    output = BytesIO()
    Image.new('RGB', (40, 30), color).save(output, format=fmt)
    return output.getvalue()


def upload(client, plot_id, data=None, filename='parcel.jpg'):
    return client.c.post(
        f'/api/plots/{plot_id}/photo',
        data={'photo': (BytesIO(data if data is not None else image_bytes()), filename)},
        content_type='multipart/form-data',
        headers={'X-CSRFToken': client.token()},
    )


def stored_path(app, plot_id):
    with app.app_context():
        photo = ParcelPhoto.query.filter_by(plot_id=plot_id).first()
        return os.path.join(app.config['PARCEL_PHOTO_UPLOAD_DIR'], photo.stored_name) if photo else None


def test_photo_upload_replace_preview_and_delete(alice, app):
    plot_id = make_plot(alice)
    assert alice.get(f'/api/plots/{plot_id}/photo').status_code == 404
    assert upload(alice, plot_id, b'not an image').status_code == 415

    created = upload(alice, plot_id)
    assert created.status_code == 200
    assert created.get_json()['photo']['url'] == f'/api/plots/{plot_id}/photo'
    first_path = stored_path(app, plot_id)
    assert os.path.isfile(first_path)
    response = alice.get(f'/api/plots/{plot_id}/photo')
    assert response.status_code == 200 and response.content_type == 'image/jpeg'
    assert response.data == image_bytes()

    passport = alice.get(f'/api/plots/{plot_id}/passport').get_json()
    assert passport['report_number'] == f'ALP-{plot_id:05d}'
    assert passport['photo']['id'] == created.get_json()['photo']['id']
    pdf = alice.get(f'/api/plots/{plot_id}/passport.pdf')
    assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')
    assert f'ALP-{plot_id:05d}'.encode() in pdf.data
    assert b'LAND ASSESSMENT' in pdf.data
    assert b'Owner-uploaded parcel photo' in pdf.data

    replaced = upload(alice, plot_id, image_bytes('PNG', 'blue'), 'parcel.png')
    assert replaced.status_code == 200
    second_path = stored_path(app, plot_id)
    assert second_path != first_path and not os.path.exists(first_path)
    assert alice.get(f'/api/plots/{plot_id}/photo').content_type == 'image/png'

    removed = alice.c.delete(f'/api/plots/{plot_id}/photo', headers={'X-CSRFToken': alice.token()})
    assert removed.status_code == 200
    assert not os.path.exists(second_path)
    assert alice.get(f'/api/plots/{plot_id}/photo').status_code == 404


def test_photo_is_owner_only(alice, bob, admin):
    plot_id = make_plot(alice)
    assert upload(alice, plot_id).status_code == 200
    assert bob.get(f'/api/plots/{plot_id}/photo').status_code == 404
    assert admin.get(f'/api/plots/{plot_id}/photo').status_code == 404
    assert admin.get(f'/api/plots/{plot_id}/passport').get_json()['photo'] is None
    admin_pdf = admin.get(f'/api/plots/{plot_id}/passport.pdf')
    assert admin_pdf.status_code == 200 and b'LAND ASSESSMENT' not in admin_pdf.data
    assert upload(bob, plot_id).status_code == 404
    assert bob.c.delete(f'/api/plots/{plot_id}/photo', headers={'X-CSRFToken': bob.token()}).status_code == 404


def test_deleting_parcel_removes_photo_file(alice, app):
    plot_id = make_plot(alice)
    assert upload(alice, plot_id).status_code == 200
    path = stored_path(app, plot_id)
    assert os.path.isfile(path)
    response = alice.c.delete(f'/api/plots/{plot_id}', headers={'X-CSRFToken': alice.token()})
    assert response.status_code == 200
    assert not os.path.exists(path)
    with app.app_context():
        assert ParcelPhoto.query.count() == 0


def test_photo_size_limit(alice, app):
    plot_id = make_plot(alice)
    app.config['PARCEL_PHOTO_MAX_BYTES'] = 100
    assert upload(alice, plot_id).status_code == 413
    with app.app_context():
        assert ParcelPhoto.query.count() == 0
