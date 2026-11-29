import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from base64 import urlsafe_b64encode
from email.message import EmailMessage
from urllib.parse import urlencode
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Form, Header, HTTPException
from pydantic import BaseModel, Field

from config import BASE_DIR
from services.storage import get_result_path

router = APIRouter(prefix='/auth', tags=['auth'])
logger = logging.getLogger(__name__)
Style = Literal['casual', 'street', 'minimal', 'dandy', 'amekaji', 'sporty', 'gorpcore']


class EmailInput(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


class VerifyInput(EmailInput):
    code: str = Field(pattern=r'^[0-9]{6}$')
    password: str | None = Field(default=None, min_length=8, max_length=128)


class LoginInput(EmailInput):
    password: str = Field(min_length=8, max_length=128)


class ProfileInput(BaseModel):
    styles: list[Style] = Field(min_length=1, max_length=7)
    name: str | None = Field(default=None, min_length=1, max_length=40)


@contextmanager
def database():
    path = Path(os.getenv('AUTH_DB_PATH', str(BASE_DIR / 'data' / 'auth.sqlite3')))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS codes (
                email TEXT PRIMARY KEY, digest TEXT, issued INTEGER, attempts INTEGER
            );
            CREATE TABLE IF NOT EXISTS mail_budget (issued INTEGER);
            CREATE TABLE IF NOT EXISTS profiles (email TEXT PRIMARY KEY, styles TEXT);
            CREATE TABLE IF NOT EXISTS profile_names (email TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tokens (digest TEXT PRIMARY KEY, email TEXT, expires INTEGER);
            CREATE TABLE IF NOT EXISTS passwords (email TEXT PRIMARY KEY, salt TEXT NOT NULL, digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS login_attempts (email TEXT PRIMARY KEY, started INTEGER, attempts INTEGER);
            CREATE TABLE IF NOT EXISTS snaps (result_id TEXT PRIMARY KEY, email TEXT, created INTEGER);
            CREATE TABLE IF NOT EXISTS snap_clothes (result_id TEXT PRIMARY KEY, clothes_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS fittings (result_id TEXT PRIMARY KEY, email TEXT, created INTEGER);
        """)
        with db:
            db.execute('BEGIN IMMEDIATE')
            yield db
    finally:
        db.close()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_digest(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=3, maxmem=64 * 1024 * 1024).hex()


def issue_session(db, email: str, now: int):
    token = secrets.token_urlsafe(32)
    db.execute('DELETE FROM tokens WHERE expires <= ?', (now,))
    db.execute('INSERT OR IGNORE INTO profiles VALUES (?, ?)', (email, '[]'))
    db.execute('INSERT INTO tokens VALUES (?, ?, ?)', (digest(token), email, now + 30 * 86400))
    styles = db.execute('SELECT styles FROM profiles WHERE email = ?', (email,)).fetchone()[0]
    name = db.execute('SELECT name FROM profile_names WHERE email = ?', (email,)).fetchone()
    return {'token': token, 'email': email, 'styles': json.loads(styles), 'name': name[0] if name else ''}


@router.post('/login')
def login(body: LoginInput):
    email = body.email.lower()
    now = int(time.time())
    with database() as db:
        db.execute('DELETE FROM login_attempts WHERE started <= ?', (now - 900,))
        attempt = db.execute('SELECT attempts FROM login_attempts WHERE email = ?', (email,)).fetchone()
        if attempt and attempt[0] >= 8:
            raise HTTPException(429, '로그인 시도가 너무 많아요. 잠시 후 다시 시도해 주세요.')
        db.execute('INSERT INTO login_attempts VALUES (?, ?, 1) ON CONFLICT(email) DO UPDATE SET attempts = attempts + 1', (email, now))
        record = db.execute('SELECT salt, digest FROM passwords WHERE email = ?', (email,)).fetchone()
    computed = password_digest(body.password, record[0] if record else '00' * 16)
    if not record or not hmac.compare_digest(computed, record[1]):
        raise HTTPException(401, '이메일 또는 비밀번호를 확인해 주세요.')
    with database() as db:
        current = db.execute('SELECT salt, digest FROM passwords WHERE email = ?', (email,)).fetchone()
        if current != record:
            raise HTTPException(401, '이메일 또는 비밀번호를 확인해 주세요.')
        db.execute('DELETE FROM login_attempts WHERE email = ?', (email,))
        return issue_session(db, email, now)


def code_digest(email: str, code: str) -> str:
    key = os.getenv('AUTH_CODE_SECRET', '')
    if len(key) < 32:
        raise HTTPException(503, '이메일 로그인이 아직 설정되지 않았어요.')
    return hmac.new(key.encode(), f'{email}:{code}'.encode(), 'sha256').hexdigest()


@router.post('/email', status_code=202)
def send_code(body: EmailInput):
    key = os.getenv('RESEND_API_KEY', '').strip()
    sender = os.getenv('AUTH_FROM_EMAIL', '').strip()
    gmail = {field: os.getenv('GMAIL_' + field.upper(), '').strip()
             for field in ('client_id', 'client_secret', 'refresh_token')}
    use_gmail = any(gmail.values())
    if not sender or (use_gmail and not all(gmail.values())) or (not use_gmail and not key):
        raise HTTPException(503, '이메일 발송이 아직 설정되지 않았어요.')
    email = body.email.lower()
    code = f'{secrets.randbelow(1_000_000):06d}'
    signature = code_digest(email, code)
    now = int(time.time())
    with database() as db:
        db.execute('DELETE FROM codes WHERE issued < ?', (now - 600,))
        db.execute('DELETE FROM mail_budget WHERE issued < ?', (now - 3600,))
        previous = db.execute('SELECT issued FROM codes WHERE email = ?', (email,)).fetchone()
        if (previous and now - previous[0] < 60) or db.execute('SELECT COUNT(*) FROM mail_budget').fetchone()[0] >= 20:
            raise HTTPException(429, '잠시 후 인증 메일을 다시 요청해 주세요.')
        db.execute('INSERT INTO mail_budget VALUES (?)', (now,))
        db.execute('INSERT OR REPLACE INTO codes VALUES (?, ?, ?, 0)', (email, signature, now))
    request = Request('https://api.resend.com/emails', data=json.dumps({
        'from': sender, 'to': [email], 'subject': '핏미 로그인 인증번호',
        'text': f'핏미 인증번호는 {code}입니다. 10분 안에 입력해 주세요.',
    }).encode(), headers={
        'Authorization': f'Bearer {key}',
        'Content-Type': 'application/json',
        'User-Agent': 'FitMe/1.0',
        'Accept': 'application/json',
    })
    try:
        if use_gmail:
            token_request = Request('https://oauth2.googleapis.com/token', data=urlencode({
                **gmail, 'grant_type': 'refresh_token',
            }).encode())
            with urlopen(token_request, timeout=10) as response:
                access_token = json.load(response)['access_token']
            message = EmailMessage()
            message['From'] = sender
            message['To'] = email
            message['Subject'] = '핏미 로그인 인증번호'
            message.set_content(f'핏미 인증번호는 {code}입니다. 10분 안에 입력해 주세요.')
            request = Request('https://gmail.googleapis.com/gmail/v1/users/me/messages/send',
                              data=json.dumps({'raw': urlsafe_b64encode(message.as_bytes()).decode()}).encode(),
                              headers={'Authorization': f'Bearer {access_token}', 'Content-Type': 'application/json'})
        with urlopen(request, timeout=10):
            pass
    except (URLError, TimeoutError) as error:
        with database() as db:
            db.execute('DELETE FROM codes WHERE email = ? AND digest = ?', (email, signature))
        if isinstance(error, HTTPError):
            logger.warning('%s email delivery rejected (HTTP %s)', 'Gmail' if use_gmail else 'Resend', error.code)
            error.close()
        else:
            logger.warning('Resend email delivery connection failed (%s)', type(error).__name__)
        raise HTTPException(502, '인증 메일을 보내지 못했어요.') from None
    return {'sent': True}


@router.post('/verify')
def verify(body: VerifyInput):
    email = body.email.lower()
    signature = code_digest(email, body.code)
    now = int(time.time())
    with database() as db:
        record = db.execute('SELECT digest, issued, attempts FROM codes WHERE email = ?', (email,)).fetchone()
        if record and now - record[1] <= 600 and record[2] < 5:
            if hmac.compare_digest(record[0], signature):
                db.execute('DELETE FROM codes WHERE email = ?', (email,))
                if body.password is not None:
                    salt = secrets.token_hex(16)
                    db.execute('INSERT OR REPLACE INTO passwords VALUES (?, ?, ?)',
                               (email, salt, password_digest(body.password, salt)))
                    db.execute('DELETE FROM tokens WHERE email = ?', (email,))
                    db.execute('DELETE FROM login_attempts WHERE email = ?', (email,))
                return issue_session(db, email, now)
            db.execute('UPDATE codes SET attempts = attempts + 1 WHERE email = ?', (email,))
    raise HTTPException(401, '인증번호가 틀렸거나 만료됐어요. 필요하면 다시 받아 주세요.')


def session(db, authorization):
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401, '로그인이 필요해요.')
    token = digest(authorization[7:])
    row = db.execute('SELECT email FROM tokens WHERE digest = ? AND expires > ?', (token, int(time.time()))).fetchone()
    if not row:
        raise HTTPException(401, '다시 로그인해 주세요.')
    return token, row[0]


@router.post('/profile')
def update_profile(body: ProfileInput, authorization: str | None = Header(None)):
    styles = list(dict.fromkeys(body.styles))
    with database() as db:
        _, email = session(db, authorization)
        db.execute('UPDATE profiles SET styles = ? WHERE email = ?', (json.dumps(styles), email))
        if body.name and body.name.strip():
            db.execute('INSERT OR REPLACE INTO profile_names VALUES (?, ?)', (email, body.name.strip()))
        row = db.execute('SELECT name FROM profile_names WHERE email = ?', (email,)).fetchone()
    return {'email': email, 'styles': styles, 'name': row[0] if row else ''}


@router.get('/profile')
def get_profile(authorization: str | None = Header(None)):
    with database() as db:
        _, email = session(db, authorization)
        styles = db.execute('SELECT styles FROM profiles WHERE email = ?', (email,)).fetchone()
        name = db.execute('SELECT name FROM profile_names WHERE email = ?', (email,)).fetchone()
    return {'email': email, 'styles': json.loads(styles[0]) if styles else [], 'name': name[0] if name else ''}


@router.post('/logout')
def logout(authorization: str | None = Header(None)):
    with database() as db:
        token, _ = session(db, authorization)
        db.execute('DELETE FROM tokens WHERE digest = ?', (token,))
    return {'ok': True}


class SnapInput(BaseModel):
    result_id: str = Field(pattern=r'^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
    public: bool
    item_ids: list[str] = Field(default_factory=list)


def fitting_owner(authorization: str | None):
    if authorization:
        with database() as db:
            return session(db, authorization)[1]
    return None


def record_fitting(result_id: str, email: str, item_ids: list[str] | None = None):
    with database() as db:
        db.execute('INSERT INTO fittings VALUES (?, ?, ?)', (result_id, email, int(time.time())))
        if item_ids:
            from services import wardrobe
            by_id = {c['id']: c for c in wardrobe.list_clothes()}
            clothes_list = [by_id[i] for i in item_ids if i in by_id]
            if clothes_list:
                _snap_clothes[result_id] = clothes_list
                db.execute('INSERT OR REPLACE INTO snap_clothes VALUES (?, ?)', (result_id, json.dumps(clothes_list)))


@router.get('/fittings')
def list_fittings(authorization: str | None = Header(None)):
    with database() as db:
        _, email = session(db, authorization)
        rows = db.execute("""
            SELECT fittings.result_id, snaps.result_id IS NOT NULL
            FROM fittings LEFT JOIN snaps USING (result_id)
            WHERE fittings.email = ? ORDER BY fittings.created DESC LIMIT 60
        """, (email,)).fetchall()
    return {'items': [f'/results/{result_id}' for result_id, _ in rows],
            'public_items': [f'/results/{result_id}' for result_id, public in rows if public]}


_snap_clothes: dict[str, list[dict]] = {}


@router.get('/snaps')
def list_snaps(authorization: str | None = Header(None)):
    user_key = 'anonymous'
    if authorization:
        try:
            with database() as db:
                _, user_key = session(db, authorization)
        except HTTPException:
            pass
    with database() as db:
        rows = db.execute("""
            SELECT snaps.result_id, snap_clothes.clothes_json
            FROM snaps LEFT JOIN snap_clothes USING (result_id)
            ORDER BY snaps.created DESC LIMIT 60
        """).fetchall()
    items = []
    for rid, clothes_json in rows:
        scores_map = _snap_ratings.get(rid, {})
        scores = list(scores_map.values())
        clothes_list = json.loads(clothes_json) if clothes_json else _snap_clothes.get(rid, [])
        items.append({
            'path': f'/results/{rid}',
            'clothes': clothes_list,
            'rating': round(sum(scores) / len(scores), 1) if scores else 0,
            'rating_count': len(scores),
            'my_rating': scores_map.get(user_key),
        })
    return {'items': items}


@router.post('/snaps')
def share_snap(body: SnapInput, authorization: str | None = Header(None)):
    with database() as db:
        _, email = session(db, authorization)
        owner = db.execute('SELECT email FROM fittings WHERE result_id = ?', (body.result_id,)).fetchone()
        if owner != (email,):
            raise HTTPException(404, '내 계정의 피팅만 게시할 수 있어요.')
        if body.public:
            get_result_path(body.result_id)
            db.execute('INSERT OR IGNORE INTO snaps VALUES (?, ?, ?)', (body.result_id, email, int(time.time())))
            ids = getattr(body, 'item_ids', None) or []
            if ids:
                from services import wardrobe
                by_id = {c['id']: c for c in wardrobe.list_clothes()}
                clothes_list = [by_id[i] for i in ids if i in by_id]
                _snap_clothes[body.result_id] = clothes_list
                db.execute('INSERT OR REPLACE INTO snap_clothes VALUES (?, ?)', (body.result_id, json.dumps(clothes_list)))
        else:
            db.execute('DELETE FROM snaps WHERE result_id = ? AND email = ?', (body.result_id, email))
    return {'ok': True}


_snap_ratings: dict[str, dict[str, int]] = {}


@router.post('/snaps/rate')
def rate_snap(result_id: str = Form(...), rating: int = Form(..., ge=1, le=5), authorization: str | None = Header(None)):
    user_key = 'anonymous'
    if authorization:
        try:
            with database() as db:
                _, user_key = session(db, authorization)
        except HTTPException:
            pass
    scores = _snap_ratings.setdefault(result_id, {})
    scores[user_key] = rating
    values = list(scores.values())
    return {'ok': True, 'score': round(sum(values) / len(values), 1), 'count': len(values)}
