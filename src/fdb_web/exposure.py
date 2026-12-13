"""Exposure checks: whether the person's email addresses are in known breaches, and whether people-search sites list
them, found by searching a SearXNG instance the site owner runs. Each listing is matched to a broker on the person's
list with the next step for it. Both are opt-in: the breach check sends each address to the breach service."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlsplit

from fuck_data_brokers import errors, person, storage

from . import agent, people, settings

TIMEOUT = 20
# Sites that sell or show a person's name, address and relatives. Brokers on the person's list count as well.
PEOPLE_SEARCH = (
    'whitepages.com', 'spokeo.com', 'beenverified.com', 'truepeoplesearch.com', 'fastpeoplesearch.com', 'radaris.com', 'mylife.com',
    'peoplefinders.com', 'intelius.com', 'instantcheckmate.com', 'truthfinder.com', 'usphonebook.com', 'thatsthem.com', 'clustrmaps.com',
    'nuwber.com', 'familytreenow.com', 'peekyou.com', 'searchpeoplefree.com', 'peoplesearchnow.com', 'cyberbackgroundchecks.com',
    'publicrecordsnow.com', 'smartbackgroundchecks.com', 'addresses.com', 'anywho.com', '411.com', 'zabasearch.com', 'ussearch.com',
    'checkpeople.com', 'peoplelooker.com', 'neighbor.report', 'idcrawl.com', 'locatepeople.org', 'privateeye.com', 'veripages.com',
    'officialusa.com', 'advancedbackgroundchecks.com', 'socialcatfish.com', 'councilon.com', 'arrestfacts.com', 'rocketreach.co',
)
BREACH_PLAN = ('Change the password for each site named, and anywhere else you used the same one. Turn on two-step sign-in where it is offered. '
               'Expect mail that names these sites and asks you to sign in: it is the usual next move after a breach. Check other passwords on the More page.')


def get_json(url, headers=None):
    request = urllib.request.Request(url, headers={'User-Agent': 'fdb-web', 'Accept': 'application/json', **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            return answer.status, json.loads(answer.read(5 * 1024 * 1024).decode('utf-8') or 'null')
    except urllib.error.HTTPError as problem:
        try:
            body = json.loads(problem.read(100000).decode('utf-8') or 'null')
        except ValueError:
            body = None
        return problem.code, body
    except (urllib.error.URLError, OSError) as problem:
        raise errors.Oops('Could not reach ' + urlsplit(url).hostname + ': ' + str(getattr(problem, 'reason', problem))[:160]) from None
    except ValueError:
        raise errors.Oops(urlsplit(url).hostname + ' sent back something that is not JSON.') from None


def breaches_for(address):
    """Breach names for one address, from Have I Been Pwned when a key is set, else XposedOrNot."""
    key, quoted = settings.get('hibp_key'), urllib.parse.quote(address, safe='')
    if key:
        status, body = get_json('https://haveibeenpwned.com/api/v3/breachedaccount/' + quoted + '?truncateResponse=true', {'hibp-api-key': key})
        service = 'Have I Been Pwned'
        if status == 200 and isinstance(body, list):
            return service, sorted({str(item.get('Name')) for item in body if isinstance(item, dict) and item.get('Name')})
    else:
        status, body = get_json('https://api.xposedornot.com/v1/check-email/' + quoted)
        service = 'XposedOrNot'
        if status == 200 and isinstance(body, dict) and isinstance(body.get('breaches'), list):
            return service, sorted({str(name) for group in body['breaches'] for name in (group if isinstance(group, list) else [group])})
    if status == 404:
        return service, []
    if status == 429:
        raise errors.Oops(service + ' asks to wait before the next check.')
    if status in (401, 403):
        raise errors.Oops(service + ' refused the check' + (': check the key under Settings.' if key else '.'))
    raise errors.Oops(service + ' answered ' + str(status) + '.')


def profile_and_brokers(pid):
    with people.wearing(pid), storage.one_at_a_time():
        state = storage.load()
    profile = person.need_profile(state)
    return state, profile


def data(pid):
    found = agent.read_json(pid, 'exposure.json', {})
    found.setdefault('breaches', {})
    found.setdefault('listings', [])
    return found


def breach_check(pid, args):
    _, profile = profile_and_brokers(pid)
    out = {}
    for address in person.lookup_emails(profile)[:5]:
        service, names = breaches_for(address)
        out[address] = {'checked': int(time.time()), 'service': service, 'names': names}
        time.sleep(1.6)  # both services limit how often one client may ask
    with agent.FILE_LOCK:
        found = data(pid)
        found['breaches'] = out
        agent.write_json(pid, 'exposure.json', found)
    return report(pid, {})


def host_of(url):
    host = (urlsplit(str(url)).hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def under(host, domain):
    return host == domain or host.endswith('.' + domain)


def search(query):
    base = settings.get('search_url')
    if not base:
        raise errors.Oops('No SearXNG address is set. The site owner sets it under Settings.')
    status, body = get_json(base + '/search?' + urllib.parse.urlencode({'q': query, 'format': 'json', 'safesearch': 0}))
    if status == 403:
        raise errors.Oops('SearXNG refused JSON results. Its settings.yml must list json under search: formats.')
    if status != 200 or not isinstance(body, dict):
        raise errors.Oops('SearXNG answered ' + str(status) + '.')
    return [r for r in body.get('results') or [] if isinstance(r, dict) and r.get('url')]


def listing_scan(pid, args):
    state, profile = profile_and_brokers(pid)
    name = ' '.join(profile['name'].split())
    words = [w.lower() for w in name.split() if len(w) > 1]
    sites = {}
    for key, broker in state['brokers'].items():
        domain = host_of(broker.get('website') if '://' in str(broker.get('website')) else 'https://' + str(broker.get('website') or ''))
        if domain and '.' in domain and not key.startswith('app-'):
            sites.setdefault(domain, key)
    known = set(PEOPLE_SEARCH) | set(sites)
    queries = ['"' + name + '"' + (' "' + profile['city'] + '"' if profile.get('city') else ''), '"' + name + '" people search']
    hits = {}
    for query in queries:
        for result in search(query):
            host = host_of(result['url'])
            domain = next((d for d in known if under(host, d)), None)
            seen = ' '.join(str(result.get(k) or '') for k in ('title', 'content', 'url')).lower().replace('-', ' ')
            if domain and all(w in seen for w in words) and result['url'] not in hits:
                hits[result['url']] = {'url': result['url'][:500], 'title': ' '.join(str(result.get('title') or '').split())[:200], 'domain': domain, 'broker': sites.get(domain, '')}
    skipped = set(state.get('skip', []))
    asked = {}
    for r in state['requests'].values():
        asked.setdefault(r['broker'], r)
    now = int(time.time())
    with agent.FILE_LOCK:
        found = data(pid)
        first = {item['url']: item.get('first_seen', now) for item in found['listings']}
        listed = []
        for hit in hits.values():
            key = hit['broker']
            broker = state['brokers'].get(key) or {}
            request = asked.get(key)
            if key and key in skipped:
                plan, step = 'You chose to skip this broker. Put it back on the Brokers page to write to it.', 'skipped'
            elif request:
                plan, step = 'Asked already (' + request['ref'] + '): ' + request['state'].replace('_', ' ') + '. A listing can stay up until they act.', 'asked'
            elif key and broker.get('email'):
                plan, step = 'On your broker list and not asked yet. Write to them.', 'write'
            elif key:
                plan, step = 'On your broker list with no email address: use their form on the Forms page.', 'form'
            else:
                plan, step = 'Not on your broker list. Find the privacy address on their own site and add it on the Brokers page.', 'add'
            listed.append(dict(hit, broker_name=broker.get('name', ''), plan=plan, step=step, first_seen=first.get(hit['url'], now), new=hit['url'] not in first))
        found['listings'] = sorted(listed, key=lambda item: (not item['new'], item['domain']))
        found['scanned'] = now
        agent.write_json(pid, 'exposure.json', found)
    return report(pid, {})


def report(pid, args):
    found = data(pid)
    return {'breaches': found['breaches'], 'breach_plan': BREACH_PLAN, 'listings': found['listings'], 'scanned': found.get('scanned', 0),
            'search_ready': bool(settings.get('search_url')), 'breach_service': 'Have I Been Pwned' if settings.get('hibp_key') else 'XposedOrNot',
            'auto': bool(people.meta(pid).get('exposure_auto'))}


def schedule(pid, args):
    people.update_meta(pid, exposure_auto=bool(args.get('on')))
    return report(pid, {})


def weekly(pid):
    """The scheduled listing scan, for a person who turned it on. Returns how many listings are new."""
    if not people.meta(pid).get('exposure_auto') or not settings.get('search_url'):
        return 0
    return sum(1 for item in listing_scan(pid, {})['listings'] if item['new'])


ACTIONS = {'exposure': report, 'breach_check': breach_check, 'listing_scan': listing_scan, 'exposure_schedule': schedule}
