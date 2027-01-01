"""Collect guest catalogue mirrors, without credentials or download requests."""
import base64
import collections
import concurrent.futures
import ipaddress
import json
import re
import socket
import time
import urllib.parse
from pathlib import Path

import requests
from bs4 import BeautifulSoup

SEEDS = ('z-library.qa', 'z-lib.sk', 'libb.la')
GUEST_RELAY = 'proxy.zlibraryproxies.workers.dev'
FEED = Path('zlibrary-mirrors.json')
HOST = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,60}[a-z0-9])?\.[a-z]{2,24}')


def get(host, path):
    if host != GUEST_RELAY and not HOST.fullmatch(host):
        return b''
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            return b''
        with requests.get('https://' + host + path, timeout=(4, 7), stream=True,
                          allow_redirects=False, headers={'User-Agent': 'PocketLib/1.0 (catalogue monitor)'}) as r:
            if r.status_code != 200:
                return b''
            data = bytearray()
            for chunk in r.iter_content(16384):
                data.extend(chunk)
                if len(data) > 2_000_000:
                    return b''
            return bytes(data)
    except (OSError, requests.RequestException):
        return b''


def candidates(host):
    if host == 'library-access.sk':
        doc = BeautifulSoup(get(host, '/'), 'html.parser')
        return {urllib.parse.urlsplit(a['href']).hostname for a in
                doc.select('#mirrors_tab a[href^="https://"], #mirrors a[href^="https://"]')}
    body = get(host, '/eapi/info/domains')
    if not body:
        return set()
    data = json.loads(body)
    if data.get('success') != 1:
        return set()
    return {d['domain'] for d in data['domains'][:64]
            if d.get('contentAvailable') is True and d.get('isRedirector') is False}


def works(host):
    doc = BeautifulSoup(get(host, '/s/Tolstoy'), 'html.parser')
    return any(card.select_one('[slot="title"]') and card.get('extension') and
               card.get('download', '').startswith('/dl/') for card in doc.select('z-bookcard'))


def collect():
    now = int(time.time())
    last = {}
    if FEED.exists():
        old = json.loads(base64.b64decode(json.loads(FEED.read_bytes())['payload']))
        last = {h: t for h, t in old['checked'].items() if 0 <= now-t < 14*86400 and HOST.fullmatch(h)}
    sources = list(dict.fromkeys([*SEEDS, *last, 'library-access.sk']))
    votes = collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for host, future in [(h, pool.submit(candidates, h)) for h in sources]:
            try:
                names = {h for h in future.result() if isinstance(h, str) and HOST.fullmatch(h)}
            except (ValueError, TypeError, KeyError, AttributeError):
                names = set()
            print(host, 'candidates', len(names))
            votes.update(names)
        targets = list(dict.fromkeys([*SEEDS, *last, *sorted(h for h in votes if votes[h] >= 2)]))[:16]
        good = [h for h, ok in zip(targets, pool.map(works, targets)) if ok]
    print('Confirmed guest search:', good)
    # Monitor separately. The relay must never vote or enter the regular pool.
    relay_ok = works(GUEST_RELAY)
    print('Guest relay search:', relay_ok)
    pending = [h for h in targets if votes[h] >= 2 and h not in SEEDS and h not in good and h not in last]
    if not good and not pending and FEED.exists():
        raise SystemExit('No confirmed search or quorum. Keeping the last signed list.')
    # Seeds are already shipped in PocketLib. Never mark them checked without cards.
    checked = {h: now for h in good}
    for h, t in last.items():
        checked.setdefault(h, t)
    Path('payload.json').write_text(json.dumps(dict(kind='pocketlib-zlibrary-1', issued=now,
        checked=checked, pending=pending, seeds=SEEDS,
        guest_relay={'host': GUEST_RELAY, 'cards': relay_ok}), separators=(',', ':')), encoding='ascii')


if __name__ == '__main__':
    collect()
