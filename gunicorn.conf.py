# Read automatically by gunicorn from the program's folder (the service
# starts gunicorn here). Settings given on the command line still win.
#
# One process only (the bell scheduler runs inside it), but several threads:
# a long request - e.g. downloading or uploading a full backup with all the
# sound files - then does not block other pages, and it does not make
# gunicorn think the worker hangs (which would restart it and could cut off
# a bell that is ringing).
workers = 1
worker_class = 'gthread'
threads = 4
