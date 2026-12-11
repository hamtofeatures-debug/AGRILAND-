import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get('WEB_CONCURRENCY', 2))
timeout = 120
# Create the app once in the master process so database migrations and the admin
# seed run a single time, not once per worker.
preload_app = True
accesslog = '-'
errorlog = '-'
