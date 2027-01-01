"""Refresh LibGen catalogue origins from the site's alternative domains line."""
import base64
import collections
import concurrent.futures
import json
import ipaddress
import socket
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import requests


def get(host, path):
    if not HOST.fullmatch(host):
        return b''
    try:
        if any(not ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)):
            return b''
        with requests.get('https://' + host + path, timeout=(6, 12), stream=True,
                          allow_redirects=False, headers={'User-Agent': 'PocketLibrary/0.5 (OPDS reader)'}) as r:
            print(host, path.split('?')[0], r.status_code, r.headers.get('Content-Type', '')[:60])
            if r.status_code != 200:
                return b''
            body = bytearray()
            for part in r.iter_content(16384):
                body.extend(part)
                if len(body) > 2_000_000:
                    return b''
            return bytes(body)
    except (OSError, requests.RequestException) as error:
        print(host, type(error).__name__)
        return b''

HOST = re.compile(r'libgen\.[a-z]{2,12}')
SEEDS = ['libgen.li', 'libgen.la', 'libgen.bz', 'libgen.gl', 'libgen.vg']
FEED = Path('libgen-mirrors.json')


def alternatives(host):
    page = BeautifulSoup(get(host, '/'), 'html.parser')
    live, retired = set(), set()
    for header in page.find_all('h6'):
        if 'alternative domains' not in header.get_text().lower():
            continue
        for tag in header.find_all('a', href=True):
            try:
                url = urlsplit(tag['href'])
            except ValueError:
                continue
            if url.scheme == 'https' and HOST.fullmatch(url.netloc) and url.path in ('', '/') and not url.query and not url.fragment:
                (retired if tag.find_parent(['s', 'strike', 'del']) else live).add(url.netloc)
    return live - retired, retired


def search(host):
    page = BeautifulSoup(get(host, '/index.php?req=Tolstoy&objects%5B%5D=f&topics%5B%5D=r&topics%5B%5D=f&topics%5B%5D=l'), 'html.parser')
    return any(row.select_one('a[href*="edition.php?id="]') and row.select_one('a[href*="ads.php?md5="]')
               for row in page.select('#tablelibgen tr'))


def main():
    now = int(time.time())
    old = {}
    if FEED.exists():
        payload = json.loads(base64.b64decode(json.loads(FEED.read_bytes())['payload']))
        old = {h: t for h, t in payload['checked'].items() if HOST.fullmatch(h) and 0 <= now-t < 14*86400}
    votes, retired = collections.Counter(), collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for active, removed in pool.map(alternatives, sorted(set(SEEDS) | set(old))):
            votes.update(active)
            retired.update(removed)
        excluded = sorted(h for h in retired if retired[h] >= 2 and retired[h] > votes[h])[:16]
        hosts = [h for h in dict.fromkeys([*SEEDS, *old, *sorted(votes)])
                 if h not in excluded and (h in SEEDS or h in old or votes[h] >= 2)][:16]
        checked = {h: now for h, ok in zip(hosts, pool.map(search, hosts)) if ok}
    print('Search returned cards:', sorted(checked), 'Retired:', excluded)
    if not checked:
        raise SystemExit('Keeping previous list: no live search confirmed')
    for host in hosts:
        if host in old:
            checked.setdefault(host, old[host])
    Path('payload.json').write_text(json.dumps(dict(kind='pocketlib-libgen-1', issued=now,
        checked=checked, retired=excluded), separators=(',', ':')), encoding='ascii')


if __name__ == '__main__':
    main()
