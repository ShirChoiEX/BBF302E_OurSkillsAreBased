"""FR-23: the chat page sends a message in place (JSON) and still works as a plain form."""
import sys
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts
from app import app
from db import connect

connection = connect()
cursor = connection.cursor(dictionary=True)
results = []


def check(ok, label):
    results.append(bool(ok))
    print(('PASS ' if ok else 'FAIL ') + label)


def stored():
    connection.commit()          # end the read snapshot so the app's writes are visible
    cursor.execute('SELECT message_id,sender_id,message_text,read_at FROM Message '
                   'WHERE conversation_id=%s ORDER BY message_id', (cid,))
    return cursor.fetchall()


def signed_in(name):
    client = app.test_client()
    client.post('/login', data={'identifier': f'chattest_{tag}_{name}', 'password': 'ChatPass1'})
    return client


def send(client, text, after=''):
    return client.post(f'/messages/{cid}', data={'message_text': text, 'after_id': after},
                       headers={'Accept': 'application/json'})


tag = uuid.uuid4().hex[:8]
users = []
cid = None
try:
    for name in ('a', 'b', 'c'):
        cursor.execute('INSERT INTO `User` (email,username,password_hash,full_name,status,verified_at) '
                       "VALUES (%s,%s,%s,%s,'ACTIVE',UTC_TIMESTAMP())",
                       (f'chattest_{tag}_{name}@example.com', f'chattest_{tag}_{name}',
                        accounts.hash_password('ChatPass1'), f'Chat {name.upper()}'))
        users.append(cursor.lastrowid)
        cursor.execute('INSERT INTO UserProfile (user_id) VALUES (%s)', (cursor.lastrowid,))
    a, b, c = users
    cursor.execute('INSERT INTO Conversation (user_low_id,user_high_id) VALUES (%s,%s)', (min(a, b), max(a, b)))
    cid = cursor.lastrowid
    connection.commit()
    page_a, page_b, page_c = signed_in('a'), signed_in('b'), signed_in('c')

    first = send(page_a, '<b>hello</b>')
    html = first.get_json()['html']
    check(first.status_code == 201 and html.count('data-message-id') == 1, 'sending returns the new bubble, no redirect')
    check('&lt;b&gt;hello&lt;/b&gt;' in html and '<b>' not in html, 'message text is escaped')
    rows = stored()
    check(len(rows) == 1 and rows[0]['message_text'] == '<b>hello</b>', 'the message is saved once')

    send(page_b, 'reply')
    second = send(page_a, 'thanks', rows[0]['message_id']).get_json()['html']
    check('hello' not in second and second.index('reply') < second.index('thanks'),
          'a reply that arrived meanwhile is included, in order')
    check(stored()[1]['read_at'] is not None, 'the reply shown is marked read')

    count = len(stored())
    check(send(page_a, '   ').status_code == 400 and send(page_a, 'x' * 2001).status_code == 400,
          'empty and too long messages are refused')
    check(send(page_c, 'intruder').status_code == 403, 'a non-participant is refused')
    check(send(app.test_client(), 'anonymous').status_code == 302, 'a signed out visitor is sent to sign in')
    check(len(stored()) == count, 'refused messages are not saved')

    plain = page_a.post(f'/messages/{cid}', data={'message_text': 'plain form'},
                        headers={'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8'})
    check(plain.status_code == 302 and stored()[-1]['message_text'] == 'plain form',
          'the form still works without JavaScript')
finally:
    connection.rollback()
    if cid:
        cursor.execute('DELETE FROM Message WHERE conversation_id=%s', (cid,))
        cursor.execute('DELETE FROM Conversation WHERE conversation_id=%s', (cid,))
    for user_id in users:
        cursor.execute('DELETE FROM UserProfile WHERE user_id=%s', (user_id,))
        cursor.execute('DELETE FROM `User` WHERE user_id=%s', (user_id,))
    connection.commit()
    connection.close()

print(f'{sum(results)}/{len(results)} passed')
sys.exit(0 if results and all(results) else 1)
