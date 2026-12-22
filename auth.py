from datetime import datetime, timedelta, timezone
from functools import wraps
import hashlib
import os
import secrets
import time
import jwt
from flask import abort, flash, g, jsonify, redirect, request, url_for
from db import query

# Signed out tokens: each token id (jti) mapped to its expiry time. Kept in memory, so a Flask restart clears it.
revoked = {}


# Short fingerprint of the bcrypt hash. A new password gives a new fingerprint, so all older tokens stop working.
def fingerprint(password_hash):
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


# Make a signed login token (JWT) valid for one hour, with the user id, role, a unique id (jti) and the password fingerprint.
def issue_token(user_id, password_hash, role):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {'sub': str(user_id), 'role': role, 'iat': now, 'exp': now + timedelta(hours=1),
         'jti': secrets.token_hex(8), 'pwd': fingerprint(password_hash)},
        os.environ['JWT_SECRET'], algorithm='HS256')
    

# Get the token from the Bearer header (API clients), or else from the cookie (browsers).
def read_token():
    header = request.headers.get('Authorization', '')
    if header.startswith('Bearer '):
        return header[7:]
    return request.cookies.get('token')


# Check the signature, expiry, algorithm and required claims. Any problem returns (None, None).
def decode(token):
    try:
        claims = jwt.decode(token, os.environ['JWT_SECRET'], algorithms=['HS256'],
                            options={'require': ['sub', 'iat', 'exp', 'jti', 'pwd']})
        return claims, int(claims['sub'])
    except (jwt.PyJWTError, ValueError, TypeError):
        return None, None


# Return the signed in user, or None if the token is fake, expired, signed out, the account is not ACTIVE or the password changed.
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


# Sign out: remember this token id until it would expire, and forget entries that already expired.
def revoke(token):
    claims, _ = decode(token or '')
    if claims:
        now = time.time()
        for jti in [j for j, exp in revoked.items() if exp < now]:
            del revoked[jti]
        revoked[claims['jti']] = claims['exp']


# The signed in user for web pages, looked up once per request and cached in g.
def current_user():
    if 'me' not in g:
        g.me = load_user(request.cookies.get('token'))
    return g.me


# For API routes: answer 401 in JSON when there is no valid token.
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


# For web pages: send signed out visitors to the sign in page, and back here afterwards.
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

# For admin pages: require sign in first, then answer 403 unless the role is ADMIN.
def page_admin_required(view):
    @wraps(view)
    @page_login_required
    def wrapped(*args, **kwargs):
        if g.user['role'] != 'ADMIN':
            abort(403)
        return view(*args, **kwargs)
    return wrapped
