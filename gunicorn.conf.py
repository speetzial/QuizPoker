import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"

# Laufende Partien liegen im Arbeitsspeicher. Mehr als ein Worker würde sie
# auf mehrere Prozesse verteilen, deshalb bleibt es bei genau einem.
workers = 1
worker_class = "gthread"
threads = 100  # jedes verbundene Gerät hält einen Thread
timeout = 120
graceful_timeout = 5
keepalive = 5
accesslog = None
errorlog = "-"
worker_tmp_dir = "/dev/shm" if os.path.isdir("/dev/shm") else None


def worker_exit(server, worker):
    """Schreibt vor dem Stopp noch alles in die Datenbank."""
    import wsgi

    wsgi.app.extensions["writer"].flush()
