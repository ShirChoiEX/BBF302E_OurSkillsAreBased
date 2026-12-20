from datetime import datetime, timedelta, timezone
from functools import wraps
import hashlib
import os
import secrets
import time
import jwt
from flask import abort, flash, g, jsonify, redirect, request, url_for
from db import query

revoked = {}


def fingerprint(password_hash):
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def issue_token(user_id, password_hash, role):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {'sub': str(user_id), 'role': role, 'iat': now, 'exp': now + timedelta(hours=1),
         'jti': secrets.token_hex(8), 'pwd': fingerprint(password_hash)},
        os.environ['JWT_SECRET'], algorithm='HS256')


def read_token():
    header = request.headers.get('Authorization', '')
    if header.startswith('Bearer '):
        return header[7:]
    return request.cookies.get('token')


def decode(token):
    try:
        claims = jwt.decode(token, os.environ['JWT_SECRET'], algorithms=['HS256'],
                            options={'require': ['sub', 'iat', 'exp', 'jti', 'pwd']})
        return claims, int(claims['sub'])
    except (jwt.PyJWTError, ValueError, TypeError):
        return None, None


def load_user(token):
    if not token:
        return None
    claims, user_id = decode(token)
    if not claims or claims['jti'] in revoked:
        return None
    user = query("SELECT u.user_id,u.username,u.full_name,u.email,u.role,u.password_hash,p.profile_image_url "
                 "FROM `User` u LEFT JOIN UserProfile p ON p.user_id=u.user_id "
                 "WHERE u.user_id=%s AND u.status='ACTIVE'", (user_id,), one=True)
    if user is None or fingerprint(user.pop('password_hash')) != claims['pwd']:
        return None
    return user


def revoke(token):
    claims, _ = decode(token or '')
    if claims:
        now = time.time()
        for jti in [j for j, exp in revoked.items() if exp < now]:
            del revoked[jti]
        revoked[claims['jti']] = claims['exp']


def current_user():
    if 'me' not in g:
        g.me = load_user(request.cookies.get('token'))
    return g.me


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        token = read_token()
        if not token:
            return jsonify(error='Bearer token required.'), 401
        user = load_user(token)
        if user is None:
            return jsonify(error='Invalid or expired token, or inactive account.'), 401
        g.user = user
        return view(*args, **kwargs)
    return wrapped


def page_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            flash('Please sign in to continue.', 'info')
            return redirect(url_for('accounts.login', next=request.path))
        g.user = user
        return view(*args, **kwargs)
    return wrapped


def page_admin_required(view):
    @wraps(view)
    @page_login_required
    def wrapped(*args, **kwargs):
        if g.user['role'] != 'ADMIN':
            abort(403)
        return view(*args, **kwargs)
    return wrapped
