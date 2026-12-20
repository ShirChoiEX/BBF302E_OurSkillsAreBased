import os
import sys
import time
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import jwt
import accounts
from accounts import password_error
from app import app
from db import connect

accounts.send_mail = lambda to, subject, text, button, link: True
client = app.test_client()
connection = connect()
cursor = connection.cursor(dictionary=True)
results = []


def check(ok, label):
    results.append(bool(ok))
    print(('PASS ' if ok else 'FAIL ') + label)


def claims(token):
    return jwt.decode(token, os.environ['JWT_SECRET'], algorithms=['HS256'])


tag = uuid.uuid4().hex[:8]
email, username = f'fixtest_{tag}@example.com', f'fixtest_{tag}'
password = '  spaced pass 1  '
try:
    check(password_error('ğğğğ', 'ğğğğ'), 'FR-01: 4 characters is refused')
    check(password_error('abcdefgh', 'abcdefgh') is None, 'FR-01: 8 characters is accepted')
    check(password_error('ğ' * 37, 'ğ' * 37), 'FR-01: over 72 bytes is refused')

    response = client.post('/api/register', json={'email': email, 'username': username,
                                                  'full_name': 'Fix Test', 'password': password})
    check(response.status_code == 201, 'FR-01: /api/register keeps spaces in the password')
    cursor.execute("UPDATE `User` SET status='ACTIVE',verified_at=UTC_TIMESTAMP() WHERE email=%s", (email,))
    connection.commit()

    response = client.post('/api/login', json={'identifier': username, 'password': password})
    check(response.status_code == 200, 'FR-02: /api/login works with the exact password')
    token = response.get_json().get('token', '')
    check(claims(token).get('role') == 'USER' and claims(token).get('sub'), 'FR-02: API token has user ID and role')
    response = client.post('/api/login', json={'identifier': username, 'password': password.strip()})
    check(response.status_code == 401, 'FR-02: password without the spaces is refused')

    client.post('/login', data={'identifier': email, 'password': password})
    cookie = client.get_cookie('token')
    check(cookie and claims(cookie.value).get('role') == 'USER', 'FR-02: website token has the role')
    client.post('/logout')

    bearer = {'Authorization': 'Bearer ' + token}
    check(client.get('/api/me/profile', headers=bearer).status_code == 200, 'NFR-01: signed in user is allowed')
    check(client.get('/api/admin/stats', headers=bearer).status_code == 403, 'NFR-01: wrong role gets 403')
    check(client.get('/api/admin/stats').status_code == 401, 'NFR-01: no login gets 401')
    client.post('/api/logout', headers=bearer)
    check(client.get('/api/me/profile', headers=bearer).status_code == 401, 'FR-02: token stops working after logout')

    del_token = client.post('/api/login', json={'identifier': username, 'password': password}).get_json().get('token', '')
    del_bearer = {'Authorization': 'Bearer ' + del_token}
    check(client.delete('/api/me', headers=del_bearer, json={'password': password.strip()}).status_code == 403,
          'FR-08: DELETE /api/me refuses password with spaces stripped')
    check(client.delete('/api/me', headers=del_bearer, json={'password': password}).status_code == 200,
          'FR-08: DELETE /api/me accepts exact password with leading/trailing spaces')

    users = []
    for name in ('a', 'b'):
        cursor.execute('INSERT INTO `User` (email,username,password_hash,full_name,status,verified_at) '
                       "VALUES (%s,%s,%s,%s,'ACTIVE',UTC_TIMESTAMP())",
                       (f'fixtest_{tag}_{name}@example.com', f'fixtest_{tag}_{name}',
                        accounts.hash_password('ConsentPass1'), f'Consent {name.upper()}'))
        users.append(cursor.lastrowid)
        cursor.execute('INSERT INTO UserProfile (user_id,contact_email) VALUES (%s,%s)',
                       (cursor.lastrowid, f'contact_{tag}_{name}@example.org'))
    a, b = users
    cursor.execute("INSERT INTO UserSkill (user_id,skill_id,skill_type) VALUES (%s,3,'OFFER')", (a,))
    skill_a = cursor.lastrowid
    cursor.execute("INSERT INTO UserSkill (user_id,skill_id,skill_type) VALUES (%s,1,'OFFER')", (b,))
    skill_b = cursor.lastrowid
    cursor.execute('INSERT INTO Conversation (user_low_id,user_high_id) VALUES (%s,%s)', (min(a, b), max(a, b)))
    cursor.execute("INSERT INTO ExchangeRequest (requester_skill_id,recipient_skill_id,status) "
                   "VALUES (%s,%s,'PENDING')", (skill_a, skill_b))
    rid = cursor.lastrowid
    connection.commit()

    client_a, client_b = app.test_client(), app.test_client()
    client_a.post('/login', data={'identifier': f'fixtest_{tag}_a', 'password': 'ConsentPass1'})
    client_b.post('/login', data={'identifier': f'fixtest_{tag}_b', 'password': 'ConsentPass1'})

    def consent_rows(uid):
        connection.commit()
        cursor.execute('SELECT consented_at,revoked_at FROM ExchangeConsent WHERE request_id=%s AND user_id=%s',
                       (rid, uid))
        return cursor.fetchall()

    def b_sees_a():
        return f'contact_{tag}_a@example.org' in client_b.get('/contacts').get_data(as_text=True)

    client_a.post(f'/contacts/{rid}', data={'action': 'share'})
    check(not consent_rows(a), 'FR-05: no consent on a PENDING exchange')
    cursor.execute("UPDATE ExchangeRequest SET status='ACCEPTED',responded_at=UTC_TIMESTAMP() WHERE request_id=%s", (rid,))
    connection.commit()

    client_a.post(f'/contacts/{rid}', data={'action': 'share'})
    check(len(consent_rows(a)) == 1 and not b_sees_a(), 'FR-05: one side sharing shows no contacts')
    client_b.post(f'/contacts/{rid}', data={'action': 'share'})
    check(b_sees_a(), 'FR-05: both sharing shows the contacts')

    first = consent_rows(a)[0]['consented_at']
    client_a.post(f'/contacts/{rid}', data={'action': 'stop'})
    rows = consent_rows(a)
    check(len(rows) == 1 and rows[0]['revoked_at'], 'FR-05: withdrawing sets revoked_at and keeps the record')
    check(not b_sees_a(), 'FR-05: after withdrawing, contacts are hidden')

    time.sleep(1.1)
    client_a.post(f'/contacts/{rid}', data={'action': 'share'})
    rows = consent_rows(a)
    check(len(rows) == 1, 'FR-05: giving consent again reuses the same record')
    check(rows[0]['revoked_at'] is None and rows[0]['consented_at'] > first,
          'FR-05: giving it again clears revoked_at and updates consented_at')
    check(b_sees_a(), 'FR-05: after giving it again, contacts are shown')

    second = rows[0]['consented_at']
    time.sleep(1.1)
    client_a.post(f'/contacts/{rid}', data={'action': 'share'})
    rows = consent_rows(a)
    check(len(rows) == 1 and rows[0]['revoked_at'] is None and rows[0]['consented_at'] > second,
          'FR-05: repeating an active consent updates consented_at only')
finally:
    cursor.execute('SELECT user_id FROM `User` WHERE email LIKE %s', (f'fixtest_{tag}%',))
    ids = [row['user_id'] for row in cursor.fetchall()]
    for statement in ('DELETE FROM ExchangeConsent WHERE user_id=%s',
                      'DELETE FROM ExchangeRequest WHERE requester_skill_id IN '
                      '(SELECT user_skill_id FROM UserSkill WHERE user_id=%s)',
                      'DELETE FROM Conversation WHERE user_low_id=%s OR user_high_id=%s',
                      'DELETE FROM UserSkill WHERE user_id=%s',
                      'DELETE FROM AuthToken WHERE user_id=%s',
                      'DELETE FROM UserProfile WHERE user_id=%s',
                      'DELETE FROM `User` WHERE user_id=%s'):
        for uid in ids:
            cursor.execute(statement, (uid,) * statement.count('%s'))
    connection.commit()

print(f'\n{sum(results)} of {len(results)} checks passed. Test accounts removed.')
sys.exit(0 if results and all(results) else 1)
