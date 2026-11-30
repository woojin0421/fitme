"""Import a user's own export after backup_private_fittings.py completes.

The API doesn't expose existing password hashes; the user must set a new
password using email verification after migration.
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
from tools.restore_via_https import insert


def claim_public_snap(result_id, email):
    key = os.environ['SUPABASE_SECRET_KEY']
    url = os.environ['SUPABASE_URL'].rstrip('/')
    req = Request(f'{url}/rest/v1/snaps?result_id=eq.{quote(result_id)}',
                  data=json.dumps({'email': email}).encode(), method='PATCH',
                  headers={'apikey': key, 'Content-Type': 'application/json',
                           'Prefer': 'return=minimal'})
    if not key.startswith('sb_secret_'):
        req.add_header('Authorization', f'Bearer {key}')
    try:
        with urlopen(req, timeout=25):
            pass
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise RuntimeError(f'Snap owner update failed (HTTP {status})') from None


def restore(path):
    validate_persistence_config()
    with ZipFile(path) as archive:
        profile = json.loads(archive.read('profile.json'))
        fitting = json.loads(archive.read('fittings.json'))
        email = profile['email'].strip().lower()
        insert('profiles', {'email': email, 'styles': json.dumps(profile.get('styles', []))}, 'email')
        if profile.get('name'):
            insert('profile_names', {'email': email, 'name': profile['name']}, 'email')
        public = set(fitting.get('public_items', []))
        paths = fitting.get('items', [])
        for path in paths:
            result_id = path.rsplit('/', 1)[-1]
            try:
                remote_storage.upload(f'results/{result_id}.png', archive.read(result_id + '.png'), 'image/png')
            except FileExistsError:
                pass
            insert('fittings', {'result_id': result_id, 'email': email,
                                'created': int(time.time())}, 'result_id')
            if path in public:
                claim_public_snap(result_id, email)
    print('profile_imported_and_fittings_restored', len(paths))
    print('password_reset_via_email_required', email)


if __name__ == '__main__':
    restore(Path(sys.argv[1]))
