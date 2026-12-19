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
from queries import POPULAR_USERS, RECOMMENDATIONS
from auth import login_required, issue_token
from messaging import messaging

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('JWT_SECRET', secrets.token_hex(32))
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024
app.teardown_appcontext(close_db)
app.register_blueprint(messaging)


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


def wants_json():
    return request.path.startswith('/api/') or request.path == '/health'


@app.errorhandler(HTTPException)
def http_error(error):
    if wants_json():
        return jsonify(error=error.description), error.code
    return render_template('message.html', title=error.name, text=error.description,
                           link='/', link_text='Go to the home page'), error.code


@app.errorhandler(Error)
def database_error(error):
    app.logger.error('MySQL error number %s', error.errno)
    conflict = error.errno in (1062, 1451, 1452, 3819)
    status = 409 if conflict else 503
    message = 'Operation conflicts with database constraints.' if conflict else 'Database operation failed.'
    if wants_json():
        return jsonify(error=message), status
    return render_template('message.html', title='That did not work', text=message + ' Nothing was saved.',
                           link='/', link_text='Go to the home page'), status


@app.get('/health')
def health():
    return jsonify(query('SELECT DATABASE() AS database_name, COUNT(*) AS user_count FROM `User`', one=True))


BROWSE_SORTS = {'newest': 'newest DESC', 'rating': 'rating IS NULL, rating DESC, newest DESC'}
BROWSE_PEOPLE = '''
    SELECT u.user_id, u.full_name, p.bio, p.profile_image_url,
           GROUP_CONCAT(s.skill_name ORDER BY s.skill_name SEPARATOR '|') AS offers,
           (SELECT GROUP_CONCAT(s2.skill_name ORDER BY s2.skill_name SEPARATOR ', ')
              FROM UserSkill l JOIN Skill s2 ON s2.skill_id = l.skill_id
             WHERE l.user_id = u.user_id AND l.skill_type = 'LEARN' AND l.is_active = TRUE AND s2.is_active = TRUE) AS wants,
           (SELECT ROUND(AVG(r.rating), 1) FROM Review r WHERE r.reviewed_user_id = u.user_id) AS rating,
           MAX(us.created_at) AS newest
    FROM `User` u
    JOIN UserProfile p ON p.user_id = u.user_id
    JOIN UserSkill us ON us.user_id = u.user_id AND us.skill_type = 'OFFER' AND us.is_active = TRUE
    JOIN Skill s ON s.skill_id = us.skill_id AND s.is_active = TRUE
    WHERE u.status = 'ACTIVE'
      AND (%s = 0 OR u.user_id IN (SELECT user_id FROM UserSkill WHERE skill_id = %s AND skill_type = 'OFFER' AND is_active = TRUE))
    GROUP BY u.user_id, p.user_id
    HAVING %s = '' OR offers LIKE %s OR u.full_name LIKE %s OR p.bio LIKE %s'''


@app.get('/')
def index():
    rows = query('''SELECT s.skill_id,s.skill_name,s.category,COUNT(us.user_skill_id) AS offer_count
        FROM Skill s LEFT JOIN (UserSkill us JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
        ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE GROUP BY s.skill_id ORDER BY s.category,s.skill_name''')
    q = request.args.get('q', '').strip()[:100]
    skill = request.args.get('skill', '')
    skill = int(skill) if skill.isdigit() and len(skill) < 10 else 0
    sort = request.args.get('sort', 'newest')
    sort = sort if sort in BROWSE_SORTS else 'newest'
    number = request.args.get('page', '1')
    number = int(number) if number.isdigit() and 0 < int(number) < 1000 else 1
    like = '%' + q + '%'
    people = query(BROWSE_PEOPLE + ' ORDER BY ' + BROWSE_SORTS[sort] + ' LIMIT 10 OFFSET %s',
                   (skill, skill, q, like, like, like, (number - 1) * 9))
    return render_template('index.html', skills=rows, people=people[:9], more=len(people) > 9,
                           page=number, q=q, skill=skill, sort=sort)


@app.get('/console')
def console():
    return render_template('console.html')


@app.post('/api/register')
def register():
    data = body()
    email = text(data, 'email', 254).lower()
    username = text(data, 'username', 50)
    name = text(data, 'full_name', 100)
    password = text(data, 'password', 100)
    if '@' not in email or not 8 <= len(password.encode()) <= 72:
        abort(400, 'Provide an email and a password of 8–72 bytes.')
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    uid, _ = execute('INSERT INTO `User` (email,username,password_hash,full_name) VALUES (%s,%s,%s,%s)',
                     (email, username, hashed, name))
    execute('INSERT INTO UserProfile (user_id) VALUES (%s)', (uid,))
    get_db().commit()
    return jsonify(user_id=uid, status='PENDING', message='Account created. Email verification delivery remains pending implementation.'), 201


@app.post('/api/login')
def login():
    data = body()
    identifier = text(data, 'identifier', 254)
    password = text(data, 'password', 100)
    matches = query('SELECT user_id,password_hash,role,status FROM `User` WHERE email=%s OR username=%s',
                    (identifier, identifier))
    user = matches[0] if len(matches) == 1 else None
    if len(password.encode()) > 72 or not user or user['status'] != 'ACTIVE':
        abort(401, 'Invalid credentials or inactive account.')
    if not bcrypt.checkpw(password.encode(), user['password_hash'].encode()):
        abort(401, 'Invalid credentials or inactive account.')
    execute('UPDATE `User` SET last_active_at=UTC_TIMESTAMP() WHERE user_id=%s', (user['user_id'],))
    get_db().commit()
    token = issue_token(user['user_id'])
    return jsonify(token=token, user_id=user['user_id'], role=user['role'])


@app.get('/api/skills')
def skills():
    keyword = request.args.get('q', '')[:100]
    return jsonify(query('''SELECT s.skill_id,s.skill_name,s.category,COUNT(us.user_skill_id) AS offer_count
        FROM Skill s LEFT JOIN (UserSkill us JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
        ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE AND s.skill_name LIKE %s GROUP BY s.skill_id ORDER BY s.skill_name''',
        ('%' + keyword + '%',)))


@app.get('/api/users/<int:uid>')
def public_profile(uid):
    profile = query('''SELECT u.user_id,u.username,u.full_name,p.bio,p.profile_image_url,
        (SELECT AVG(rating) FROM Review WHERE reviewed_user_id=u.user_id) AS average_rating,
        (SELECT COUNT(*) FROM Review WHERE reviewed_user_id=u.user_id) AS review_count
        FROM `User` u LEFT JOIN UserProfile p USING (user_id)
        WHERE u.user_id=%s AND u.status='ACTIVE' ''', (uid,), one=True)
    if not profile:
        abort(404, 'Active profile not found.')
    profile['listings'] = query('''SELECT us.user_skill_id,s.skill_name,us.skill_type,us.proficiency,us.description
        FROM UserSkill us JOIN Skill s USING(skill_id)
        WHERE us.user_id=%s AND us.is_active=TRUE AND s.is_active=TRUE''', (uid,))
    profile['reviews'] = query('''SELECT review_id,reviewer_id,rating,comment,created_at
        FROM Review WHERE reviewed_user_id=%s ORDER BY created_at DESC LIMIT 20''', (uid,))
    return jsonify(profile)


@app.route('/api/me/profile', methods=['GET', 'PATCH'])
@login_required
def own_profile():
    uid = g.user['user_id']
    if request.method == 'PATCH':
        data = body()
        fields = {'bio': 5000, 'profile_image_url': 500, 'contact_email': 254, 'contact_phone': 30}
        changes = {key: text(data, key, maximum, False) for key, maximum in fields.items() if key in data}
        if not changes:
            abort(400, 'No editable profile fields were supplied.')
        execute('UPDATE UserProfile SET ' + ','.join(key + '=%s' for key in changes) + ' WHERE user_id=%s',
                tuple(changes.values()) + (uid,))
        get_db().commit()
    return jsonify(query('SELECT * FROM UserProfile WHERE user_id=%s', (uid,), one=True))


@app.post('/api/listings')
@login_required
def create_listing():
    data = body()
    sid = integer(data.get('skill_id'), 'skill_id')
    kind = data.get('skill_type')
    level = data.get('proficiency', 'BEGINNER')
    if kind not in ('OFFER', 'LEARN') or level not in ('BEGINNER', 'INTERMEDIATE', 'ADVANCED'):
        abort(400, 'Invalid listing type or proficiency.')
    if not query('SELECT skill_id FROM Skill WHERE skill_id=%s AND is_active=TRUE', (sid,), one=True):
        abort(404, 'Active skill not found.')
    # Reactivate a previous listing instead of creating a duplicate.
    old = query('SELECT user_skill_id,is_active FROM UserSkill WHERE user_id=%s AND skill_id=%s AND skill_type=%s FOR UPDATE',
                (g.user['user_id'], sid, kind), one=True)
    description = text(data, 'description', 5000, False)
    if old and old['is_active']:
        abort(409, 'This listing already exists.')
    if old:
        lid = old['user_skill_id']
        execute('UPDATE UserSkill SET is_active=TRUE,proficiency=%s,description=%s WHERE user_skill_id=%s', (level, description, lid))
    else:
        lid, _ = execute('INSERT INTO UserSkill (user_id,skill_id,skill_type,proficiency,description) VALUES (%s,%s,%s,%s,%s)',
                         (g.user['user_id'], sid, kind, level, description))
    get_db().commit()
    return jsonify(user_skill_id=lid), 201


@app.route('/api/listings/<int:lid>', methods=['PATCH', 'DELETE'])
@login_required
def edit_listing(lid):
    listing = query('SELECT user_id FROM UserSkill WHERE user_skill_id=%s FOR UPDATE', (lid,), one=True)
    if not listing:
        abort(404, 'Listing not found.')
    if listing['user_id'] != g.user['user_id']:
        abort(403, 'Only the owner may edit this listing.')
    if request.method == 'DELETE':
        execute('UPDATE UserSkill SET is_active=FALSE WHERE user_skill_id=%s', (lid,))
    else:
        data = body()
        level = data.get('proficiency')
        if level not in ('BEGINNER', 'INTERMEDIATE', 'ADVANCED'):
            abort(400, 'Invalid proficiency.')
        execute('UPDATE UserSkill SET proficiency=%s,description=%s WHERE user_skill_id=%s',
                (level, text(data, 'description', 5000, False), lid))
    get_db().commit()
    return jsonify(message='Listing updated.')


@app.get('/api/search')
def search_users():
    keyword = '%' + request.args.get('q', '')[:100] + '%'
    kind = request.args.get('type', 'OFFER')
    category = request.args.get('category', '')[:80]
    level = request.args.get('proficiency', '')
    if kind not in ('OFFER', 'LEARN') or level not in ('', 'BEGINNER', 'INTERMEDIATE', 'ADVANCED'):
        abort(400, 'Invalid search filter.')
    try:
        minimum = float(request.args.get('min_rating', '0'))
    except ValueError:
        abort(400, 'Invalid rating filter.')
    if not 0 <= minimum <= 5:
        abort(400, 'Rating filter must be between 0 and 5.')
    configured = query("SELECT setting_value FROM SystemSetting WHERE setting_key='search_limit'", one=True)
    limit, offset = page(int(configured['setting_value']))
    from queries import SEARCH_USERS
    rows = query(SEARCH_USERS,
        (kind, keyword, keyword, keyword, keyword, category, category, level, level, minimum, limit, offset))
    return jsonify(rows)



@app.get('/api/popular')
def popular():
    return jsonify(users=query(POPULAR_USERS + ' LIMIT 10'),
        skills=query('''SELECT s.skill_name,COUNT(*) AS offers FROM Skill s JOIN UserSkill us USING(skill_id)
        JOIN `User` u ON u.user_id=us.user_id WHERE s.is_active=TRUE AND us.is_active=TRUE
        AND us.skill_type='OFFER' AND u.status='ACTIVE' GROUP BY s.skill_id ORDER BY offers DESC,s.skill_id LIMIT 5'''))


@app.get('/api/recommendations')
@login_required
def recommendations():
    uid = g.user['user_id']
    rows = query(RECOMMENDATIONS, (uid, uid, uid, uid))
    fallback = not bool(rows)
    if fallback:
        sql = POPULAR_USERS.replace("WHERE u.status='ACTIVE'", "WHERE u.status='ACTIVE' AND u.user_id<>%s AND NOT EXISTS (SELECT 1 FROM ExchangeRequest ex WHERE ex.status IN ('PENDING','ACCEPTED') AND ((ex.requester_id=%s AND ex.recipient_id=u.user_id) OR (ex.recipient_id=%s AND ex.requester_id=u.user_id)))")
        rows = query(sql + ' LIMIT 10', (uid, uid, uid))
    for row in rows:
        row['reason'] = (f"Offers {row['offered_matches']} of your wanted skills; wants {row['wanted_matches']} skills you offer."
                         if not fallback else 'Popular active user shown because no skill matches were found.')
    configured = query("SELECT setting_value FROM SystemSetting WHERE setting_key='recommendation_limit'", one=True)
    return jsonify(users=rows[:min(10, int(configured['setting_value']))], fallback=fallback)


@app.get('/api/me/ranking')
@login_required
def ranking():
    rows = query(POPULAR_USERS)
    for rank, row in enumerate(rows, 1):
        if row['user_id'] == g.user['user_id']:
            return jsonify(rank=rank, **row)
    abort(404, 'Ranking unavailable.')


@app.delete('/api/me')
@login_required
def delete_account():
    password = text(body(), 'password', 100)
    row = query('SELECT password_hash FROM `User` WHERE user_id=%s FOR UPDATE', (g.user['user_id'],), one=True)
    if len(password.encode()) > 72 or not bcrypt.checkpw(password.encode(), row['password_hash'].encode()):
        abort(403, 'Password confirmation failed.')
    execute("UPDATE `User` SET status='DELETED',deleted_at=UTC_TIMESTAMP(),full_name='Deleted user' WHERE user_id=%s", (g.user['user_id'],))
    execute('UPDATE UserSkill SET is_active=FALSE WHERE user_id=%s', (g.user['user_id'],))
    execute('UPDATE UserProfile SET bio=NULL,profile_image_url=NULL,contact_email=NULL,contact_phone=NULL WHERE user_id=%s', (g.user['user_id'],))
    get_db().commit()
    return jsonify(message='Account closed and private profile cleared.')


@app.route('/api/exchanges/<int:rid>/consent', methods=['GET', 'PUT', 'DELETE'])
@login_required
def consent(rid):
    row = exchange_for_member(rid)
    uid = g.user['user_id']
    if row['status'] not in ('ACCEPTED', 'COMPLETED'):
        abort(409, 'Consent requires an accepted or completed exchange.')
    if request.method == 'PUT':
        execute('''INSERT INTO ExchangeConsent(request_id,user_id) VALUES(%s,%s)
            ON DUPLICATE KEY UPDATE consented_at=UTC_TIMESTAMP(),revoked_at=NULL''', (rid, uid))
        get_db().commit()
    elif request.method == 'DELETE':
        execute('UPDATE ExchangeConsent SET revoked_at=UTC_TIMESTAMP() WHERE request_id=%s AND user_id=%s', (rid, uid))
        get_db().commit()
    records = query('SELECT user_id,consented_at,revoked_at FROM ExchangeConsent WHERE request_id=%s', (rid,))
    mutual = len(records) == 2 and all(r['revoked_at'] is None for r in records)
    contacts = query('SELECT user_id,contact_email,contact_phone FROM UserProfile WHERE user_id IN (%s,%s)',
                     (row['requester_id'], row['recipient_id'])) if mutual else []
    return jsonify(consents=records, mutual_consent=mutual, contacts=contacts)


@app.post('/api/exchanges/<int:rid>/reviews')
@login_required
def create_review(rid):
    row = exchange_for_member(rid)
    if row['status'] != 'COMPLETED':
        abort(409, 'Only completed exchanges can be reviewed.')
    data = body()
    rating = integer(data.get('rating'), 'rating')
    if rating > 5:
        abort(400, 'Rating must be 1–5.')
    other = row['recipient_id'] if g.user['user_id'] == row['requester_id'] else row['requester_id']
    review_id, _ = execute('INSERT INTO Review(exchange_request_id,reviewer_id,reviewed_user_id,rating,comment) VALUES(%s,%s,%s,%s,%s)',
                           (rid, g.user['user_id'], other, rating, text(data, 'comment', 5000, False)))
    get_db().commit()
    return jsonify(review_id=review_id), 201


@app.route('/api/reviews/<int:review_id>', methods=['PATCH', 'DELETE'])
@login_required
def edit_review(review_id):
    row = query('SELECT reviewer_id FROM Review WHERE review_id=%s FOR UPDATE', (review_id,), one=True)
    if not row:
        abort(404, 'Review not found.')
    if row['reviewer_id'] != g.user['user_id']:
        abort(403, 'Only the reviewer may edit this review.')
    if request.method == 'DELETE':
        execute('DELETE FROM Review WHERE review_id=%s', (review_id,))
    else:
        data = body()
        rating = integer(data.get('rating'), 'rating')
        if rating > 5:
            abort(400, 'Rating must be 1–5.')
        execute('UPDATE Review SET rating=%s,comment=%s WHERE review_id=%s', (rating, text(data, 'comment', 5000, False), review_id))
    get_db().commit()
    return jsonify(message='Review updated.')


@app.route('/api/reports', methods=['GET', 'POST'])
@login_required
def reports():
    uid = g.user['user_id']
    if request.method == 'GET':
        return jsonify(query('SELECT * FROM Report WHERE reporter_id=%s ORDER BY created_at DESC LIMIT 100', (uid,)))
    data = body()
    other = integer(data.get('reported_user_id'), 'reported_user_id')
    if uid == other:
        abort(400, 'You cannot report yourself.')
    if not query('SELECT user_id FROM `User` WHERE user_id=%s', (other,), one=True):
        abort(404, 'User not found.')
    cid = data.get('conversation_id')
    if cid is not None:
        cid = integer(cid, 'conversation_id')
        chat = conversation_for_member(cid)
        if other not in (chat['user_low_id'], chat['user_high_id']):
            abort(400, 'Reported user must be the other participant.')
    report_id, _ = execute('INSERT INTO Report(reporter_id,reported_user_id,conversation_id,reason,details) VALUES(%s,%s,%s,%s,%s)',
                           (uid, other, cid, text(data, 'reason', 120), text(data, 'details', 5000, False)))
    get_db().commit()
    return jsonify(report_id=report_id), 201


@app.get('/api/admin/reports')
@admin_required
def admin_reports():
    status = request.args.get('status', '')
    if status not in ('', 'OPEN', 'UNDER_REVIEW', 'RESOLVED', 'DISMISSED'):
        abort(400, 'Invalid report status.')
    return jsonify(query('SELECT * FROM Report WHERE (%s=\'\' OR status=%s) ORDER BY created_at DESC LIMIT 100', (status, status)))


@app.get('/api/admin/reports/<int:report_id>/messages')
@admin_required
def reported_messages(report_id):
    row = query("SELECT conversation_id FROM Report WHERE report_id=%s AND status IN ('OPEN','UNDER_REVIEW')", (report_id,), one=True)
    if not row or not row['conversation_id']:
        abort(404, 'No conversation under investigation for this report.')
    app.logger.info('Admin %s inspected report %s conversation %s at %s',
                    g.user['user_id'], report_id, row['conversation_id'], datetime.now(timezone.utc).isoformat())
    return jsonify(query('SELECT * FROM Message WHERE conversation_id=%s ORDER BY sent_at DESC LIMIT 100', (row['conversation_id'],)))


@app.patch('/api/admin/reports/<int:report_id>')
@admin_required
def moderate_report(report_id):
    row = query('SELECT reported_user_id FROM Report WHERE report_id=%s FOR UPDATE', (report_id,), one=True)
    if not row:
        abort(404, 'Report not found.')
    data = body()
    status = data.get('status')
    if status not in ('UNDER_REVIEW', 'RESOLVED', 'DISMISSED'):
        abort(400, 'Invalid report status.')
    if 'ban' in data:
        if not isinstance(data['ban'], bool) or status != 'RESOLVED':
            abort(400, 'A ban/unban action requires boolean ban and RESOLVED status.')
        target = query('SELECT role,status FROM `User` WHERE user_id=%s FOR UPDATE', (row['reported_user_id'],), one=True)
        if target['role'] == 'ADMIN' or target['status'] in ('DELETED', 'PENDING'):
            abort(409, 'This account cannot be banned or unbanned here.')
        execute('UPDATE `User` SET status=%s WHERE user_id=%s', ('BANNED' if data['ban'] else 'ACTIVE', row['reported_user_id']))
    execute('UPDATE Report SET status=%s,handled_by_id=%s WHERE report_id=%s', (status, g.user['user_id'], report_id))
    get_db().commit()
    return jsonify(message='Report and account action committed together.')


@app.get('/api/admin/stats')
@admin_required
def statistics():
    return jsonify(users=query('SELECT status,COUNT(*) AS count FROM `User` GROUP BY status'),
        requests=query('SELECT status,COUNT(*) AS count FROM ExchangeRequest GROUP BY status'),
        totals=query('''SELECT (SELECT COUNT(*) FROM Message) AS messages,
        (SELECT COUNT(*) FROM Report WHERE status='OPEN') AS open_reports,
        (SELECT COUNT(*) FROM `User` WHERE last_active_at>=UTC_TIMESTAMP()-INTERVAL 7 DAY) AS active_7_days,
        (SELECT COUNT(*) FROM `User` WHERE last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY) AS active_30_days''', one=True))


@app.route('/api/admin/settings', methods=['GET', 'PATCH'])
@admin_required
def settings():
    if request.method == 'PATCH':
        data = body()
        key = text(data, 'setting_key', 80)
        try:
            value = float(data.get('setting_value'))
        except (ValueError, TypeError):
            abort(400, 'Invalid numeric setting.')
        allowed = {'rating_weight', 'exchange_weight', 'skill_match_weight', 'activity_weight'}
        if key in allowed:
            valid = 0 <= value <= 1
        else:
            valid = key in ('search_limit', 'recommendation_limit') and 1 <= value <= 100 and value.is_integer()
        if not valid:
            abort(400, 'Setting name or value is outside its allowed range.')
        execute('UPDATE SystemSetting SET setting_value=%s,updated_by_id=%s WHERE setting_key=%s', (value, g.user['user_id'], key))
        get_db().commit()
    return jsonify(query('SELECT * FROM SystemSetting ORDER BY setting_key'))


@app.route('/api/admin/skills', methods=['POST'])
@admin_required
def create_skill():
    data = body()
    sid, _ = execute('INSERT INTO Skill(skill_name,category,description) VALUES(%s,%s,%s)',
                     (text(data, 'skill_name', 100), text(data, 'category', 80), text(data, 'description', 5000, False)))
    get_db().commit()
    return jsonify(skill_id=sid), 201


@app.route('/api/admin/skills/<int:sid>', methods=['PATCH', 'DELETE'])
@admin_required
def edit_skill(sid):
    if not query('SELECT skill_id FROM Skill WHERE skill_id=%s FOR UPDATE', (sid,), one=True):
        abort(404, 'Skill not found.')
    if request.method == 'DELETE':
        execute('UPDATE Skill SET is_active=FALSE WHERE skill_id=%s', (sid,))
    else:
        data = body()
        execute('UPDATE Skill SET skill_name=%s,category=%s,description=%s WHERE skill_id=%s',
                (text(data, 'skill_name', 100), text(data, 'category', 80), text(data, 'description', 5000, False), sid))
    get_db().commit()
    return jsonify(message='Catalog updated.')


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5001, debug=False)
