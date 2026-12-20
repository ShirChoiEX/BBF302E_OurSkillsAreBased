import json
import os
import re
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import app
from db import connect

MAILPIT = os.getenv('MAILPIT_URL', 'http://mailpit:8025')
client = app.test_client()
connection = connect()
cursor = connection.cursor(dictionary=True)
prefix = 'mailtest_' + uuid.uuid4().hex[:8]
results = []
mail_ids = []


def check(ok, label):
    results.append(bool(ok))
    print(('PASS ' if ok else 'FAIL ') + label)


def sql(statement, values=()):
    cursor.execute(statement, values)
    rows = cursor.fetchall() if cursor.with_rows else None
    connection.commit()
    return rows


def mailpit(path, method='GET', data=None):
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(MAILPIT + path, data=body, method=method,
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=10) as response:
        text = response.read()
    return json.loads(text) if method == 'GET' else None


def emails_to(address, count):
    for _ in range(30):
        found = [m for m in mailpit('/api/v1/messages?limit=500')['messages']
                 if any(t['Address'].lower() == address for t in m['To'])]
        if len(found) >= count:
            mail_ids.extend(m['ID'] for m in found if m['ID'] not in mail_ids)
            return found
        time.sleep(0.5)
    return []


def newest_link(address, count):
    found = emails_to(address, count)
    if not found:
        return None
    text = mailpit('/api/v1/message/' + found[0]['ID'])['Text']
    link = re.search(r'https?://\S+', text)
    return urlsplit(link.group(0)).path if link else None


def status(email):
    rows = sql('SELECT status,email FROM `User` WHERE email=%s', (email,))
    return rows[0]['status'] if rows else None


email = prefix + '@example.com'
new_email = prefix + '_new@example.com'
api_email = prefix + '_api@example.com'
form = {'full_name': 'Mail Test', 'username': prefix, 'email': email,
        'password': 'FirstPass123', 'confirm': 'FirstPass123'}
try:
    page = client.post('/register', data=form).get_data(as_text=True)
    check('Check your inbox' in page, 'register shows "Check your inbox"')
    check(status(email) == 'PENDING', 'new account is PENDING')
    first = newest_link(email, 1)
    check(first and first.startswith('/verify/'), 'confirmation email arrived in Mailpit')
    check(first and first not in page, 'the link is not shown on the page')
    response = client.post('/login', data={'identifier': prefix, 'password': 'FirstPass123'})
    check(response.status_code == 403, 'sign in before confirming is refused (403)')

    client.post('/verify/resend', data={'email': email})
    second = newest_link(email, 2)
    check(second and second != first, 'resend sends a new link')
    check(client.get(first).status_code == 400, 'old link no longer works (400)')
    check(client.get(second).status_code == 302, 'new link confirms the account')
    check(status(email) == 'ACTIVE', 'account is ACTIVE')
    check('already confirmed' in client.get(second, follow_redirects=True).get_data(as_text=True),
          'opening the link again says "already confirmed"')

    response = client.post('/login', data={'identifier': email, 'password': 'FirstPass123'})
    check(response.status_code == 302 and client.get_cookie('token'), 'sign in works after confirming')
    check(client.get('/login').status_code == 302, 'signed in: /login sends you home')
    check(client.get('/register').status_code == 302, 'signed in: /register sends you home')
    client.post('/logout')
    check(client.get('/login').status_code == 200, 'after sign out: /login shows the form')

    client.post('/forgot', data={'email': email})
    reset = newest_link(email, 3)
    check(reset and reset.startswith('/reset/'), 'reset email arrived in Mailpit')
    response = client.post(reset, data={'password': 'SecondPass123', 'confirm': 'SecondPass123'})
    check(response.status_code == 302, 'reset link sets a new password')
    check(client.get(reset).status_code == 400, 'reset link works only once (400)')
    response = client.post('/login', data={'identifier': email, 'password': 'SecondPass123'})
    check(response.status_code == 302, 'sign in with the new password works')

    client.post('/account/email', data={'email': new_email, 'password': 'SecondPass123'})
    change = newest_link(new_email, 1)
    check(change and change.startswith('/confirm-email/'), 'email change link went to the new address')
    check(status(email) == 'ACTIVE', 'login email does not change before the link is opened')
    client.get(change)
    check(status(new_email) == 'ACTIVE', 'login email changes after the link is opened')
    client.post('/logout')

    response = client.post('/api/register', json={'email': api_email, 'username': prefix + '_api',
                                                  'full_name': 'Api Test', 'password': 'FirstPass123'})
    check(response.status_code == 201, '/api/register returns 201')
    check(newest_link(api_email, 1), '/api/register sends the email to Mailpit')
finally:
    for address in (email, new_email, api_email):
        for row in sql('SELECT user_id FROM `User` WHERE email=%s', (address,)):
            sql('DELETE FROM AuthToken WHERE user_id=%s', (row['user_id'],))
            sql('DELETE FROM UserProfile WHERE user_id=%s', (row['user_id'],))
            sql('DELETE FROM `User` WHERE user_id=%s', (row['user_id'],))
    if mail_ids:
        mailpit('/api/v1/messages', 'DELETE', {'IDs': mail_ids})

print(f'\n{sum(results)} of {len(results)} checks passed. Test accounts and test emails removed.')
sys.exit(0 if results and all(results) else 1)
