"""Collect independently, then publish a bundle of independently signed lists."""
import base64
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

SOURCES = ('zlibrary', 'libgen', 'flibusta', 'coollib', 'rulit', 'gutenberg')
WORK = Path(os.environ['RUNNER_TEMP']) / 'pocketlib-mirrors'
BUNDLE = Path('mirrors.json')


def collect(source):
    folder = WORK / source
    folder.mkdir(parents=True)
    old = Path(source + '-mirrors.json')
    if old.exists():
        shutil.copyfile(old, folder / old.name)
    script = Path(__file__).with_name(source + '_mirrors.py')
    if not script.exists():
        script = script.with_name('catalogue_mirrors.py')
    proc = subprocess.run([sys.executable, '-B', str(script.resolve()), source],
                          cwd=folder, timeout=105, check=False)
    if proc.returncode:
        return False
    raw = (folder / 'payload.json').read_bytes()
    obj = json.loads(raw)
    if len(raw) > 8192 or obj['kind'] != 'pocketlib-' + source + '-1':
        return False
    (WORK / (source + '.json')).write_bytes(raw)
    return True


def collect_all():
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        tasks = {s: pool.submit(collect, s) for s in SOURCES}
        for s, task in tasks.items():
            try:
                if task.result():
                    print(s, 'updated')
                    continue
            except Exception as error:
                print(s, type(error).__name__)
            print('::warning::' + s + ' unavailable. Previous data retained if present.')


def publish():
    bundle = json.loads(BUNDLE.read_bytes()) if BUNDLE.exists() else {}
    changed = 0
    for s in SOURCES:
        legacy = Path(s + '-mirrors.json')
        if legacy.exists() and s not in bundle:
            bundle[s] = json.loads(legacy.read_bytes())
        path = WORK / (s + '.json')
        if not path.exists():
            continue
        raw = path.read_bytes()
        if s in bundle:
            old = json.loads(base64.b64decode(bundle[s]['payload']))
            if json.loads(raw)['issued'] <= old['issued']:
                continue
        sig = subprocess.check_output(['openssl','pkeyutl','-sign','-rawin','-inkey',
            '/dev/stdin','-in',str(path)], input=os.environ['SIGNING_KEY'].encode())
        bundle[s] = dict(payload=base64.b64encode(raw).decode(), signature=base64.b64encode(sig).decode())
        if s in ('zlibrary','libgen'):
            legacy.write_text(json.dumps(bundle[s]), encoding='ascii')
        changed += 1
    if not changed:
        sys.exit('All lists retained, nothing to publish')
    BUNDLE.write_text(json.dumps(bundle, separators=(',', ':')), encoding='ascii')


if __name__ == '__main__':
    {'collect': collect_all, 'publish': publish}[sys.argv[1]]()

