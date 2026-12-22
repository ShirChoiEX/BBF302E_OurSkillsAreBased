import hashlib
import os
import re
import secrets
import bcrypt
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from db import execute, get_db, query
from auth import current_user, issue_token, page_admin_required, page_login_required, revoke
from mailer import send_mail

accounts = Blueprint('accounts', __name__)

# Simple email format check: something@something.something with no spaces.
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

# Usernames: 3 to 50 letters, numbers, dots, dashes or underscores.
USERNAME = re.compile(r'^[A-Za-z0-9._-]{3,50}$')


# SHA-256 of an email link code. Only this hash is stored in AuthToken.
def sha(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


# Full address for links in emails: APP_URL if it is set, otherwise the address of the current request.
def full_link(endpoint, **values):
    if os.getenv('APP_URL'):
        return os.environ['APP_URL'].rstrip('/') + url_for(endpoint, **values)
    return url_for(endpoint, _external=True, **values)


# bcrypt hash with a new random salt, used whenever a password is saved.
def hash_password(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


# True if the typed password matches the stored bcrypt hash. bcrypt reads only 72 bytes, so longer is refused.
def password_matches(password, password_hash):
    return len(password.encode()) <= 72 and bcrypt.checkpw(password.encode(), password_hash.encode())


# Password rules: 8 to 72 characters and both boxes the same. Returns an error message or None.
def password_error(password, confirm):
    if len(password) < 8 or len(password.encode()) > 72:
        return 'Use a password of 8 to 72 characters.'
    if password != confirm:
        return 'The two passwords do not match.'
    return None


# Sign up checks: email format, username format, full name, email and username still free, password rules.
def signup_error(email, username, full_name, password, confirm):
    if not EMAIL.match(email) or len(email) > 254:
        return 'Enter a valid email address.'
    if not USERNAME.match(username):
        return 'Usernames are 3 to 50 characters: letters, numbers, dots, dashes or underscores.'
    if not full_name or len(full_name) > 100:
        return 'Enter your full name (up to 100 characters).'
    taken = query('SELECT email,username FROM `User` WHERE email=%s OR username=%s', (email, username))
    if any(row['email'].lower() == email for row in taken):
        return 'An account with this email already exists.'
    if taken:
        return 'This username is taken.'
    return password_error(password, confirm)


# Create an email link: delete older unused links of the same kind, store only the SHA-256 of the code, return the code for the email.
def new_token(user_id, purpose, minutes, pending_email=None):
    raw = secrets.token_urlsafe(32)
    execute('DELETE FROM AuthToken WHERE user_id=%s AND purpose=%s AND used_at IS NULL', (user_id, purpose))
    execute('INSERT INTO AuthToken (user_id,token_hash,purpose,expires_at,pending_email) '
            'VALUES (%s,%s,%s,UTC_TIMESTAMP() + INTERVAL %s MINUTE,%s)',
            (user_id, sha(raw), purpose, minutes, pending_email))
    return raw


# Find a link by the SHA-256 of its code and its purpose, and lock the row. fresh is 1 while the link has not expired.
def find_token(raw, purpose):
    return query('SELECT t.token_id,t.user_id,t.pending_email,t.used_at,'
                 't.expires_at > UTC_TIMESTAMP() AS fresh,u.status,u.email '
                 'FROM AuthToken t JOIN `User` u ON u.user_id=t.user_id '
                 'WHERE t.token_hash=%s AND t.purpose=%s FOR UPDATE', (sha(raw), purpose), one=True)

# Create a 24 hour confirmation link and email it.
def send_verification(user_id, email):
    raw = new_token(user_id, 'VERIFY_EMAIL', 24 * 60)
    return send_mail(email, 'Confirm your email for Swapademy',
                     'Welcome to Swapademy! Confirm your email address to activate your account. '
                     'This link works for 24 hours.',
                     'Confirm my email', full_link('accounts.verify', token=raw))


# Sign up in one transaction: User (PENDING), an empty UserProfile and the link. If the email fails, undo everything.
def create_account(email, username, full_name, password):
    user_id, _ = execute('INSERT INTO `User` (email,username,password_hash,full_name) VALUES (%s,%s,%s,%s)',
                         (email, username, hash_password(password), full_name))
    execute('INSERT INTO UserProfile (user_id) VALUES (%s)', (user_id,))
    if not send_verification(user_id, email):
        get_db().rollback()
        return None
    get_db().commit()
    return user_id


# Find the account by email or username and check the password. Returns the row or None.
def check_login(identifier, password):
    rows = query('SELECT user_id,email,password_hash,role,status FROM `User` WHERE email=%s OR username=%s',
                 (identifier, identifier))
    if len(rows) == 1 and password_matches(password, rows[0]['password_hash']):
        return rows[0]
    return None


# Sign the browser in: put a new one hour login token in an HttpOnly, SameSite=Lax cookie.
def start_session(response, user):
    response.set_cookie('token', issue_token(user['user_id'], user['password_hash'], user['role']), max_age=3600,
                        httponly=True, samesite='Lax', secure=request.is_secure)
    return response


# Only allow return addresses on this site (one leading slash, no // and no backslash), so nobody can redirect users elsewhere.
def safe_next(target):
    if not target or not target.startswith('/') or target.startswith('//') or '\\' in target:
        return None
    return target



# FR-01 sign up page. Refused when already signed in.
@accounts.route('/register', methods=['GET', 'POST'])
def register():
    if current_user():
        flash('You are already signed in. Sign out first to create another account.', 'info')
        return redirect(url_for('index'))
    if request.method == 'POST':
        form = request.form
        email = form.get('email', '').strip().lower()
        username = form.get('username', '').strip()
        full_name = form.get('full_name', '').strip()
        password = form.get('password', '')
        error = signup_error(email, username, full_name, password, form.get('confirm', ''))
        if error:
            flash(error, 'error')
            return render_template('auth/register.html', form=form), 400
        if create_account(email, username, full_name, password) is None:
            flash('We could not send the confirmation email. Check the address and try again.', 'error')
            return render_template('auth/register.html', form=form), 503
        return render_template('message.html', title='Check your inbox',
                               text=f'We sent a confirmation link to {email}. Open it within 24 hours to activate your account.',
                               link=url_for('accounts.resend'), link_text='Did not get it? Send a new link')
    return render_template('auth/register.html', form={})


# FR-01 confirmation link: activates the PENDING account once. A second click only says it is already confirmed.
@accounts.get('/verify/<token>')
def verify(token):
    row = find_token(token, 'VERIFY_EMAIL')
    if row and row['used_at'] and row['status'] == 'ACTIVE':
        flash('Your email is already confirmed. You can sign in.', 'success')
        return redirect(url_for('index' if current_user() else 'accounts.login'))
    if not row or row['used_at'] or not row['fresh'] or row['status'] != 'PENDING':
        return render_template('message.html', title='This link no longer works',
                               text='Confirmation links expire after 24 hours and stop working when a newer one is sent.',
                               link=url_for('accounts.resend'), link_text='Send a new link'), 400
    execute('UPDATE AuthToken SET used_at=UTC_TIMESTAMP() WHERE token_id=%s', (row['token_id'],))
    execute("UPDATE `User` SET status='ACTIVE',verified_at=UTC_TIMESTAMP() WHERE user_id=%s AND status='PENDING'",
            (row['user_id'],))
    get_db().commit()
    flash('Email confirmed. Your account is active, so you can sign in now.', 'success')
    return redirect(url_for('index' if current_user() else 'accounts.login'))


# FR-01 send a new confirmation link to a PENDING account. Unknown emails get the same message.
@accounts.route('/verify/resend', methods=['GET', 'POST'])
def resend():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        user = query("SELECT user_id,email FROM `User` WHERE email=%s AND status='PENDING' FOR UPDATE", (email,), one=True)
        if user:
            if not send_verification(user['user_id'], user['email']):
                get_db().rollback()
                flash('We could not send the email right now. Try again in a minute.', 'error')
                return render_template('auth/email_form.html', mode='resend', email=email), 503
            get_db().commit()
        return render_template('message.html', title='Check your inbox',
                               text='If an unconfirmed account uses this email, a new confirmation link is on its way. '
                                    'Older links no longer work.',
                               link=url_for('accounts.login'), link_text='Back to sign in')
    return render_template('auth/email_form.html', mode='resend', email=request.args.get('email', ''))


# FR-02 sign in: wrong details 401, unconfirmed 403, closed or banned refused, otherwise set the login cookie.
@accounts.route('/login', methods=['GET', 'POST'])
def login():
    if current_user():
        flash('You are already signed in. Sign out first to use another account.', 'info')
        return redirect(url_for('index'))
    if request.method == 'POST':
        identifier = request.form.get('identifier', '').strip()
        user = check_login(identifier, request.form.get('password', ''))
        if user is None:
            flash('Wrong username, email or password.', 'error')
        elif user['status'] == 'PENDING':
            flash('Confirm your email before signing in. We can send you a new link.', 'info')
            return render_template('auth/login.html', identifier=identifier, pending_email=user['email']), 403
        elif user['status'] != 'ACTIVE':
            flash('This account is closed or suspended, so it cannot sign in.', 'error')
        else:
            execute('UPDATE `User` SET last_active_at=UTC_TIMESTAMP() WHERE user_id=%s', (user['user_id'],))
            get_db().commit()
            flash('Signed in. Welcome back!', 'success')
            target = safe_next(request.args.get('next')) or url_for('profiles.public_profile', uid=user['user_id'])
            return start_session(redirect(target), user)
        return render_template('auth/login.html', identifier=identifier), 401
    return render_template('auth/login.html', identifier='')


# FR-02 sign out: revoke the token on the server and delete the cookie.
@accounts.post('/logout')
def logout():
    revoke(request.cookies.get('token'))
    response = redirect(url_for('index'))
    response.delete_cookie('token')
    flash('You are signed out.', 'success')
    return response



# FR-03 forgot password: email a 30 minute reset link to an ACTIVE account. Unknown emails get the same message.
@accounts.route('/forgot', methods=['GET', 'POST'])
def forgot():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        user = query("SELECT user_id,email FROM `User` WHERE email=%s AND status='ACTIVE' FOR UPDATE", (email,), one=True)
        if user:
            raw = new_token(user['user_id'], 'RESET_PASSWORD', 30)
            sent = send_mail(user['email'], 'Reset your Swapademy password',
                             'Someone asked to reset the password for your Swapademy account. '
                             'This link works for 30 minutes and only once.',
                             'Choose a new password', full_link('accounts.reset', token=raw))
            if not sent:
                get_db().rollback()
                flash('We could not send the email right now. Try again in a minute.', 'error')
                return render_template('auth/email_form.html', mode='forgot', email=email), 503
            get_db().commit()
        return render_template('message.html', title='Check your inbox',
                               text='If an active account uses this email, a reset link is on its way. It works for 30 minutes.',
                               link=url_for('accounts.login'), link_text='Back to sign in')
    return render_template('auth/email_form.html', mode='forgot', email='')


# FR-03 reset with the email link: works once and within 30 minutes, and signs out every device.
@accounts.route('/reset/<token>', methods=['GET', 'POST'])
def reset(token):
    row = find_token(token, 'RESET_PASSWORD')
    if not row or row['used_at'] or not row['fresh'] or row['status'] != 'ACTIVE':
        return render_template('message.html', title='This link no longer works',
                               text='Reset links work once and expire after 30 minutes.',
                               link=url_for('accounts.forgot'), link_text='Request a new link'), 400
    if request.method == 'POST':
        password = request.form.get('password', '')
        error = password_error(password, request.form.get('confirm', ''))
        if error:
            flash(error, 'error')
            return render_template('auth/reset.html', token=token), 400
        execute('UPDATE `User` SET password_hash=%s WHERE user_id=%s', (hash_password(password), row['user_id']))
        execute('UPDATE AuthToken SET used_at=UTC_TIMESTAMP() WHERE token_id=%s', (row['token_id'],))
        get_db().commit()
        flash('Password changed. Sign in with your new password; other sessions were signed out.', 'success')
        response = redirect(url_for('accounts.login'))
        response.delete_cookie('token')
        return response
    return render_template('auth/reset.html', token=token)


# Account settings page: password, login email and delete account.
@accounts.get('/account')
@page_login_required
def account():
    return render_template('auth/account.html')


# FR-03 change password with the current one. Other devices are signed out; this browser gets a new token.
@accounts.post('/account/password')
@page_login_required
def change_password():
    user = query('SELECT user_id,password_hash,role FROM `User` WHERE user_id=%s FOR UPDATE', (g.user['user_id'],), one=True)
    if not password_matches(request.form.get('current', ''), user['password_hash']):
        flash('Your current password is not correct.', 'error')
        return redirect(url_for('accounts.account'))
    password = request.form.get('password', '')
    error = password_error(password, request.form.get('confirm', ''))
    if error:
        flash(error, 'error')
        return redirect(url_for('accounts.account'))
    user['password_hash'] = hash_password(password)
    execute('UPDATE `User` SET password_hash=%s WHERE user_id=%s', (user['password_hash'], user['user_id']))
    get_db().commit()
    flash('Password changed. Your other sessions were signed out.', 'success')
    return start_session(redirect(url_for('accounts.account')), user)


# FR-04 start an email change: check password and address, store pending_email, send the link to the NEW address.
@accounts.post('/account/email')
@page_login_required
def change_email():
    user = query('SELECT user_id,email,password_hash FROM `User` WHERE user_id=%s FOR UPDATE', (g.user['user_id'],), one=True)
    email = request.form.get('email', '').strip().lower()
    if not password_matches(request.form.get('password', ''), user['password_hash']):
        flash('Your password is not correct.', 'error')
    elif not EMAIL.match(email) or len(email) > 254:
        flash('Enter a valid email address.', 'error')
    elif email == user['email'].lower():
        flash('This is already your login email.', 'error')
    elif query('SELECT user_id FROM `User` WHERE email=%s', (email,), one=True):
        flash('Another account already uses this email.', 'error')
    else:
        raw = new_token(user['user_id'], 'CHANGE_EMAIL', 24 * 60, email)
        if send_mail(email, 'Confirm your new Swapademy email',
                     f'Confirm that you want to use {email} to sign in to Swapademy. This link works for 24 hours.',
                     'Confirm new email', full_link('accounts.confirm_email', token=raw)):
            get_db().commit()
            flash(f'We sent a confirmation link to {email}. Your login email changes when you open it.', 'success')
        else:
            get_db().rollback()
            flash('We could not send the email. Check the address and try again.', 'error')
    return redirect(url_for('accounts.account'))


# FR-04 confirm the new email: User.email changes only now, unless another account took the address meanwhile.
@accounts.get('/confirm-email/<token>')
def confirm_email(token):
    row = find_token(token, 'CHANGE_EMAIL')
    if row and row['used_at'] and row['email'] == row['pending_email']:
        flash('Your new email is already confirmed.', 'success')
        return redirect(url_for('accounts.account' if current_user() else 'accounts.login'))
    if not row or row['used_at'] or not row['fresh'] or row['status'] != 'ACTIVE':
        return render_template('message.html', title='This link no longer works',
                               text='Email change links expire after 24 hours and stop working when a newer one is sent.',
                               link=url_for('accounts.account'), link_text='Go to account settings'), 400
    if query('SELECT user_id FROM `User` WHERE email=%s AND user_id<>%s', (row['pending_email'], row['user_id']), one=True):
        return render_template('message.html', title='This email is now taken',
                               text='Another account started using this address after you asked for the change.',
                               link=url_for('accounts.account'), link_text='Go to account settings'), 409
    execute('UPDATE `User` SET email=%s WHERE user_id=%s', (row['pending_email'], row['user_id']))
    execute('UPDATE AuthToken SET used_at=UTC_TIMESTAMP() WHERE token_id=%s', (row['token_id'],))
    get_db().commit()
    flash(f"Done. You now sign in with {row['pending_email']}.", 'success')
    return redirect(url_for('accounts.account' if current_user() else 'accounts.login'))



# FR-05 contacts page (Q-02): accepted or completed exchanges, with partner details only while both share.
@accounts.get('/contacts')
@page_login_required
def contacts():
    uid = g.user['user_id']
    # Query 1: my accepted or completed exchanges, one card each.
    # For each one: who my partner is, what we each teach, and if each of us is sharing.
    # Sharing: 1 = yes, 0 = stopped, NULL = never shared.
    exchanges = query('''
        SELECT e.request_id, e.status, e.requester_id,
               u.user_id AS partner_id, u.full_name AS partner_name, pp.profile_image_url AS partner_image,
               s1.skill_name AS requester_skill, s2.skill_name AS recipient_skill,
               (SELECT revoked_at IS NULL FROM ExchangeConsent c
                 WHERE c.request_id = e.request_id AND c.user_id = %s) AS i_share,
               (SELECT revoked_at IS NULL FROM ExchangeConsent c
                 WHERE c.request_id = e.request_id AND c.user_id = u.user_id) AS they_share
        FROM ExchangeRequestUsers e
        JOIN `User` u ON u.user_id = IF(e.requester_id = %s, e.recipient_id, e.requester_id)
        JOIN UserProfile pp ON pp.user_id = u.user_id
        JOIN UserSkill l1 ON l1.user_skill_id = e.requester_skill_id
        JOIN Skill s1 ON s1.skill_id = l1.skill_id
        JOIN UserSkill l2 ON l2.user_skill_id = e.recipient_skill_id
        JOIN Skill s2 ON s2.skill_id = l2.skill_id
        WHERE %s IN (e.requester_id, e.recipient_id) AND e.status IN ('ACCEPTED', 'COMPLETED')
        ORDER BY e.created_at DESC''', (uid, uid, uid))

    # Query 2 (Q-02): the partner's contact email and phone, only for exchanges
    # where both consent rows are active (HAVING count = 2). Otherwise nothing is returned.
    shared = query('''
        SELECT e.request_id, p.contact_email, p.contact_phone
        FROM ExchangeRequestUsers e
        JOIN ExchangeConsent c ON c.request_id = e.request_id
        JOIN `User` partner ON partner.user_id = IF(e.requester_id = %s, e.recipient_id, e.requester_id)
        JOIN UserProfile p ON p.user_id = partner.user_id
        WHERE %s IN (e.requester_id, e.recipient_id) AND e.status IN ('ACCEPTED', 'COMPLETED')
        GROUP BY e.request_id, p.contact_email, p.contact_phone
        HAVING COUNT(CASE WHEN c.revoked_at IS NULL THEN 1 END) = 2''', (uid, uid))
    details = {row['request_id']: row for row in shared}
    return render_template('auth/contacts.html', exchanges=exchanges, details=details)


# FR-05 share or stop sharing: only the two participants of an accepted or completed exchange (others get 404).
@accounts.post('/contacts/<int:rid>')
@page_login_required
def set_consent(rid):
    uid = g.user['user_id']
    row = query('''
        SELECT e.status, rs.user_id AS requester_id, ts.user_id AS recipient_id
        FROM ExchangeRequest e
        JOIN UserSkill rs ON rs.user_skill_id = e.requester_skill_id
        JOIN UserSkill ts ON ts.user_skill_id = e.recipient_skill_id
        WHERE e.request_id = %s FOR UPDATE OF e''', (rid,), one=True)
    if not row or uid not in (row['requester_id'], row['recipient_id']):
        abort(404)
    if row['status'] not in ('ACCEPTED', 'COMPLETED'):
        flash('You can share contact details once the exchange is accepted.', 'error')
    elif request.form.get('action') == 'share':
        execute('INSERT INTO ExchangeConsent (request_id,user_id) VALUES (%s,%s) '
                'ON DUPLICATE KEY UPDATE consented_at=UTC_TIMESTAMP(), revoked_at=NULL', (rid, uid))
        get_db().commit()
        flash('You agreed to share your contact details for this exchange.', 'success')
    else:
        execute('UPDATE ExchangeConsent SET revoked_at=UTC_TIMESTAMP() '
                'WHERE request_id=%s AND user_id=%s AND revoked_at IS NULL', (rid, uid))
        get_db().commit()
        flash('You stopped sharing your contact details for this exchange.', 'success')
    return redirect(url_for('accounts.contacts'))


# Q-01 admin link audit: per account, waiting and expired links, filtered by purpose and period.
@accounts.get('/admin/tokens')
@page_admin_required
def token_audit():
    purpose = request.args.get('purpose', '')
    if purpose not in ('', 'VERIFY_EMAIL', 'RESET_PASSWORD', 'CHANGE_EMAIL'):
        purpose = ''
    days = request.args.get('days', '365')
    days = int(days) if days in ('7', '30', '365', '3650') else 365
    rows = query('''
        SELECT u.user_id, u.username, u.status,
               COUNT(*) AS tokens,
               SUM(CASE WHEN t.used_at IS NULL AND t.expires_at > UTC_TIMESTAMP() THEN 1 ELSE 0 END) AS waiting,
               SUM(CASE WHEN t.used_at IS NULL AND t.expires_at <= UTC_TIMESTAMP() THEN 1 ELSE 0 END) AS expired,
               MAX(t.created_at) AS last_created
        FROM AuthToken t
        JOIN `User` u ON u.user_id = t.user_id
        WHERE (%s = '' OR t.purpose = %s) AND t.created_at >= UTC_TIMESTAMP() - INTERVAL %s DAY
        GROUP BY u.user_id, u.username, u.status
        HAVING waiting > 0 OR expired > 0
        ORDER BY expired DESC, waiting DESC, u.user_id''', (purpose, purpose, days))
    return render_template('auth/tokens.html', rows=rows, purpose=purpose, days=days)


# Admin clean up: delete links that were never used and have expired.
@accounts.post('/admin/tokens/cleanup')
@page_admin_required
def token_cleanup():
    _, removed = execute('DELETE FROM AuthToken WHERE used_at IS NULL AND expires_at <= UTC_TIMESTAMP()')
    get_db().commit()
    flash(f'Removed {removed} expired, unused links.', 'success')
    return redirect(url_for('accounts.token_audit'))
