"""JWT verification shared by protected routes; login can call issue_token."""
from datetime import datetime, timedelta, timezone
from functools import wraps
import os
import jwt
from flask import g, jsonify, request
from db import query


def issue_token(user_id):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {'sub': str(user_id), 'iat': now, 'exp': now + timedelta(hours=1)},
        os.environ['JWT_SECRET'], algorithm='HS256')


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        header = request.headers.get('Authorization', '')
        if not header.startswith('Bearer '):
            return jsonify(error='Bearer token required.'), 401
        try:
            claims = jwt.decode(header[7:], os.environ['JWT_SECRET'],
                                algorithms=['HS256'], options={'require': ['sub', 'iat', 'exp']})
            user_id = int(claims['sub'])
            if user_id < 1:
                raise ValueError('Invalid user ID')
        except (jwt.PyJWTError, ValueError, TypeError):
            return jsonify(error='Invalid or expired token.'), 401
        user = query("SELECT user_id, role FROM `User` WHERE user_id=%s AND status='ACTIVE'",
                     (user_id,), one=True)
        if user is None:
            return jsonify(error='Active account required.'), 401
        g.user = user
        return view(*args, **kwargs)
    return wrapped
