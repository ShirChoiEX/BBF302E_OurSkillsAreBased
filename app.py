"""Milestone 3: basic skill-exchange flow using Flask and raw MySQL queries."""
import os
import secrets
from functools import wraps

import bcrypt
from flask import Flask, abort, g, jsonify, render_template, request
from mysql.connector import Error
from werkzeug.exceptions import HTTPException
from db import get_db, query, execute, close_db
from queries import POPULAR_USERS, RECOMMENDATIONS
from auth import login_required, issue_token, current_user, read_token, revoke
from messaging import messaging
from accounts import accounts, check_login, create_account, signup_error
from profiles import profiles, close_account
from discovery import discovery, run_ml_search, run_ml_recommendations
from admin import (admin, all_settings, list_reports, moderate, own_ranking, platform_stats, report_filters,
                   report_messages, report_reporter, delete_report, reports_by_priority, save_settings, weekly_activity)

app = Flask(__name__)
app.logger.setLevel('INFO')  # FR-17: the access log for reported chats is written at INFO
app.config['SECRET_KEY'] = os.getenv('JWT_SECRET', secrets.token_hex(32))
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024
app.teardown_appcontext(close_db)
app.register_blueprint(messaging)
app.register_blueprint(accounts)
app.register_blueprint(profiles)
app.register_blueprint(discovery)
app.register_blueprint(admin)
app.context_processor(lambda: {'me': current_user()})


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


def password_field(data):
    value = data.get('password', '')
    if not isinstance(value, str) or not value or len(value) > 100:
        abort(400, 'Invalid password.')
    return value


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
    # Participants are the owners of the two listings; lock only the request row.
    row = query('''
        SELECT e.*, rs.user_id AS requester_id, ts.user_id AS recipient_id
        FROM ExchangeRequest e
        JOIN UserSkill rs ON rs.user_skill_id = e.requester_skill_id
        JOIN UserSkill ts ON ts.user_skill_id = e.recipient_skill_id
        WHERE e.request_id = %s FOR UPDATE OF e''', (rid,), one=True)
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


# Emina: home page (Q-11). The two sort options of the member list.
BROWSE_SORTS = {'newest': 'newest DESC', 'rating': 'rating IS NULL, rating DESC, newest DESC'}
# Q-11: active members with the skills they teach (GROUP_CONCAT), what they want to learn
# and their average rating (subqueries). The skill filter uses IN (subquery),
# and HAVING filters by the search word after the rows are grouped.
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


# Emina: the home page. Runs Q-11 and the skill list for the dropdown.
@app.get('/')
def index():
    # Skills for the dropdown, with how many active members offer each one.
    rows = query('''SELECT s.skill_id,s.skill_name,s.category,COUNT(us.user_skill_id) AS offer_count
        FROM Skill s LEFT JOIN (UserSkill us JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
        ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE GROUP BY s.skill_id ORDER BY s.category,s.skill_name''')
    # Read the search word, skill, sort and page. Strange values fall back to safe defaults.
    q = request.args.get('q', '').strip()[:100]
    skill = request.args.get('skill', '')
    skill = int(skill) if skill.isdigit() and len(skill) < 10 else 0
    sort = request.args.get('sort', 'newest')
    sort = sort if sort in BROWSE_SORTS else 'newest'
    number = request.args.get('page', '1')
    number = int(number) if number.isdigit() and 0 < int(number) < 1000 else 1
    # %word% finds the word anywhere in the text.
    like = '%' + q + '%'
    # Ask for 10 rows but show 9: a 10th row only tells us there is a next page.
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
    password = password_field(data)
    error = signup_error(email, username, name, password, password)
    if error:
        abort(409 if 'exists' in error or 'taken' in error else 400, error)
    uid = create_account(email, username, name, password)
    if uid is None:
        abort(503, 'The confirmation email could not be sent; nothing was saved.')
    return jsonify(user_id=uid, status='PENDING', message='Account created. Open the link sent to your email to activate it.'), 201


@app.post('/api/login')
def login():
    data = body()
    user = check_login(text(data, 'identifier', 254), password_field(data))
    if not user or user['status'] != 'ACTIVE':
        abort(401, 'Invalid credentials or inactive account.')
    execute('UPDATE `User` SET last_active_at=UTC_TIMESTAMP() WHERE user_id=%s', (user['user_id'],))
    get_db().commit()
    token = issue_token(user['user_id'], user['password_hash'], user['role'])
    return jsonify(token=token, user_id=user['user_id'], role=user['role'])


@app.post('/api/logout')
@login_required
def api_logout():
    revoke(read_token())
    return jsonify(message='Signed out. This token no longer works.')


@app.get('/api/skills')
def skills():
    keyword = request.args.get('q', '')[:100]
    return jsonify(query('''SELECT s.skill_id,s.skill_name,s.category,COUNT(us.user_skill_id) AS offer_count
        FROM Skill s LEFT JOIN (UserSkill us JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
        ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE AND s.skill_name LIKE %s GROUP BY s.skill_id ORDER BY s.skill_name''',
        ('%' + keyword + '%',)))


# Emina: JSON API version of the public profile (FR-07).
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
    limit, offset = page()
    profile['reviews'] = query('''SELECT review_id,reviewer_id,rating,comment,created_at
        FROM Review WHERE reviewed_user_id=%s ORDER BY created_at DESC,review_id DESC LIMIT %s OFFSET %s''', (uid, limit, offset))
    return jsonify(profile)


# Emina: JSON API to read or edit my own profile (FR-06).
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
    if request.args.get('engine', 'ml') != 'sql':
        page_num = (offset // max(1, limit)) + 1
        ml_out = run_ml_search(request.args.get('q', '')[:100], kind, category, level, minimum, page_num, limit=limit)
        if ml_out is not None:
            return jsonify(ml_out['results'])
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
    configured = query("SELECT setting_value FROM SystemSetting WHERE setting_key='recommendation_limit'", one=True)
    rec_limit = min(10, int(configured['setting_value']))
    if request.args.get('engine', 'ml') != 'sql':
        ml_rec = run_ml_recommendations(uid, limit=rec_limit)
        if ml_rec is not None:
            return jsonify(users=ml_rec['users'], fallback=ml_rec['fallback'])
    rows = query(RECOMMENDATIONS, (uid, uid, uid, uid))
    fallback = not bool(rows)
    if fallback:
        sql = POPULAR_USERS.replace("WHERE u.status='ACTIVE'", "WHERE u.status='ACTIVE' AND u.user_id<>%s AND NOT EXISTS (SELECT 1 FROM ExchangeRequestUsers ex WHERE ex.status IN ('PENDING','ACCEPTED') AND ((ex.requester_id=%s AND ex.recipient_id=u.user_id) OR (ex.recipient_id=%s AND ex.requester_id=u.user_id)))")
        rows = query(sql + ' LIMIT 10', (uid, uid, uid))
    for row in rows:
        row['reason'] = (f"Offers {row['offered_matches']} of your wanted skills; wants {row['wanted_matches']} skills you offer."
                         if not fallback else 'Popular active user shown because no skill matches were found.')
    return jsonify(users=rows[:rec_limit], fallback=fallback)


@app.get('/api/me/ranking')
@login_required
def ranking():
    row = own_ranking(g.user['user_id'])
    if not row:
        abort(404, 'Ranking unavailable.')
    return jsonify(row)


# Emina: JSON API to delete my account (FR-08). Uses the same close_account() as the page.
@app.delete('/api/me')
@login_required
def delete_account():
    password = password_field(body())
    row = query('SELECT password_hash FROM `User` WHERE user_id=%s FOR UPDATE', (g.user['user_id'],), one=True)
    if len(password.encode()) > 72 or not bcrypt.checkpw(password.encode(), row['password_hash'].encode()):
        abort(403, 'Password confirmation failed.')
    close_account(g.user['user_id'])
    revoke(read_token())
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
        execute('UPDATE ExchangeConsent SET revoked_at=UTC_TIMESTAMP() '
                'WHERE request_id=%s AND user_id=%s AND revoked_at IS NULL', (rid, uid))
        get_db().commit()
    records = query('SELECT user_id,consented_at,revoked_at FROM ExchangeConsent WHERE request_id=%s', (rid,))
    mutual = len(records) == 2 and all(r['revoked_at'] is None for r in records)
    contacts = query('SELECT user_id,contact_email,contact_phone FROM UserProfile WHERE user_id IN (%s,%s)',
                     (row['requester_id'], row['recipient_id'])) if mutual else []
    return jsonify(consents=records, mutual_consent=mutual, contacts=contacts)


# Emina: JSON API to write a review (FR-09). Only for COMPLETED exchanges (409 otherwise).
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


# Emina: JSON API to edit or delete my review (FR-09). Only the reviewer may do it (403).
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


# Emina: JSON API to list my reports or send a new one (FR-10).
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
    limit, offset = page(100)
    return jsonify(list_reports(report_filters(request.args), limit, offset))


@app.get('/api/admin/reports/priority')
@admin_required
def report_priority():
    return jsonify(reports_by_priority(integer(request.args.get('min_open', '2'), 'min_open')))


@app.get('/api/admin/reports/<int:report_id>/messages')
@admin_required
def reported_messages(report_id):
    return jsonify(report_messages(report_id, g.user['user_id']))


@app.patch('/api/admin/reports/<int:report_id>')
@admin_required
def moderate_report(report_id):
    data = body()
    if 'ban' in data and not isinstance(data['ban'], bool):
        abort(400, 'A ban/unban action requires boolean ban and RESOLVED status.')
    canceled = moderate(report_id, data.get('status'), g.user['user_id'], data.get('ban'))
    return jsonify(message='Report and account action committed together.', canceled_requests=canceled)


@app.delete('/api/admin/reports/<int:report_id>')
@admin_required
def remove_report(report_id):
    delete_report(report_id, g.user['user_id'])
    return jsonify(message='Dismissed report deleted.')


@app.post('/api/admin/reports/<int:report_id>/report-reporter')
@admin_required
def create_report_about_reporter(report_id):
    data = body()
    new_id = report_reporter(report_id, g.user['user_id'], text(data, 'reason', 120), text(data, 'details', 1000, False))
    return jsonify(report_id=new_id), 201


@app.get('/api/admin/stats')
@admin_required
def statistics():
    return jsonify(platform_stats())


@app.get('/api/admin/activity')
@admin_required
def activity():
    weeks = integer(request.args.get('weeks', '8'), 'weeks')
    if weeks > 52:
        abort(400, 'Choose 1 to 52 weeks.')
    return jsonify(weekly_activity(weeks))


@app.route('/api/admin/settings', methods=['GET', 'PATCH'])
@admin_required
def settings():
    if request.method == 'PATCH':
        data = body()
        save_settings({text(data, 'setting_key', 80): data.get('setting_value')}, g.user['user_id'])
    return jsonify(all_settings())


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
