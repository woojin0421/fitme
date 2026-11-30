"""Import public backup ZIPs to Supabase over HTTPS before Render deploy.

Requires the schema in supabase_schema.sql and the private Storage bucket.
No account credentials or private fitting history are present in these ZIPs.
"""

import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zipfile import ZipFile

from config import validate_persistence_config
from services import remote_storage
from services.wardrobe import normalize_upload


def insert(table, value, conflict):
    key = os.environ['SUPABASE_SECRET_KEY']
    url = os.environ['SUPABASE_URL'].rstrip('/')
    req = Request(f'{url}/rest/v1/{quote(table)}?on_conflict={quote(conflict)}',
                  data=json.dumps(value, ensure_ascii=False).encode('utf-8'), method='POST',
                  headers={'apikey': key, 'Content-Type': 'application/json',
                           'Prefer': 'resolution=ignore-duplicates,return=minimal'})
    if not key.startswith('sb_secret_'):
        req.add_header('Authorization', f'Bearer {key}')
    try:
        with urlopen(req, timeout=25):
            pass
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise RuntimeError(f'{table} import failed (HTTP {status}); check SQL schema and secret key') from None


def restore_clothes(path):
    with ZipFile(path) as archive:
        items = json.loads(archive.read('clothes.json').decode('utf-8-sig'))['items']
        names = set(archive.namelist())
        uploaded = [item for item in items if item.get('source') == 'upload']
        for item in uploaded:
            filename, mime = next(((item['id'] + suffix, content_type)
                                   for suffix, content_type in (('.png', 'image/png'),
                                                                 ('.jpg', 'image/jpeg'),
                                                                 ('.webp', 'image/webp'))
                                   if item['id'] + suffix in names), (None, None))
            if filename is None:
                raise RuntimeError(f'Missing image for {item["id"]}')
            try:
                remote_storage.upload(f'clothes/{item["id"]}', archive.read(filename), mime)
            except FileExistsError:
                pass
            clean = normalize_upload(item)
            insert('clothes', {'id': item['id'], 'public': 1,
                               'metadata': json.dumps(clean, ensure_ascii=False),
                               'mime': mime}, 'id')
    print('public_clothes_imported', len(uploaded))


def restore_snaps(path):
    with ZipFile(path) as archive:
        items = json.loads(archive.read('snaps.json').decode('utf-8-sig'))['items']
        for item in items:
            result_id = item['path'].rsplit('/', 1)[-1]
            try:
                remote_storage.upload(f'results/{result_id}.png', archive.read(result_id + '.png'), 'image/png')
            except FileExistsError:
                pass
            insert('snaps', {'result_id': result_id, 'email': 'legacy-archive',
                             'created': int(time.time())}, 'result_id')
            insert('snap_clothes', {'result_id': result_id,
                                    'clothes_json': json.dumps(item.get('clothes', []), ensure_ascii=False)},
                   'result_id')
    print('public_snaps_imported', len(items))


if __name__ == '__main__':
    validate_persistence_config()
    restore_clothes(Path(sys.argv[1]))
    restore_snaps(Path(sys.argv[2]))
