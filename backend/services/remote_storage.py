"""Server-only access to the private Supabase Storage bucket."""

import os
import json
from config import BASE_DIR  # Load local .env before reading storage settings.
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


def enabled():
    return bool(os.getenv('SUPABASE_URL', '').strip())


def configured():
    return enabled() and bool(os.getenv('SUPABASE_SECRET_KEY', '').strip())


def _request(path, method='GET', data=None, mime=None):
    url = os.getenv('SUPABASE_URL', '').rstrip('/')
    key = os.getenv('SUPABASE_SECRET_KEY', '').strip()
    if not url or not key:
        raise RuntimeError('Supabase Storage URL and secret key are required')
    bucket = os.getenv('SUPABASE_BUCKET', 'fitme-images').strip()
    resource = 'object/authenticated' if method == 'GET' else 'object'
    uri = f'{url}/storage/v1/{resource}/{quote(bucket, safe="")}/{quote(path, safe="/")}'
    headers = {'apikey': key}
    if not key.startswith('sb_secret_'):
        headers['Authorization'] = f'Bearer {key}'
    if mime:
        headers['Content-Type'] = mime
    request = Request(uri, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=35) as response:
            return response.read()
    except HTTPError as exc:
        status = exc.code
        try:
            details = json.loads(exc.read())
        except (ValueError, OSError):
            details = {}
        exc.close()
        if method == 'GET' and (status == 404 or details.get('statusCode') in (404, '404')):
            raise FileNotFoundError(path) from None
        if method == 'POST' and details.get('statusCode') in (409, '409'):
            raise FileExistsError(path) from None
        raise RuntimeError(f'Supabase Storage {method} failed (HTTP {status})') from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f'Supabase Storage {method} unavailable') from exc


def upload(path, data, mime):
    _request(path, method='POST', data=data, mime=mime)


def download(path):
    return _request(path)
