"""A client for any server that speaks the OpenAI chat API (llama.cpp, LM Studio, vLLM), and for Ollama's own API, which
is used when the address is an Ollama server: it lets each request ask for a context window big enough for the tools
(Ollama's default is 4096 tokens) and returns a model's reasoning apart from its answer. Standard library only."""

import json
import re
import secrets
import urllib.error
import urllib.request

from fuck_data_brokers import errors

from . import settings

TIMEOUT = 300  # a local model on a CPU can take minutes over one answer
THINKING = re.compile(r'<think>.*?(</think>|$)', re.S)
KINDS = {}  # address: 'ollama' or 'openai', found out once


def root():
    url = settings.get('llm_url')
    if not url:
        raise errors.Oops('No language model is set up. The site owner sets its address under Settings.')
    return url


def kind():
    url = root()
    if url.endswith('/v1'):
        return 'openai'
    if url not in KINDS:
        try:
            found = ask('/api/version', timeout=5, at=url)
            KINDS[url] = 'ollama' if isinstance(found, dict) and found.get('version') else 'openai'
        except errors.Oops:
            return 'openai'  # not known yet: asked again next time
    return KINDS[url]


def base():
    url = root()
    return url if url.endswith('/v1') else url + '/v1'


def ask(path, body=None, timeout=TIMEOUT, at=None):
    headers = {'Content-Type': 'application/json', 'User-Agent': 'fdb-web'}
    if settings.get('llm_key'):
        headers['Authorization'] = 'Bearer ' + settings.get('llm_key')
    data = json.dumps(body).encode('utf-8') if body is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request((at or base()) + path, data=data, headers=headers, method='POST' if data else 'GET'), timeout=timeout) as answer:
            return json.loads(answer.read(20 * 1024 * 1024).decode('utf-8'))
    except urllib.error.HTTPError as problem:
        said = problem.read(500).decode('utf-8', 'replace')
        raise errors.Oops('The language model answered ' + str(problem.code) + ': ' + said[:300]) from None
    except (urllib.error.URLError, OSError) as problem:
        raise errors.Oops('The language model could not be reached at ' + (at or base()) + ': ' + str(getattr(problem, 'reason', problem))[:200]) from None
    except ValueError:
        raise errors.Oops('The language model sent back something that is not JSON.') from None


def native(messages):
    """OpenAI-shaped messages in the shape Ollama's own API takes: tool arguments as objects, not JSON text."""
    out = []
    for m in messages:
        m = dict(m)
        if m.get('tool_calls'):
            m['tool_calls'] = [{'function': {'name': c['function']['name'], 'arguments': json.loads(c['function']['arguments'] or '{}')}} for c in m['tool_calls']]
        m.pop('tool_call_id', None)
        out.append(m)
    return out


def chat(messages, tools=None, temperature=0.2):
    """One answer: {'content': text, 'tool_calls': [{'id', 'name', 'args'}]}. Reasoning a model writes before its answer
    is dropped."""
    if kind() == 'ollama':
        body = {'model': settings.get('llm_model'), 'messages': native(messages), 'stream': False,
                'options': {'temperature': temperature, 'num_ctx': context()}}
        if tools:
            body['tools'] = tools
        message = (ask('/api/chat', body, at=root()) or {}).get('message')
    else:
        body = {'model': settings.get('llm_model'), 'messages': messages, 'stream': False, 'temperature': temperature}
        if tools:
            body['tools'] = tools
        answer = ask('/chat/completions', body)
        try:
            message = answer['choices'][0]['message']
        except (KeyError, IndexError, TypeError):
            message = None
    if not isinstance(message, dict):
        raise errors.Oops('The language model sent back no answer.')
    calls = []
    for call in message.get('tool_calls') or []:
        function = call.get('function') or {}
        args = function.get('arguments') or {}
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                args = {'_unreadable': args[:500]}
        calls.append({'id': str(call.get('id') or 'call-' + secrets.token_hex(4)), 'name': str(function.get('name') or ''), 'args': args if isinstance(args, dict) else {}})
    return {'content': THINKING.sub('', str(message.get('content') or '')).strip(), 'tool_calls': calls}


def context():
    try:
        return min(max(int(settings.get('llm_ctx')), 2048), 131072)
    except (TypeError, ValueError):
        return 16384


def models():
    """The model names the server offers, to check the address and pick one."""
    found = ask('/models', timeout=15)
    return sorted(str(m.get('id')) for m in (found.get('data') or []) if isinstance(m, dict) and m.get('id'))
