"""FR-25 Delete: the requester can delete their own exchange request while it is PENDING."""
import sys
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts
from app import app
from db import connect

accounts.send_mail = lambda to, subject, text, button, link: True
connection = connect()
cursor = connection.cursor(dictionary=True)
results = []


def check(ok, label):
    results.append(bool(ok))
    print(('PASS ' if ok else 'FAIL ') + label)


def new_request(status='PENDING'):
    responded = 'UTC_TIMESTAMP()' if status != 'PENDING' else 'NULL'
    cursor.execute('INSERT INTO ExchangeRequest (requester_skill_id,recipient_skill_id,status,responded_at) '
                   f'VALUES (%s,%s,%s,{responded})', (skill_a, skill_b, status))
    connection.commit()
    return cursor.lastrowid


def exists(rid):
    connection.commit()          # end the read snapshot so the app's writes are visible
    cursor.execute('SELECT 1 FROM ExchangeRequest WHERE request_id=%s', (rid,))
    return cursor.fetchone() is not None


def bearer(name):
    token = app.test_client().post('/api/login', json={'identifier': f'deltest_{tag}_{name}',
                                                       'password': 'DeletePass1'}).get_json()['token']
    return {'Authorization': 'Bearer ' + token}


tag = uuid.uuid4().hex[:8]
users = []
try:
    for name in ('a', 'b', 'c'):
        cursor.execute('INSERT INTO `User` (email,username,password_hash,full_name,status,verified_at) '
                       "VALUES (%s,%s,%s,%s,'ACTIVE',UTC_TIMESTAMP())",
                       (f'deltest_{tag}_{name}@example.com', f'deltest_{tag}_{name}',
                        accounts.hash_password('DeletePass1'), f'Delete {name.upper()}'))
        users.append(cursor.lastrowid)
        cursor.execute('INSERT INTO UserProfile (user_id) VALUES (%s)', (cursor.lastrowid,))
    a, b, c = users
    cursor.execute("INSERT INTO UserSkill (user_id,skill_id,skill_type) VALUES (%s,3,'OFFER')", (a,))
    skill_a = cursor.lastrowid
    cursor.execute("INSERT INTO UserSkill (user_id,skill_id,skill_type) VALUES (%s,1,'OFFER')", (b,))
    skill_b = cursor.lastrowid
    cursor.execute('INSERT INTO Conversation (user_low_id,user_high_id) VALUES (%s,%s)', (min(a, b), max(a, b)))
    connection.commit()
    api = app.test_client()
    as_a, as_b, as_c = bearer('a'), bearer('b'), bearer('c')

    # JSON API: DELETE /api/exchanges/<id>
    rid = new_request()
    check(api.delete(f'/api/exchanges/{rid}').status_code == 401, 'no login gets 401')
    check(api.delete(f'/api/exchanges/{rid}', headers=as_c).status_code == 403, 'a non-participant gets 403')
    check(api.delete(f'/api/exchanges/{rid}', headers=as_b).status_code == 403 and exists(rid),
          'the recipient cannot delete it (403), and the request is kept')
    response = api.delete(f'/api/exchanges/{rid}', headers=as_a)
    check(response.status_code == 200 and response.get_json() == {'request_id': rid, 'deleted': True},
          'the requester deletes a PENDING request (200)')
    check(not exists(rid), 'the row is gone from ExchangeRequest')
    check(api.delete(f'/api/exchanges/{rid}', headers=as_a).status_code == 404, 'deleting it again gives 404')

    for status in ('ACCEPTED', 'REJECTED', 'CANCELED'):
        rid = new_request(status)
        check(api.delete(f'/api/exchanges/{rid}', headers=as_a).status_code == 409 and exists(rid),
              f'a {status} request cannot be deleted (409), and is kept')

    # Safety net: if something did point at a pending request, the RESTRICT key refuses the delete.
    rid = new_request()
    cursor.execute('INSERT INTO ExchangeConsent (request_id,user_id) VALUES (%s,%s)', (rid, a))
    connection.commit()
    check(api.delete(f'/api/exchanges/{rid}', headers=as_a).status_code == 409 and exists(rid),
          'a referencing ExchangeConsent row blocks the delete (409, ON DELETE RESTRICT)')
    cursor.execute('DELETE FROM ExchangeConsent WHERE request_id=%s', (rid,))
    connection.commit()

    # Web pages: the button and POST /exchanges/<id>/delete
    page_a, page_b = app.test_client(), app.test_client()
    page_a.post('/login', data={'identifier': f'deltest_{tag}_a', 'password': 'DeletePass1'})
    page_b.post('/login', data={'identifier': f'deltest_{tag}_b', 'password': 'DeletePass1'})
    form = f'/exchanges/{rid}/delete'
    check(form.encode() in page_a.get('/exchanges?status=PENDING').data, 'the requester sees "Delete request"')
    check(form.encode() not in page_b.get('/exchanges?status=PENDING').data, 'the recipient does not see it')
    cursor.execute('SELECT conversation_id FROM Conversation WHERE user_low_id=%s AND user_high_id=%s',
                   (min(a, b), max(a, b)))
    cid = cursor.fetchone()['conversation_id']
    check(form.encode() in page_a.get(f'/messages/{cid}').data, 'the button is also on the chat page')
    check(page_b.post(form).status_code == 403 and exists(rid), 'the recipient\'s form post gets 403')
    response = page_a.post(form, data={'next': f'/messages/{cid}#exchanges'})
    check(response.status_code == 302 and response.headers['Location'].endswith(f'/messages/{cid}#exchanges'),
          'the requester\'s form post redirects back to the chat')
    check(not exists(rid), 'the form post deleted the row')
    check(b'Exchange request deleted.' in page_a.get(f'/messages/{cid}').data, 'the page confirms the delete')
finally:
    connection.commit()
    for uid in users:
        cursor.execute('DELETE FROM ExchangeConsent WHERE user_id=%s', (uid,))
        cursor.execute('DELETE FROM ExchangeRequest WHERE requester_skill_id IN '
                       '(SELECT user_skill_id FROM UserSkill WHERE user_id=%s)', (uid,))
    for uid in users:
        for statement in ('DELETE FROM Conversation WHERE user_low_id=%s OR user_high_id=%s',
                          'DELETE FROM UserSkill WHERE user_id=%s', 'DELETE FROM AuthToken WHERE user_id=%s',
                          'DELETE FROM UserProfile WHERE user_id=%s', 'DELETE FROM `User` WHERE user_id=%s'):
            cursor.execute(statement, (uid,) * statement.count('%s'))
    connection.commit()

print(f'\n{sum(results)} of {len(results)} checks passed. Test accounts removed.')
sys.exit(0 if results and all(results) else 1)
