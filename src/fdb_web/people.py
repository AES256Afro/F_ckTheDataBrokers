"""The people one copy looks after. Each has a folder of their own, used as the tool's FDB_HOME, and a small
web.json beside the tool's state.json for what only the web interface needs (a label, mail server names, the schedule)."""

import contextlib
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from fuck_data_brokers import errors

# The tool reads FDB_HOME and its mail settings from the environment on every call, so only one person's work runs
# at a time. Re-entrant, because an action can call into code that takes it again.
LOCK = threading.RLock()

ID = re.compile(r'p-[0-9a-f]{8}')
HOST = re.compile(r'(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+')
# Every variable the tool reads for mail. Each person's own values are put in place for their work and taken away after,
# and FDB_SMTP_PASS is never set: the app password is handed to the tool directly and never sits in the environment.
MAIL_ENV = {'smtp_host': 'FDB_SMTP_HOST', 'smtp_port': 'FDB_SMTP_PORT', 'smtp_user': 'FDB_SMTP_USER', 'imap_host': 'FDB_IMAP_HOST', 'imap_folders': 'FDB_IMAP_FOLDERS'}
CLEARED = ('FDB_SMTP_PASS', 'FDB_SMTP_SSL')

ROOT = None


def configure(root):
    global ROOT
    ROOT = Path(root)
    (ROOT / 'people').mkdir(parents=True, exist_ok=True)
    for path in (ROOT, ROOT / 'people'):
        closed(path, 0o700)


def closed(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def folder(pid):
    if not isinstance(pid, str) or not ID.fullmatch(pid):
        raise errors.Oops('No such person.')
    path = ROOT / 'people' / pid
    if not path.is_dir():
        raise errors.Oops('No such person.')
    return path


def meta(pid):
    try:
        data = json.loads((folder(pid) / 'web.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def save_meta(pid, data):
    path = folder(pid) / 'web.json'
    temp = path.with_suffix('.tmp')
    temp.touch(mode=0o600)
    closed(temp, 0o600)
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding='utf-8')
    replace(temp, path)


def replace(source, target):
    # Windows refuses to replace a file while anything has it open, a virus scanner included, for a moment.
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, None):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def update_meta(pid, **changes):
    with LOCK:
        data = meta(pid)
        data.update(changes)
        save_meta(pid, data)
        return data


def clean_label(label):
    label = ' '.join(str(label or '').split())
    if not label or len(label) > 60 or not label.isprintable():
        raise errors.Oops('Give a name for this person, up to 60 characters.')
    return label


def listing():
    found = []
    for path in sorted((ROOT / 'people').iterdir()):
        if path.is_dir() and ID.fullmatch(path.name):
            data = meta(path.name)
            found.append({'id': path.name, 'label': data.get('label') or path.name, 'created': data.get('created', 0)})
    return sorted(found, key=lambda p: (p['created'], p['id']))


def create(label):
    label = clean_label(label)
    with LOCK:
        if len(listing()) >= 50:
            raise errors.Oops('This copy already looks after 50 people.')
        while True:
            pid = 'p-' + secrets.token_hex(4)
            path = ROOT / 'people' / pid
            if not path.exists():
                break
        path.mkdir(mode=0o700)
        closed(path, 0o700)
        save_meta(pid, {'label': label, 'created': int(time.time()), 'auto': False})
    return pid


def remove(pid, confirm):
    with LOCK:
        label = meta(pid).get('label', '')
        if ' '.join(str(confirm or '').split()) != label:
            raise errors.Oops('Type the person\'s name exactly as it is shown to remove them.')
        shutil.rmtree(folder(pid))


def mail_settings(pid):
    saved = meta(pid).get('mail') or {}
    return {key: str(saved.get(key) or '') for key in MAIL_ENV}


def save_mail_settings(pid, args):
    out = {}
    for key in ('smtp_host', 'imap_host'):
        value = str(args.get(key) or '').strip().lower()
        if value and not HOST.fullmatch(value):
            raise errors.Oops('That does not look like a server name, such as smtp.example.com.')
        out[key] = value
    port = str(args.get('smtp_port') or '').strip()
    if port and not (port.isdigit() and 1 <= int(port) <= 65535):
        raise errors.Oops('The port must be a number between 1 and 65535.')
    out['smtp_port'] = port
    user = str(args.get('smtp_user') or '').strip()
    if len(user) > 200 or not user.isprintable() or ' ' in user:
        raise errors.Oops('The sign-in name cannot contain spaces.')
    out['smtp_user'] = user
    folders = ','.join(name.strip() for name in str(args.get('imap_folders') or '').split(',') if name.strip())
    if len(folders) > 500 or not folders.isprintable():
        raise errors.Oops('Give folder names separated by commas.')
    out['imap_folders'] = folders
    update_meta(pid, mail=out)
    return out


@contextlib.contextmanager
def wearing(pid):
    """Run the tool as this person: their folder as FDB_HOME and their mail settings, for the length of the block."""
    with LOCK:
        home = folder(pid)
        names = ['FDB_HOME'] + list(MAIL_ENV.values()) + list(CLEARED)
        before = {name: os.environ.get(name) for name in names}
        try:
            for name in names:
                os.environ.pop(name, None)
            os.environ['FDB_HOME'] = str(home)
            for key, value in mail_settings(pid).items():
                if value:
                    os.environ[MAIL_ENV[key]] = value
            yield home
        finally:
            for name, value in before.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
