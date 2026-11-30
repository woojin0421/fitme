"""Run locally to export your own FitMe profile and fitting images.

Prompts for credentials in the terminal. Password and bearer token are never
written to the backup file. Back up each account separately before redeploying.
"""

import getpass
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile


API = 'https://fitme-api-1szc.onrender.com'


def request(path, token=None, body=None):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    if body is not None:
        headers['Content-Type'] = 'application/json'
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(API + path, headers=headers, data=data), timeout=45) as response:
            return response.read()
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise RuntimeError(f'FitMe {path} returned HTTP {status}') from None


def backup(email, password, destination):
    login = json.loads(request('/auth/login', body={'email': email, 'password': password}))
    token = login['token']
    profile = json.loads(request('/auth/profile', token))
    fittings = json.loads(request('/auth/fittings', token))
    paths = fittings['items']
    if len(paths) >= 60:
        print('Warning: the server limits this list to 60 results.', file=sys.stderr)
    with ZipFile(destination, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('profile.json', json.dumps(profile, ensure_ascii=False))
        archive.writestr('fittings.json', json.dumps(fittings, ensure_ascii=False))
        for index, path in enumerate(paths, 1):
            result_id = path.rsplit('/', 1)[-1]
            archive.writestr(f'{result_id}.png', request(path, token))
            print(f'Saved fitting {index}/{len(paths)}')
    print('Saved profile and', len(paths), 'fittings to', destination)


if __name__ == '__main__':
    email = input('Account email: ').strip().lower()
    password = getpass.getpass('Password (not saved): ')
    if not email or not password:
        raise SystemExit('Email and password are required')
    destination = Path(__file__).resolve().parents[2] / 'render_private_backup.zip'
    backup(email, password, destination)
