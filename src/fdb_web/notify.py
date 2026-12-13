"""Notifications after a scheduled run, to ntfy, Gotify or a webhook the site owner set. They carry counts and a first
name only: no company, address or letter, since a notification service may be run by someone else."""

import json
import urllib.error
import urllib.request

from . import settings

TIMEOUT = 10


def send(title, message):
    """Send one notification. Returns '' when it went, or what went wrong; a failed notification never stops a run."""
    url, kind, token = settings.get('notify_url'), settings.get('notify_kind'), settings.get('notify_token')
    if not url:
        return 'No notification address is set.'
    headers = {'User-Agent': 'fdb-web'}
    if kind == 'gotify':
        url, body = url + '/message', json.dumps({'title': title, 'message': message, 'priority': 5}).encode('utf-8')
        headers.update({'Content-Type': 'application/json', **({'X-Gotify-Key': token} if token else {})})
    elif kind == 'webhook':
        body = json.dumps({'title': title, 'message': message}).encode('utf-8')
        headers.update({'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + token} if token else {})})
    else:
        body = message.encode('utf-8')
        # ntfy takes the title in a header, and headers carry Latin-1 only
        headers.update({'Title': title.encode('latin-1', 'replace').decode('latin-1'), 'Tags': 'email', **({'Authorization': 'Bearer ' + token} if token else {})})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers, method='POST'), timeout=TIMEOUT) as answer:
            answer.read(1000)
        return ''
    except urllib.error.HTTPError as problem:
        return 'The notification service answered ' + str(problem.code) + '.'
    except (urllib.error.URLError, OSError, ValueError) as problem:
        return 'The notification service could not be reached: ' + str(getattr(problem, 'reason', problem))[:200]


def digest(label, done, overview):
    """The weekly message: what the run did, and where the person's requests stand."""
    g, lines = overview.get('progress') or {}, []
    lines.append(str(done.get('letters_written', 0)) + ' letters and ' + str(done.get('reminders_written', 0)) + ' reminders written.')
    if done.get('replies_read') is not None:
        lines.append(str(done['replies_read']) + ' replies read from the mailbox.')
    if done.get('sent_count') is not None:
        lines.append(str(done['sent_count']) + ' emails sent.')
    if done.get('waiting_to_send'):
        lines.append(str(done['waiting_to_send']) + ' emails wait to be sent.')
    if g:
        lines.append(str(g.get('done', 0)) + ' of ' + str(g.get('asked', 0)) + ' brokers asked say deleted or hold nothing.')
    if overview.get('overdue_list'):
        lines.append(str((overview.get('status') or {}).get('overdue', len(overview['overdue_list']))) + ' past the deadline.')
    if overview.get('due_soon'):
        lines.append(str(len(overview['due_soon'])) + ' due in the next two weeks.')
    if done.get('complaints_ready'):
        lines.append(str(done['complaints_ready']) + ' complaints ready to file.')
    return 'Data broker requests for ' + label, '\n'.join(lines)
