"""Milestone 3: basic skill-exchange flow using Flask and raw MySQL queries."""
import os
import secrets
from datetime import datetime, timezone
from functools import wraps

import bcrypt
from flask import Flask, abort, g, jsonify, render_template, request
from mysql.connector import Error
from werkzeug.exceptions import HTTPException
from db import get_db, query, execute, close_db
from auth import login_required, issue_token
from messaging import messaging

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('JWT_SECRET', secrets.token_hex(32))
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024
app.teardown_appcontext(close_db)
app.register_blueprint(messaging)


from flask import render_template_string


def body():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, 'A JSON object is required.')
    return data


def text(data, key, maximum, required=True):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        abort(400, f'Invalid {key}.')
    return value.strip()


def integer(value, name='id'):
    if isinstance(value, bool):
        abort(400, f'Invalid {name}.')
    try:
        number = int(value)
    except (ValueError, TypeError):
        abort(400, f'Invalid {name}.')
    if str(number) != str(value) or number < 1:
        abort(400, f'Invalid {name}.')
    return number


def page(limit=20):
    number = integer(request.args.get('page', '1'), 'page')
    return limit, (min(number, 10000) - 1) * limit


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user['role'] != 'ADMIN':
            abort(403, 'Administrator access is required.')
        return view(*args, **kwargs)
    return wrapped


def conversation_for_member(cid):
    row = query('SELECT * FROM Conversation WHERE conversation_id=%s FOR UPDATE', (cid,), one=True)
    if not row:
        abort(404, 'Conversation not found.')
    if g.user['user_id'] not in (row['user_low_id'], row['user_high_id']):
        abort(403, 'You are not a participant.')
    return row


def exchange_for_member(rid):
    row = query('SELECT * FROM ExchangeRequest WHERE request_id=%s FOR UPDATE', (rid,), one=True)
    if not row:
        abort(404, 'Exchange not found.')
    if g.user['user_id'] not in (row['requester_id'], row['recipient_id']):
        abort(403, 'You are not a participant.')
    return row


@app.errorhandler(HTTPException)
def http_error(error):
    return jsonify(error=error.description), error.code


@app.errorhandler(Error)
def database_error(error):
    app.logger.error('MySQL error number %s', error.errno)
    if error.errno in (1062, 1451, 1452, 3819):
        return jsonify(error='Operation conflicts with database constraints.'), 409
    return jsonify(error='Database operation failed.'), 503


@app.get('/health')
def health():
    return jsonify(query('SELECT DATABASE() AS database_name, COUNT(*) AS user_count FROM `User`', one=True))


@app.get('/')
def index():
    rows=query('''SELECT s.skill_name,s.category,COUNT(us.user_skill_id) AS offers
        FROM Skill s
        LEFT JOIN (UserSkill us INNER JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
            ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE GROUP BY s.skill_id,s.skill_name,s.category
        ORDER BY s.skill_name''')
    return render_template_string('''<!doctype html><html lang="en"><meta charset="utf-8">
        <title>Our Skills Are Based</title><body>
        <h1>Skill Exchange Platform</h1><p>MySQL + Flask milestone demo</p>
        <p><a href="/health">Database connection check</a> |
        <a href="/api/skills">Skills JSON query</a></p>
        <table><thead><tr><th>Skill</th><th>Category</th><th>Active offers</th></tr></thead>
        <tbody>{% for row in rows %}<tr><td>{{ row.skill_name }}</td>
        <td>{{ row.category }}</td><td>{{ row.offers }}</td></tr>{% endfor %}</tbody></table>
        </body></html>''',rows=rows)


@app.get('/api/skills')
def skills():
    search=request.args.get('q','').strip()
    # Parameters keep user input separate from SQL.
    return jsonify(query('''
        SELECT s.skill_id,s.skill_name,s.category,COUNT(us.user_skill_id) AS offer_count
        FROM Skill s
        LEFT JOIN (UserSkill us INNER JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
            ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE AND s.skill_name LIKE %s
        GROUP BY s.skill_id,s.skill_name,s.category ORDER BY s.skill_name
    ''',('%'+search+'%',)))


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5001, debug=False)
