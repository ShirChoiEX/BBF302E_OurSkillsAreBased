# profiles.py: Emina's part. Profiles, reviews, reports and account deletion (FR-06 to FR-10).
import re
import bcrypt
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from db import execute, get_db, query
from auth import page_login_required, revoke

# A Blueprint is a group of routes in one file. app.py adds it with register_blueprint(profiles).
profiles = Blueprint('profiles', __name__)

# Patterns that check the contact email and the phone number in the edit form.
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
PHONE = re.compile(r'^\+?[0-9 ()-]{7,30}$')
# The allowed report reasons. The server checks the chosen reason is in this list.
REASONS = ['Spam', 'Scam attempt', 'Harassment', 'Inappropriate language', 'No-show',
           'Fake profile', 'Inappropriate profile content', 'Other']
# A public profile shows 5 reviews per page.
REVIEWS_PER_PAGE = 5


# Reads ?page= from the address. Text, 0 or a negative number becomes page 1.
def page_number():
    value = request.args.get('page', '1')
    return int(value) if value.isdigit() and 0 < int(value) < 10000 else 1


# FR-08: closes an account. We UPDATE instead of DELETE, because reviews and messages
# point to the user with RESTRICT foreign keys, and we keep the history.
def close_account(uid):
    # 1. Mark the user as DELETED, save the time and hide the name.
    execute("UPDATE `User` SET status='DELETED',deleted_at=UTC_TIMESTAMP(),full_name='Deleted user' WHERE user_id=%s", (uid,))
    # 2. Hide all their skill listings.
    execute('UPDATE UserSkill SET is_active=FALSE WHERE user_id=%s', (uid,))
    # 3. Remove the private profile data.
    execute('UPDATE UserProfile SET bio=NULL,profile_image_url=NULL,contact_email=NULL,contact_phone=NULL WHERE user_id=%s', (uid,))
    # 4. Cancel their pending exchange requests.
    # A user's requests are those using one of their listings (requester and recipient are listing owners).
    execute("UPDATE ExchangeRequest SET status='CANCELED' WHERE status='PENDING' AND "
            "(requester_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id=%s) "
            "OR recipient_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id=%s))", (uid, uid))
    # Save all 4 changes together in one transaction.
    get_db().commit()


# FR-06: 'My profile' simply opens your own public profile.
@profiles.get('/me')
@page_login_required
def me():
    return redirect(url_for('profiles.public_profile', uid=g.user['user_id']))


# FR-07 and Q-04: the public profile. No login check, so guests can see it too.
@profiles.get('/users/<int:uid>')
def public_profile(uid):
    # Q-04: name, bio, number of reviews and average rating, plus completed exchanges.
    # LEFT JOIN Review keeps members with no reviews (they get 0 reviews).
    # Completed exchanges are counted in a subquery, so the two counts do not multiply.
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
    # Banned, deleted or unknown members are hidden: 404.
    if not profile:
        abort(404)
    # Skills they teach (OFFER) and want to learn (LEARN), joined into one text per type.
    skills = query('''
        SELECT us.skill_type, GROUP_CONCAT(s.skill_name ORDER BY s.skill_name SEPARATOR '|') AS names
        FROM UserSkill us
        JOIN Skill s ON s.skill_id = us.skill_id
        WHERE us.user_id = %s AND us.is_active = TRUE AND s.is_active = TRUE
        GROUP BY us.skill_type''', (uid,))
    # Turn that text into two Python lists: {'OFFER': [...], 'LEARN': [...]}.
    skills = {row['skill_type']: row['names'].split('|') for row in skills}
    # How many 5, 4, 3, 2 and 1 star reviews, for the rating bars.
    stars = query('SELECT rating, COUNT(*) AS total FROM Review WHERE reviewed_user_id = %s GROUP BY rating', (uid,))
    stars = {row['rating']: row['total'] for row in stars}
    # Paging: 5 reviews per page. -(-a // b) rounds up, so 16 reviews make 4 pages.
    page = page_number()
    pages = max(1, -(-profile['review_count'] // REVIEWS_PER_PAGE))
    page = min(page, pages)
    # The reviews of this page, newest first. OFFSET skips the reviews of earlier pages.
    reviews = query('''
        SELECT r.rating, r.comment, r.created_at, u.user_id, u.full_name, u.status
        FROM Review r
        JOIN `User` u ON u.user_id = r.reviewer_id
        WHERE r.reviewed_user_id = %s
        ORDER BY r.created_at DESC, r.review_id DESC
        LIMIT %s OFFSET %s''', (uid, REVIEWS_PER_PAGE, (page - 1) * REVIEWS_PER_PAGE))
    # Fill the template profile/view.html with all this data.
    return render_template('profile/view.html', profile=profile, skills=skills, stars=stars,
                           reviews=reviews, page=page, pages=pages)


# FR-06: edit my own profile. GET shows the form, POST saves it.
@profiles.route('/profile/edit', methods=['GET', 'POST'])
@page_login_required
def edit_profile():
    # The user ID comes from the sign-in, so you can only edit your own profile.
    uid = g.user['user_id']
    if request.method == 'POST':
        # Read the 4 fields and remove spaces at the start and end.
        form = {key: request.form.get(key, '').strip() for key in ('bio', 'profile_image_url', 'contact_email', 'contact_phone')}
        # Check the input. Only the first problem is shown.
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
        # Wrong input: show the message, keep what was typed, answer 400 and save nothing.
        if error:
            flash(error, 'error')
            return render_template('profile/edit.html', profile=form), 400
        # All good: save. Empty fields become NULL (value or None).
        execute('UPDATE UserProfile SET bio=%s, profile_image_url=%s, contact_email=%s, contact_phone=%s WHERE user_id=%s',
                tuple(value or None for value in form.values()) + (uid,))
        get_db().commit()
        flash('Profile saved.', 'success')
        # Redirect after saving, so refreshing the page does not send the form again.
        return redirect(url_for('profiles.public_profile', uid=uid))
    # GET: open the form filled with the saved values.
    profile = query('SELECT bio, profile_image_url, contact_email, contact_phone FROM UserProfile WHERE user_id=%s', (uid,), one=True)
    return render_template('profile/edit.html', profile=profile or {})


# FR-08: delete my account. The password must be typed again first.
@profiles.post('/account/delete')
@page_login_required
def delete_account():
    # FOR UPDATE locks the user row while we delete.
    row = query('SELECT password_hash FROM `User` WHERE user_id=%s FOR UPDATE', (g.user['user_id'],), one=True)
    password = request.form.get('password', '')
    # bcrypt compares the typed password with the stored hash (bcrypt allows at most 72 bytes).
    if len(password.encode()) > 72 or not bcrypt.checkpw(password.encode(), row['password_hash'].encode()):
        flash('Your password is not correct, so the account was not deleted.', 'error')
        return redirect(url_for('accounts.account'))
    # Correct password: close the account (the 4 UPDATEs above, then commit).
    close_account(g.user['user_id'])
    # Sign the user out: cancel the token on the server and remove the cookie.
    revoke(request.cookies.get('token'))
    response = redirect(url_for('index'))
    response.delete_cookie('token')
    flash('Your account is deleted. Your reviews and messages stay, shown as "Deleted user".', 'success')
    return response


# FR-09 and Q-03: the Reviews page with my completed exchanges, split into waiting and written.
@profiles.get('/reviews')
@page_login_required
def reviews():
    uid = g.user['user_id']
    # Q-03. The view ExchangeRequestUsers gives the two users of each exchange.
    # IF(...) picks my partner and which skill each of us taught, whoever sent the request.
    # LEFT JOIN Review: review_id is NULL when I have not reviewed that exchange yet.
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
    # No review yet: waiting. Already reviewed: written.
    waiting = [row for row in rows if row['review_id'] is None]
    written = [row for row in rows if row['review_id'] is not None]
    return render_template('profile/reviews.html', waiting=waiting, written=written)


# Checks the stars (1 to 5) and the comment length. Returns (None, None) when something is wrong.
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


# FR-09: write a review (Create).
@profiles.post('/reviews/<int:rid>/new')
@page_login_required
def create_review(rid):
    uid = g.user['user_id']
    # Find the exchange and its two users. FOR UPDATE OF e locks the exchange row.
    # Participants are the owners of the two listings; lock only the request row.
    exchange = query('''
        SELECT e.status, rs.user_id AS requester_id, ts.user_id AS recipient_id
        FROM ExchangeRequest e
        JOIN UserSkill rs ON rs.user_skill_id = e.requester_skill_id
        JOIN UserSkill ts ON ts.user_skill_id = e.recipient_skill_id
        WHERE e.request_id = %s FOR UPDATE OF e''', (rid,), one=True)
    # Only the two people in the exchange can review it. Anyone else gets 404.
    if not exchange or uid not in (exchange['requester_id'], exchange['recipient_id']):
        abort(404)
    rating, comment = review_form()
    if rating is None:
        return redirect(url_for('profiles.reviews'))
    # Rules: the exchange must be COMPLETED, and one review per person
    # (the UNIQUE key on exchange_request_id and reviewer_id also blocks a second one).
    if exchange['status'] != 'COMPLETED':
        flash('You can review an exchange once it is completed.', 'error')
    elif query('SELECT review_id FROM Review WHERE exchange_request_id=%s AND reviewer_id=%s', (rid, uid), one=True):
        flash('You already reviewed this exchange. You can edit your review below.', 'error')
    else:
        # The reviewed user is the other person in the exchange.
        other = exchange['recipient_id'] if uid == exchange['requester_id'] else exchange['requester_id']
        execute('INSERT INTO Review (exchange_request_id, reviewer_id, reviewed_user_id, rating, comment) VALUES (%s,%s,%s,%s,%s)',
                (rid, uid, other, rating, comment))
        get_db().commit()
        flash('Review posted. Thanks for helping others choose.', 'success')
    return redirect(url_for('profiles.reviews'))


# FR-09: edit my review (Update). reviewer_id in the WHERE means it must be my own review.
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


# FR-09: delete my review (Delete). If no row was removed, it was not mine: 404.
@profiles.post('/reviews/<int:review_id>/delete')
@page_login_required
def delete_review(review_id):
    _, removed = execute('DELETE FROM Review WHERE review_id=%s AND reviewer_id=%s', (review_id, g.user['user_id']))
    if not removed:
        abort(404)
    get_db().commit()
    flash('Review deleted.', 'success')
    return redirect(url_for('profiles.reviews'))


# FR-10: send a report about a member (Create) and see my own reports (Read).
@profiles.route('/reports', methods=['GET', 'POST'])
@page_login_required
def reports():
    uid = g.user['user_id']
    # An empty form for the first visit.
    form = {'username': '', 'reason': '', 'details': '', 'chat': ''}
    if request.method == 'POST':
        form = {key: request.form.get(key, '').strip() for key in form}
        # Find the reported member by username. Deleted accounts cannot be reported.
        target = query("SELECT user_id, username FROM `User` WHERE username=%s AND status<>'DELETED'", (form['username'],), one=True)
        # If 'Include our conversation' is ticked, find our chat. user_low_id is always the smaller ID.
        chat = None
        if target and form['chat']:
            low, high = sorted((uid, target['user_id']))
            chat = query('SELECT conversation_id FROM Conversation WHERE user_low_id=%s AND user_high_id=%s', (low, high), one=True)
        # Check the input. Only the first problem is shown.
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
            # All good: save the report. Its status starts as OPEN (the column default).
            execute('INSERT INTO Report (reporter_id, reported_user_id, conversation_id, reason, details) VALUES (%s,%s,%s,%s,%s)',
                    (uid, target['user_id'], chat['conversation_id'] if chat else None, form['reason'], form['details'] or None))
            get_db().commit()
            flash('Report sent. An admin will review it and you can follow its status here.', 'success')
            return redirect(url_for('profiles.reports'))
    # Opened from 'Report this member' on a profile: fill in the username.
    elif request.args.get('user', '').isdigit():
        target = query('SELECT username FROM `User` WHERE user_id=%s', (int(request.args['user']),), one=True)
        form['username'] = target['username'] if target else ''
    # My own reports, newest first, with the reported member's name.
    sent = query('''
        SELECT r.reason, r.details, r.status, r.created_at, r.conversation_id,
               u.user_id, u.username, u.full_name, u.status AS user_status
        FROM Report r
        JOIN `User` u ON u.user_id = r.reported_user_id
        WHERE r.reporter_id = %s
        ORDER BY r.created_at DESC
        LIMIT 50''', (uid,))
    # A POST that reaches this line had an error, so it answers 400.
    status = 400 if request.method == 'POST' else 200
    return render_template('profile/reports.html', form=form, reasons=REASONS, sent=sent), status
