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

def run(*args):
    subprocess.run([sys.executable, *args], check=True)


def port_busy():
    with socket.socket() as probe:
        try:
            probe.bind((HOST, PORT))
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            return True
    return False


def stop_previous_server():
    if importlib.util.find_spec('psutil') is None:
        print('Установка psutil для проверки занятого порта.', flush=True)
        run('-m', 'pip', 'install', 'psutil>=6,<8')
    import psutil

    def listens_here(connection):
        return (connection.status == psutil.CONN_LISTEN
                and connection.laddr == (HOST, PORT))

    try:
        owners = {c.pid for c in psutil.net_connections(kind='tcp4') if listens_here(c)}
        if len(owners) != 1 or None in owners:
            return
        process = psutil.Process(owners.pop())
        args = process.cmdline()
        root = Path(__file__).resolve().parent
        if (len(args) != 5 or not process.name().lower().startswith('python')
                or args[2:] != ['runserver', address, '--noreload']
                or Path(process.cwd()).resolve() != root
                or (root / args[1]).resolve() != root / 'manage.py'
                or not any(listens_here(c) for c in process.net_connections(kind='tcp4'))):
            return
        print(f'Останавливаю предыдущий сервер AfricaTravel (PID {process.pid})…', flush=True)
        process.terminate()
        process.wait(timeout=5)
    except (psutil.Error, OSError) as error:
        print(f'Не удалось проверить или остановить сервер: {error}', flush=True)


if port_busy():
    stop_previous_server()
    if port_busy():
        sys.exit(f'Порт {PORT} занят. Автоматически освободить его не удалось. '
                 'Проверьте, какая программа использует порт.')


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
