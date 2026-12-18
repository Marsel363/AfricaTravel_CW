import importlib.util
import errno
import socket
import subprocess
import sys
import os
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)

HOST = '127.0.0.1'
PORT = 8006
address = f'{HOST}:{PORT}'

# Give feedback before installing packages or touching the database.
with socket.socket() as probe:
    try:
        probe.bind((HOST, PORT))
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        sys.exit(f'Порт {PORT} уже занят. Проверьте http://{address}/ '
                 'или остановите предыдущий сервер перед повторным запуском.')


def run(*args):
    subprocess.run([sys.executable, *args], check=True)


if importlib.util.find_spec('django') is None:
    print('Установка Django.', flush=True)
    run('-m', 'pip', 'install', 'Django>=5.2.8,<5.3')
run('manage.py', 'migrate', '--noinput')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from travel.models import Tour
if not Tour.objects.exists():
    run('manage.py', 'seed_data')
print(f'AfricaTravel: http://{address}/tours/  Остановка: Ctrl+C', flush=True)
sys.exit(subprocess.call([sys.executable, 'manage.py', 'runserver', address, '--noreload']))
