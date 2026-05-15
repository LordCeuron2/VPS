import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8765')}"
workers = 1
threads = 4
worker_class = "gthread"
timeout = 120
accesslog = "-"
errorlog = "-"
capture_output = True
