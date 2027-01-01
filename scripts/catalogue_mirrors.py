"""Probe public search results only. No account or book downloads."""
import concurrent.futures
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urljoin, quote
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup

OPDS = '/opds/search?searchType=books&searchTerm=' + quote('история')
SITES = {
    'flibusta': (OPDS, ['flibusta.is', 'flibusta.site']),
    'coollib': (OPDS, ['coollib.in', 'coollib.net', 'coollib.com']),
    'rulit': ('/books/all/1/date?access=1&search=Tolstoy', ['www.rulit.me', 'rulit.me']),
    'gutenberg': ('/ebooks/search.opds/?query=Tolstoy', ['www.gutenberg.org']),
}


def probe(host):
    url = 'https://' + host + path
    try:
        with requests.get(url, timeout=(6, 18), stream=True, allow_redirects=False,
                          headers={'User-Agent': 'PocketLibrary/0.5 (OPDS reader)'}) as response:
            if response.status_code != 200:
                print(host, response.status_code)
                return False
            body = bytearray()
            for chunk in response.iter_content(16384):
                body.extend(chunk)
                if len(body) > 2_000_000:
                    return False
        if source == 'rulit':
            doc = BeautifulSoup(bytes(body), 'html.parser')
            links = [urlsplit(urljoin(url,a['href'])) for a in doc.select('a[href]')]
            ok = any(u.scheme == 'https' and u.netloc == host and
                     re.fullmatch(r'/books/[^/]+-download-\d+\.html', u.path) for u in links)
        else:
            if b'<!DOCTYPE' in body:
                return False
            root = ET.fromstring(body)
            if root.tag != '{http://www.w3.org/2005/Atom}feed':
                return False
            cards = set()
            for entry in root.findall('{*}entry'):
                title = entry.findtext('{*}title')
                for link in entry.findall('{*}link'):
                    href = link.get('href')
                    if not title or not href:
                        continue
                    if source == 'gutenberg' or 'acquisition' in link.get('rel','') or '/b/' in href:
                        cards.add((urlsplit(href).path, title.strip()))
            print(host, 'book links:', len(cards), 'entries:', len(root.findall('{*}entry')))
            return cards
        print(host, 'search cards:', ok)
        return ok
    except (requests.RequestException, ET.ParseError, ValueError) as error:
        print(host, type(error).__name__)
        return False


if __name__ == '__main__':
    source = sys.argv[1]
    path, hosts = SITES[source]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(zip(hosts, pool.map(probe, hosts)))
    good = [h for h in hosts if results[h]]
    # Candidates can be monitored without becoming trusted app endpoints.
    if source == 'coollib':
        trusted = []
        for h in good:
            common = max((len({title for _, title in results[h] & results[b]})
                          for b in good if b != h), default=0)
            print(h, 'titles with matching book paths:', common)
            if common >= 3 or h == hosts[0]:
                trusted.append(h)
        good = trusted
    if source == 'rulit':
        good = [h for h in good if h == hosts[0]]
    if not good:
        sys.exit('No confirmed search, retaining the previous result')
    now = int(time.time())
    Path('payload.json').write_text(json.dumps(dict(kind='pocketlib-'+source+'-1',
        issued=now, checked=dict.fromkeys(good, now)), separators=(',', ':')), encoding='ascii')
