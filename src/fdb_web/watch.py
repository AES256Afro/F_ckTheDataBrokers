"""Website watch: up to three sites per person, checked for being up, speed, certificate expiry, security headers and
content change. Each check is kept, and a change worth knowing about is returned so the scheduler can notify."""

import hashlib
import re
import ssl
import time
from urllib.parse import urlsplit

from fuck_data_brokers import errors

from . import agent, net

MOST_SITES = 3
HISTORY = 40
CERT_WARN_DAYS = 14
HEADERS = {
    'strict-transport-security': 'Strict-Transport-Security (forces https)',
    'content-security-policy': 'Content-Security-Policy (limits scripts)',
    'x-content-type-options': 'X-Content-Type-Options',
    'referrer-policy': 'Referrer-Policy',
    'permissions-policy': 'Permissions-Policy',
}
FRAMING = 'X-Frame-Options or frame-ancestors (stops the page being framed)'


def sites(pid):
    return agent.read_json(pid, 'sites.json', [])


def clean_url(url):
    url = str(url or '').strip()
    if url and '://' not in url:
        url = 'https://' + url
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or len(url) > 500:
        raise errors.Oops('Give a website address, such as https://example.com.')
    return url


def page_text(body):
    text = body.decode('utf-8', 'replace')
    text = re.sub(r'(?is)<(script|style|noscript)\b.*?</\1>', ' ', text)
    text = re.sub(r'<[^<>]+>', ' ', text)
    return ' '.join(text.split())


def check(url):
    """One look at a site. Never raises for a site that is down: that is a result."""
    at = int(time.time())
    try:
        got = net.fetch(url)
    except errors.Oops as problem:
        return {'at': at, 'ok': False, 'problem': str(problem)}
    headers, certificate = got['headers'], got['certificate']
    missing = [words for name, words in HEADERS.items() if name not in headers and not (name == 'strict-transport-security' and not got['url'].startswith('https:'))]
    if 'x-frame-options' not in headers and 'frame-ancestors' not in headers.get('content-security-policy', ''):
        missing.append(FRAMING)
    days = None
    if certificate and certificate.get('notAfter'):
        days = int((ssl.cert_time_to_seconds(certificate['notAfter']) - time.time()) // 86400)
    return {'at': at, 'ok': 200 <= got['status'] < 400, 'status': got['status'], 'ms': got['ms'], 'final': got['url'], 'https': got['url'].startswith('https:'),
            'cert_days': days, 'missing': missing, 'server': headers.get('server', '')[:80],
            'fingerprint': hashlib.sha256(page_text(got['body']).encode('utf-8')).hexdigest()[:16]}


def news(before, now):
    """What changed between two checks, in plain words. Empty when nothing worth a notification did."""
    out = []
    if before is None:
        return out
    if before.get('ok') and not now.get('ok'):
        out.append('is down: ' + (now.get('problem') or 'it answered ' + str(now.get('status'))))
    elif not before.get('ok') and now.get('ok'):
        out.append('is back up')
    if now.get('cert_days') is not None and now['cert_days'] <= CERT_WARN_DAYS and (before.get('cert_days') is None or before['cert_days'] > CERT_WARN_DAYS):
        out.append('has a certificate that runs out in ' + str(now['cert_days']) + ' days')
    if now.get('ok') and before.get('ok') and now.get('fingerprint') != before.get('fingerprint'):
        out.append('changed its content')
    lost = set(now.get('missing') or []) - set(before.get('missing') or [])
    if now.get('ok') and before.get('ok') and lost:
        out.append('stopped sending ' + ', '.join(sorted(lost)))
    return out


def run_check(pid, url):
    result = check(url)
    with agent.FILE_LOCK:
        listed = sites(pid)
        site = next((s for s in listed if s['url'] == url), None)
        if site is None:
            return result, []
        said = news(site.get('last'), result)
        site['last'] = result
        site.setdefault('history', []).insert(0, {k: result.get(k) for k in ('at', 'ok', 'status', 'ms', 'cert_days', 'fingerprint')})
        del site['history'][HISTORY:]
        if said:
            site['news'] = [{'at': result['at'], 'text': text} for text in said] + site.get('news', [])[:20]
        agent.write_json(pid, 'sites.json', listed)
    return result, said


# What the page asks for -------------------------------------------------------------------------------------------

def site_list(pid, args):
    return {'sites': sites(pid), 'most': MOST_SITES}


def site_add(pid, args):
    url = clean_url(args.get('url'))
    with agent.FILE_LOCK:
        listed = sites(pid)
        if any(s['url'] == url for s in listed):
            raise errors.Oops('That site is watched already.')
        if len(listed) >= MOST_SITES:
            raise errors.Oops('Up to ' + str(MOST_SITES) + ' sites are watched for each person. Remove one first.')
        listed.append({'url': url, 'added': int(time.time()), 'history': [], 'news': []})
        agent.write_json(pid, 'sites.json', listed)
    run_check(pid, url)
    return site_list(pid, {})


def site_remove(pid, args):
    with agent.FILE_LOCK:
        listed = sites(pid)
        kept = [s for s in listed if s['url'] != args.get('url')]
        if len(kept) == len(listed):
            raise errors.Oops('That site is not watched.')
        agent.write_json(pid, 'sites.json', kept)
    return site_list(pid, {})


def site_check(pid, args):
    url = str(args.get('url') or '')
    if not any(s['url'] == url for s in sites(pid)):
        raise errors.Oops('That site is not watched.')
    run_check(pid, url)
    return site_list(pid, {})


def due(pid, hours):
    """Sites whose last check is older than `hours`, checked now. Returns what changed, for a notification."""
    said = []
    for site in sites(pid):
        if time.time() - (site.get('last') or {}).get('at', 0) >= hours * 3600:
            said += [urlsplit(site['url']).hostname + ' ' + text for text in run_check(pid, site['url'])[1]]
    return said


ACTIONS = {'site_list': site_list, 'site_add': site_add, 'site_remove': site_remove, 'site_check': site_check}
