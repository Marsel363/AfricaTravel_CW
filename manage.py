import os
import sys
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from django.core.management import execute_from_command_line

if sys.platform == 'win32' and sys.argv[1:2] == ['runserver']:
    from django.contrib.staticfiles.management.commands.runserver import Command

    class WindowsServer(Command.server_cls):
        def __init__(self, *args, **kwargs):
            # On Windows SO_REUSEADDR can let two live servers share a port.
            super().__init__(*args, allow_reuse_address=False, **kwargs)

    Command.server_cls = WindowsServer

execute_from_command_line(sys.argv)
