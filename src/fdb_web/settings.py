"""Settings for the whole site: the language model, notifications, search and breach checks. Kept in settings.json in the
data folder. An environment variable, when set, wins over the file, so a deployment can pin a value."""

import json
import os
import re
from urllib.parse import urlsplit

from fuck_data_brokers import errors

from . import people

FIELDS = {
    'llm_url': ('FDB_LLM_URL', ''), 'llm_model': ('FDB_LLM_MODEL', 'qwen3:30b-a3b'), 'llm_key': ('FDB_LLM_KEY', ''), 'llm_ctx': ('FDB_LLM_CTX', '16384'),
    'notify_kind': ('FDB_NOTIFY_KIND', 'ntfy'), 'notify_url': ('FDB_NOTIFY_URL', ''), 'notify_token': ('FDB_NOTIFY_TOKEN', ''),
    'search_url': ('FDB_SEARCH_URL', ''), 'hibp_key': ('FDB_HIBP_KEY', ''),
}
SECRET = ('llm_key', 'notify_token', 'hibp_key')
URLS = ('llm_url', 'notify_url', 'search_url')
KINDS = ('ntfy', 'gotify', 'webhook')
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,120}')


def file():
    return people.ROOT / 'settings.json'


def stored():
    try:
        data = json.loads(file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def get(name):
    env, default = FIELDS[name]
    return os.environ.get(env) or stored().get(name) or default


def public():
    """The settings as the page shows them: a secret only as whether it is set, and which values the environment pins."""
    out = {}
    for name, (env, default) in FIELDS.items():
        value = get(name)
        out[name] = bool(value) if name in SECRET else value
        out[name + '_pinned'] = bool(os.environ.get(env))
    return out


def check_url(name, value):
    if not value:
        return ''
    parts = urlsplit(value)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or len(value) > 500 or not value.isprintable() or ' ' in value:
        raise errors.Oops('Give the ' + name.replace('_url', '').replace('llm', 'language model') + ' address as http:// or https:// with no password in it.')
    return value.rstrip('/')


def save(changes):
    """Change what the page sent. A secret left empty keeps its old value; `clear_<name>` empties it."""
    if not isinstance(changes, dict):
        raise errors.Oops('Nothing to save.')
    data = stored()
    for name in FIELDS:
        if name in SECRET:
            if changes.get('clear_' + name):
                data.pop(name, None)
            elif isinstance(changes.get(name), str) and changes[name].strip():
                data[name] = changes[name].strip()[:500]
            continue
        if name not in changes:
            continue
        value = str(changes[name] or '').strip()
        if name in URLS:
            value = check_url(name, value)
        elif name == 'notify_kind' and value not in KINDS:
            raise errors.Oops('Notifications go to ntfy, Gotify or a webhook.')
        elif name == 'llm_model' and value and not MODEL.fullmatch(value):
            raise errors.Oops('That is not a model name.')
        elif name == 'llm_ctx' and value and not (value.isdigit() and 2048 <= int(value) <= 131072):
            raise errors.Oops('The context window is a number of tokens from 2048 to 131072.')
        data[name] = value
    path = file()
    path.touch(mode=0o600)
    people.closed(path, 0o600)
    path.write_text(json.dumps(data, indent=1), encoding='utf-8')
    return public()
