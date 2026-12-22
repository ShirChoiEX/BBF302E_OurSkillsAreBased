import re
import bcrypt
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from db import execute, get_db, query
from auth import page_login_required, revoke

profiles = Blueprint('profiles', __name__)

EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
PHONE = re.compile(r'^\+?[0-9 ()-]{7,30}$')
REASONS = ['Spam', 'Scam attempt', 'Harassment', 'Inappropriate language', 'No-show',
           'Fake profile', 'Inappropriate profile content', 'Other']
REVIEWS_PER_PAGE = 5


def page_number():
    value = request.args.get('page', '1')
    return int(value) if value.isdigit() and 0 < int(value) < 10000 else 1


# FR-08: soft delete (status DELETED, not DELETE)
def close_account(uid):
    execute("UPDATE `User` SET status='DELETED',deleted_at=UTC_TIMESTAMP(),full_name='Deleted user' WHERE user_id=%s", (uid,))
    execute('UPDATE UserSkill SET is_active=FALSE WHERE user_id=%s', (uid,))
    execute('UPDATE UserProfile SET bio=NULL,profile_image_url=NULL,contact_email=NULL,contact_phone=NULL WHERE user_id=%s', (uid,))
    # A user's requests are those using one of their listings (requester and recipient are listing owners).
    execute("UPDATE ExchangeRequest SET status='CANCELED' WHERE status='PENDING' AND "
            "(requester_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id=%s) "
            "OR recipient_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id=%s))", (uid, uid))
    get_db().commit()


# FR-06: my profile
@profiles.get('/me')
@page_login_required
def me():
    return redirect(url_for('profiles.public_profile', uid=g.user['user_id']))


# FR-07: public profile
@profiles.get('/users/<int:uid>')
def public_profile(uid):
    # Q-04: rating summary and completed exchanges
    profile = query('''
        SELECT u.user_id, u.username, u.full_name, u.created_at, p.bio, p.profile_image_url,
               COUNT(r.review_id) AS review_count,
               ROUND(AVG(r.rating), 1) AS average_rating,
               (SELECT COUNT(*) FROM ExchangeRequestUsers e
                 WHERE e.status = 'COMPLETED' AND u.user_id IN (e.requester_id, e.recipient_id)) AS completed
        FROM `User` u
        JOIN UserProfile p ON p.user_id = u.user_id
        LEFT JOIN Review r ON r.reviewed_user_id = u.user_id
        WHERE u.user_id = %s AND u.status = 'ACTIVE'
        GROUP BY u.user_id, p.user_id''', (uid,), one=True)
    if not profile:
        abort(404)
    skills = query('''
        SELECT us.skill_type, GROUP_CONCAT(s.skill_name ORDER BY s.skill_name SEPARATOR '|') AS names
        FROM UserSkill us
        JOIN Skill s ON s.skill_id = us.skill_id
        WHERE us.user_id = %s AND us.is_active = TRUE AND s.is_active = TRUE
        GROUP BY us.skill_type''', (uid,))
    skills = {row['skill_type']: row['names'].split('|') for row in skills}
    stars = query('SELECT rating, COUNT(*) AS total FROM Review WHERE reviewed_user_id = %s GROUP BY rating', (uid,))
    stars = {row['rating']: row['total'] for row in stars}
    page = page_number()
    pages = max(1, -(-profile['review_count'] // REVIEWS_PER_PAGE))
    page = min(page, pages)
    reviews = query('''
        SELECT r.rating, r.comment, r.created_at, u.user_id, u.full_name, u.status
        FROM Review r
        JOIN `User` u ON u.user_id = r.reviewer_id
        WHERE r.reviewed_user_id = %s
        ORDER BY r.created_at DESC, r.review_id DESC
        LIMIT %s OFFSET %s''', (uid, REVIEWS_PER_PAGE, (page - 1) * REVIEWS_PER_PAGE))
    return render_template('profile/view.html', profile=profile, skills=skills, stars=stars,
                           reviews=reviews, page=page, pages=pages)


# FR-06: edit profile
@profiles.route('/profile/edit', methods=['GET', 'POST'])
@page_login_required
def edit_profile():
    uid = g.user['user_id']
    if request.method == 'POST':
        form = {key: request.form.get(key, '').strip() for key in ('bio', 'profile_image_url', 'contact_email', 'contact_phone')}
        if len(form['bio']) > 1000:
            error = 'Keep your bio under 1000 characters.'
        elif form['profile_image_url'] and (len(form['profile_image_url']) > 500 or not form['profile_image_url'].startswith(('http://', 'https://'))):
            error = 'The picture link must start with http:// or https://.'
        elif form['contact_email'] and (len(form['contact_email']) > 254 or not EMAIL.match(form['contact_email'])):
            error = 'Enter a valid contact email or leave it empty.'
        elif form['contact_phone'] and not PHONE.match(form['contact_phone']):
            error = 'Use digits, spaces, +, - or brackets for the phone number (7 to 30 characters).'
        else:
            error = None
        # invalid input: 400, nothing saved
        if error:
            flash(error, 'error')
            return render_template('profile/edit.html', profile=form), 400
        execute('UPDATE UserProfile SET bio=%s, profile_image_url=%s, contact_email=%s, contact_phone=%s WHERE user_id=%s',
                tuple(value or None for value in form.values()) + (uid,))
        get_db().commit()
        flash('Profile saved.', 'success')
        return redirect(url_for('profiles.public_profile', uid=uid))
    profile = query('SELECT bio, profile_image_url, contact_email, contact_phone FROM UserProfile WHERE user_id=%s', (uid,), one=True)
    return render_template('profile/edit.html', profile=profile or {})


# FR-08: delete account after password check
@profiles.post('/account/delete')
@page_login_required
def delete_account():
    row = query('SELECT password_hash FROM `User` WHERE user_id=%s FOR UPDATE', (g.user['user_id'],), one=True)
    password = request.form.get('password', '')
    if len(password.encode()) > 72 or not bcrypt.checkpw(password.encode(), row['password_hash'].encode()):
        flash('Your password is not correct, so the account was not deleted.', 'error')
        return redirect(url_for('accounts.account'))
    close_account(g.user['user_id'])
    revoke(request.cookies.get('token'))
    response = redirect(url_for('index'))
    response.delete_cookie('token')
    flash('Your account is deleted. Your reviews and messages stay, shown as "Deleted user".', 'success')
    return response


# FR-09: reviews page
@profiles.get('/reviews')
@page_login_required
def reviews():
    uid = g.user['user_id']
    # Q-03: completed exchanges and my review
    rows = query('''
        SELECT e.request_id, e.completed_at,
               other.user_id AS partner_id, other.full_name AS partner_name, other.status AS partner_status,
               op.profile_image_url AS partner_image,
               my_skill.skill_name AS my_skill, their_skill.skill_name AS their_skill,
               r.review_id, r.rating, r.comment
        FROM ExchangeRequestUsers e
        JOIN `User` other ON other.user_id = IF(e.requester_id = %s, e.recipient_id, e.requester_id)
        JOIN UserProfile op ON op.user_id = other.user_id
        JOIN UserSkill mine ON mine.user_skill_id = IF(e.requester_id = %s, e.requester_skill_id, e.recipient_skill_id)
        JOIN Skill my_skill ON my_skill.skill_id = mine.skill_id
        JOIN UserSkill theirs ON theirs.user_skill_id = IF(e.requester_id = %s, e.recipient_skill_id, e.requester_skill_id)
        JOIN Skill their_skill ON their_skill.skill_id = theirs.skill_id
        LEFT JOIN Review r ON r.exchange_request_id = e.request_id AND r.reviewer_id = %s
        WHERE e.status = 'COMPLETED' AND %s IN (e.requester_id, e.recipient_id)
        ORDER BY e.completed_at DESC''', (uid, uid, uid, uid, uid))
    waiting = [row for row in rows if row['review_id'] is None]
    written = [row for row in rows if row['review_id'] is not None]
    return render_template('profile/reviews.html', waiting=waiting, written=written)


# checks rating (1-5) and comment length
def review_form():
    rating = request.form.get('rating', '')
    comment = request.form.get('comment', '').strip()
    if rating not in ('1', '2', '3', '4', '5'):
        flash('Choose a rating from 1 to 5 stars.', 'error')
        return None, None
    if len(comment) > 1000:
        flash('Keep your comment under 1000 characters.', 'error')
        return None, None
    return int(rating), comment or None


# FR-09: write review
@profiles.post('/reviews/<int:rid>/new')
@page_login_required
def create_review(rid):
    uid = g.user['user_id']
    # Participants are the owners of the two listings; lock only the request row.
    exchange = query('''
        SELECT e.status, rs.user_id AS requester_id, ts.user_id AS recipient_id
        FROM ExchangeRequest e
        JOIN UserSkill rs ON rs.user_skill_id = e.requester_skill_id
        JOIN UserSkill ts ON ts.user_skill_id = e.recipient_skill_id
        WHERE e.request_id = %s FOR UPDATE OF e''', (rid,), one=True)
    if not exchange or uid not in (exchange['requester_id'], exchange['recipient_id']):
        abort(404)
    rating, comment = review_form()
    if rating is None:
        return redirect(url_for('profiles.reviews'))
    # only COMPLETED, one review per person
    if exchange['status'] != 'COMPLETED':
        flash('You can review an exchange once it is completed.', 'error')
    elif query('SELECT review_id FROM Review WHERE exchange_request_id=%s AND reviewer_id=%s', (rid, uid), one=True):
        flash('You already reviewed this exchange. You can edit your review below.', 'error')
    else:
        other = exchange['recipient_id'] if uid == exchange['requester_id'] else exchange['requester_id']
        execute('INSERT INTO Review (exchange_request_id, reviewer_id, reviewed_user_id, rating, comment) VALUES (%s,%s,%s,%s,%s)',
                (rid, uid, other, rating, comment))
        get_db().commit()
        flash('Review posted. Thanks for helping others choose.', 'success')
    return redirect(url_for('profiles.reviews'))


# FR-09: edit own review
@profiles.post('/reviews/<int:review_id>/edit')
@page_login_required
def edit_review(review_id):
    if not query('SELECT review_id FROM Review WHERE review_id=%s AND reviewer_id=%s FOR UPDATE',
                 (review_id, g.user['user_id']), one=True):
        abort(404)
    rating, comment = review_form()
    if rating is not None:
        execute('UPDATE Review SET rating=%s, comment=%s WHERE review_id=%s', (rating, comment, review_id))
        get_db().commit()
        flash('Review updated.', 'success')
    return redirect(url_for('profiles.reviews'))


# FR-09: delete own review
@profiles.post('/reviews/<int:review_id>/delete')
@page_login_required
def delete_review(review_id):
    _, removed = execute('DELETE FROM Review WHERE review_id=%s AND reviewer_id=%s', (review_id, g.user['user_id']))
    if not removed:
        abort(404)
    get_db().commit()
    flash('Review deleted.', 'success')
    return redirect(url_for('profiles.reviews'))


# FR-10: send and list reports
@profiles.route('/reports', methods=['GET', 'POST'])
@page_login_required
def reports():
    uid = g.user['user_id']
    form = {'username': '', 'reason': '', 'details': '', 'chat': ''}
    if request.method == 'POST':
        form = {key: request.form.get(key, '').strip() for key in form}
        target = query("SELECT user_id, username FROM `User` WHERE username=%s AND status<>'DELETED'", (form['username'],), one=True)
        chat = None
        if target and form['chat']:
            low, high = sorted((uid, target['user_id']))
            chat = query('SELECT conversation_id FROM Conversation WHERE user_low_id=%s AND user_high_id=%s', (low, high), one=True)
        if not target:
            error = 'No active member has this username.'
        elif target['user_id'] == uid:
            error = 'You cannot report yourself.'
        elif form['reason'] not in REASONS:
            error = 'Choose a reason from the list.'
        elif len(form['details']) > 1000:
            error = 'Keep the details under 1000 characters.'
        elif form['chat'] and not chat:
            error = 'You have no conversation with this member. Untick "Include our conversation" to report the profile.'
        elif query("SELECT report_id FROM Report WHERE reporter_id=%s AND reported_user_id=%s AND status IN ('OPEN','UNDER_REVIEW')",
                   (uid, target['user_id']), one=True):
            error = 'You already have an open report about this member. An admin will review it soon.'
        else:
            error = None
        if error:
            flash(error, 'error')
        else:
            execute('INSERT INTO Report (reporter_id, reported_user_id, conversation_id, reason, details) VALUES (%s,%s,%s,%s,%s)',
                    (uid, target['user_id'], chat['conversation_id'] if chat else None, form['reason'], form['details'] or None))
            get_db().commit()
            flash('Report sent. An admin will review it and you can follow its status here.', 'success')
            return redirect(url_for('profiles.reports'))
    elif request.args.get('user', '').isdigit():
        target = query('SELECT username FROM `User` WHERE user_id=%s', (int(request.args['user']),), one=True)
        form['username'] = target['username'] if target else ''
    sent = query('''
        SELECT r.reason, r.details, r.status, r.created_at, r.conversation_id,
               u.user_id, u.username, u.full_name, u.status AS user_status
        FROM Report r
        JOIN `User` u ON u.user_id = r.reported_user_id
        WHERE r.reporter_id = %s
        ORDER BY r.created_at DESC
        LIMIT 50''', (uid,))
    status = 400 if request.method == 'POST' else 200
    return render_template('profile/reports.html', form=form, reasons=REASONS, sent=sent), status
