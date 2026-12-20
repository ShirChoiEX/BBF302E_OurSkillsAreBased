import sys
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts
from app import app
from db import connect

app.config['SERVER_NAME'] = 'localhost'
outbox = []
accounts.send_mail = lambda to, subject, text, button, link: outbox.append((to, link)) or True

client = app.test_client()
connection = connect()
cursor = connection.cursor(dictionary=True)
prefix = 'm4test_' + uuid.uuid4().hex[:8]
uids = []
checks = 0


def check(response, status, text=None):
    global checks
    body = response.get_data(as_text=True)
    assert response.status_code == status, (response.request.path, response.status_code, body[:300])
    assert text is None or text in body, (response.request.path, text)
    checks += 1
    return body


def path_of(link):
    return link.split('localhost', 1)[1]


def sql(statement, values=()):
    cursor.execute(statement, values)
    rows = cursor.fetchall() if cursor.with_rows else None
    connection.commit()
    return rows


try:
    email = prefix + '@example.com'
    form = {'full_name': 'Test Learner', 'username': prefix, 'email': email, 'password': 'FirstPass123', 'confirm': 'FirstPass123'}
    check(client.get('/register'), 200, 'Create an account')
    check(client.post('/register', data=dict(form, confirm='different1')), 400, 'do not match')
    check(client.post('/register', data=dict(form, username='a b')), 400, 'Usernames are')
    check(client.post('/register', data=form), 200, 'Check your inbox')
    uid = sql('SELECT user_id,status FROM `User` WHERE email=%s', (email,))[0]
    uids.append(uid['user_id'])
    uid = uid['user_id']
    assert outbox[-1][0] == email and '/verify/' in outbox[-1][1]
    first_link = path_of(outbox[-1][1])
    check(client.post('/register', data=form), 400, 'already exists')
    check(client.post('/login', data={'identifier': prefix, 'password': 'FirstPass123'}), 403, 'Confirm your email')
    check(client.post('/verify/resend', data={'email': email}), 200, 'Check your inbox')
    check(client.get(first_link), 400, 'no longer works')
    verify_link = path_of(outbox[-1][1])
    check(client.get(verify_link), 302)
    assert sql('SELECT status FROM `User` WHERE user_id=%s', (uid,))[0]['status'] == 'ACTIVE'
    check(client.get(verify_link, follow_redirects=True), 200, 'already confirmed')
    check(client.get('/verify/not-a-real-token'), 400)

    check(client.post('/login', data={'identifier': prefix, 'password': 'wrong-pass'}), 401, 'Wrong username')
    check(client.post('/login?next=/account', data={'identifier': email, 'password': 'FirstPass123'}), 302)
    first_token = client.get_cookie('token').value
    check(client.get('/account'), 200, email)
    check(client.get('/api/me/profile'), 200)

    check(client.post('/account/password', data={'current': 'nope', 'password': 'SecondPass123', 'confirm': 'SecondPass123'}, follow_redirects=True), 200, 'not correct')
    check(client.post('/account/password', data={'current': 'FirstPass123', 'password': 'SecondPass123', 'confirm': 'SecondPass123'}, follow_redirects=True), 200, 'Password changed')
    check(client.get('/api/me/profile', headers={'Authorization': 'Bearer ' + first_token}), 401)
    check(client.get('/account'), 200)

    new_email = prefix + '.new@example.com'
    check(client.post('/account/email', data={'email': new_email, 'password': 'SecondPass123'}, follow_redirects=True), 200, 'confirmation link')
    assert outbox[-1][0] == new_email
    check(client.get(path_of(outbox[-1][1]), follow_redirects=True), 200, 'You now sign in with')
    assert sql('SELECT email FROM `User` WHERE user_id=%s', (uid,))[0]['email'] == new_email
    check(client.post('/account/email', data={'email': 'demo2@example.com', 'password': 'SecondPass123'}, follow_redirects=True), 200, 'Another account')

    session_token = client.get_cookie('token').value
    check(client.post('/logout', follow_redirects=True), 200, 'signed out')
    check(client.get('/api/me/profile', headers={'Authorization': 'Bearer ' + session_token}), 401)
    check(client.get('/account'), 302)

    check(client.post('/forgot', data={'email': 'nobody@example.com'}), 200, 'If an active account')
    sent = len(outbox)
    check(client.post('/forgot', data={'email': new_email}), 200, 'If an active account')
    assert len(outbox) == sent + 1
    reset_link = path_of(outbox[-1][1])
    check(client.get(reset_link), 200, 'Choose a new password')
    check(client.post(reset_link, data={'password': 'short', 'confirm': 'short'}), 400)
    check(client.post(reset_link, data={'password': 'ThirdPass123', 'confirm': 'ThirdPass123'}), 302)
    check(client.get(reset_link), 400, 'no longer works')
    check(client.post('/login', data={'identifier': prefix, 'password': 'ThirdPass123'}), 302)

    check(client.post('/profile/edit', data={'bio': 'x', 'profile_image_url': 'ftp://bad', 'contact_email': '', 'contact_phone': ''}), 400, 'http')
    check(client.post('/profile/edit', data={'bio': 'x', 'profile_image_url': '', 'contact_email': 'bad', 'contact_phone': ''}), 400, 'contact email')
    check(client.post('/profile/edit', data={'bio': 'I teach Python on weekends.', 'profile_image_url': '',
                                             'contact_email': 'me@example.org', 'contact_phone': '+90 555 000 11 22'}), 302)
    page = check(client.get(f'/users/{uid}'), 200, 'I teach Python on weekends.')
    assert 'me@example.org' not in page and '555 000' not in page

    hashed = sql('SELECT password_hash FROM `User` WHERE user_id=3')[0]['password_hash']
    sql("INSERT INTO `User`(email,username,password_hash,full_name,status,verified_at) VALUES(%s,%s,%s,'Partner Person','ACTIVE',UTC_TIMESTAMP())",
        (prefix + 'b@example.com', prefix + 'b', hashed))
    partner = cursor.lastrowid
    uids.append(partner)
    sql("INSERT INTO UserProfile(user_id,contact_email) VALUES(%s,'partner@example.org')", (partner,))
    sql("INSERT INTO UserSkill(user_id,skill_id,skill_type) VALUES(%s,3,'OFFER')", (uid,))
    mine = cursor.lastrowid
    sql("INSERT INTO UserSkill(user_id,skill_id,skill_type) VALUES(%s,1,'OFFER')", (partner,))
    theirs = cursor.lastrowid
    low, high = sorted((uid, partner))
    sql('INSERT INTO Conversation(user_low_id,user_high_id) VALUES(%s,%s)', (low, high))
    chat = cursor.lastrowid
    sql("INSERT INTO ExchangeRequest(requester_skill_id,recipient_skill_id,status,responded_at) "
        "VALUES(%s,%s,'ACCEPTED',UTC_TIMESTAMP())", (mine, theirs))
    rid = cursor.lastrowid

    check(client.get('/contacts'), 200, 'Neither of you is sharing')
    check(client.post(f'/contacts/{rid}', data={'action': 'share'}, follow_redirects=True), 200, 'Waiting for Partner')
    sql('INSERT INTO ExchangeConsent(request_id,user_id) VALUES(%s,%s)', (rid, partner))
    check(client.get('/contacts'), 200, 'partner@example.org')
    check(client.post(f'/contacts/{rid}', data={'action': 'stop'}, follow_redirects=True), 200, 'stopped sharing')
    assert 'partner@example.org' not in check(client.get('/contacts'), 200)
    check(client.post('/contacts/1', data={'action': 'share'}), 404)

    check(client.get('/reviews'), 200, 'all caught up')
    sql("UPDATE ExchangeRequest SET status='COMPLETED',completed_at=UTC_TIMESTAMP() WHERE request_id=%s", (rid,))
    check(client.get('/reviews'), 200, 'Partner Person')
    check(client.post(f'/reviews/{rid}/new', data={'rating': '9'}, follow_redirects=True), 200, 'Choose a rating')
    check(client.post(f'/reviews/{rid}/new', data={'rating': '4', 'comment': 'Patient and clear.'}, follow_redirects=True), 200, 'Review posted')
    check(client.post(f'/reviews/{rid}/new', data={'rating': '5'}, follow_redirects=True), 200, 'already reviewed')
    review = sql('SELECT review_id FROM Review WHERE exchange_request_id=%s', (rid,))[0]['review_id']
    check(client.post(f'/reviews/{review}/edit', data={'rating': '5', 'comment': 'Great teacher.'}, follow_redirects=True), 200, 'Review updated')
    check(client.get(f'/users/{partner}'), 200, 'Great teacher.')
    check(client.post('/reviews/1/edit', data={'rating': '1'}), 404)

    check(client.post('/reports', data={'username': prefix, 'reason': 'Spam'}), 400, 'yourself')
    check(client.post('/reports', data={'username': prefix + 'b', 'reason': 'Made up'}), 400, 'Choose a reason')
    check(client.post('/reports', data={'username': prefix + 'b', 'reason': 'No-show', 'chat': '1', 'details': 'Missed twice.'}), 302)
    assert sql('SELECT conversation_id FROM Report WHERE reporter_id=%s', (uid,))[0]['conversation_id'] == chat
    check(client.post('/reports', data={'username': prefix + 'b', 'reason': 'Spam'}), 400, 'already have an open report')
    check(client.get(f'/reports?user={partner}'), 200, 'No-show')

    check(client.get('/admin/tokens'), 403)
    sql("UPDATE `User` SET role='ADMIN' WHERE user_id=%s", (uid,))
    check(client.get('/admin/tokens?purpose=RESET_PASSWORD&days=30'), 200, 'Email link audit')
    sql("UPDATE `User` SET role='USER' WHERE user_id=%s", (uid,))

    token = client.post('/api/login', json={'identifier': prefix + 'b', 'password': 'SkillsDemo2026!'}).get_json()['token']
    check(client.post('/api/logout', headers={'Authorization': 'Bearer ' + token}), 200)
    check(client.get('/api/me/profile', headers={'Authorization': 'Bearer ' + token}), 401)
    check(client.get(f'/api/users/{partner}?page=1'), 200, 'Great teacher.')

    check(client.post('/account/delete', data={'password': 'wrong'}, follow_redirects=True), 200, 'not deleted')
    check(client.post('/account/delete', data={'password': 'ThirdPass123'}, follow_redirects=True), 200, 'account is deleted')
    assert sql('SELECT status FROM `User` WHERE user_id=%s', (uid,))[0]['status'] == 'DELETED'
    check(client.get(f'/users/{uid}'), 404)
    check(client.get(f'/users/{partner}'), 200, 'Deleted user')
    print(f'PASS: {checks} checks for registration, email links, login/logout, password and email changes, consent, profile, reviews, reports and account deletion.')
finally:
    connection.rollback()
    if uids:
        marks = ','.join(['%s'] * len(uids))
        for statement in ('DELETE FROM Review WHERE reviewer_id IN ({0}) OR reviewed_user_id IN ({0})',
                          'DELETE FROM ExchangeConsent WHERE user_id IN ({0})',
                          'DELETE FROM Report WHERE reporter_id IN ({0}) OR reported_user_id IN ({0})',
                          'DELETE FROM ExchangeRequest WHERE requester_skill_id IN '
                          '(SELECT user_skill_id FROM UserSkill WHERE user_id IN ({0}))',
                          'DELETE FROM Conversation WHERE user_low_id IN ({0}) OR user_high_id IN ({0})',
                          'DELETE FROM UserSkill WHERE user_id IN ({0})',
                          'DELETE FROM AuthToken WHERE user_id IN ({0})',
                          'DELETE FROM `User` WHERE user_id IN ({0})'):
            cursor.execute(statement.format(marks), tuple(uids) * statement.count('{0}'))
        connection.commit()
    cursor.close()
    connection.close()
    print('Temporary test records removed.')
