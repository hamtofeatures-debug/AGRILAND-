import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402

app = create_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print(f'AGRILAND running on http://127.0.0.1:{port}')
    print('Phone GPS/camera need HTTPS or localhost. For LAN testing use a tunnel or adb reverse.')
    # Development server only; production uses gunicorn (see Procfile / Dockerfile).
    app.run(host='127.0.0.1', port=port, debug=os.environ.get('FLASK_DEBUG') == '1')
