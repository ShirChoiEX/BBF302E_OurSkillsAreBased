"""Real MySQL checks for FR-15 to FR-19. Temporary users, their records and changed settings are restored."""
import logging
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bcrypt
from app import app
from db import connect

client = app.test_client()
connection = connect()
connection.autocommit = True
cursor = connection.cursor(dictionary=True)
prefix = 'admtest_' + uuid.uuid4().hex[:8]
PASSWORD = 'Temporary-Pass-1'
uids = []
checks = 0


class AccessLog(logging.Handler):
    """Keep the log lines the app really writes, so a disabled log level fails the test."""
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


access_log = AccessLog()
app.logger.addHandler(access_log)


def sql(statement, values=()):
    cursor.execute(statement, values)
    return cursor.fetchall() if cursor.with_rows else cursor.lastrowid


def call(method, path, expected=200, token=None, data=None):
    global checks
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    response = app.test_client().open(path, method=method, headers=headers, json=data)
    assert response.status_code == expected, (method, path, response.status_code, response.get_data(as_text=True)[:500])
    checks += 1
    return response.get_json()


def web(method, path, token=None, expected=200, form=None):
    """Use a page the way a browser does: cookie session, form post, then follow the redirect."""
    global checks
    browser = app.test_client()
    if token:
        browser.set_cookie('token', token)
    response = browser.open(path, method=method, data=form, follow_redirects=method == 'POST')
    html = response.get_data(as_text=True)
    assert response.status_code == expected, (method, path, response.status_code, html[:500])
    checks += 1
    return html


settings_before = sql('SELECT * FROM SystemSetting')
try:
    hashed = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(4)).decode()
    this_week = date.fromisoformat(str(sql('SELECT UTC_DATE() AS d')[0]['d']))
    this_week -= timedelta(days=this_week.weekday())
    last_week = this_week - timedelta(days=7)
    tokens = []

    # The admin is created first so the statistics can be compared before and after.
    for i, role in enumerate(['ADMIN', 'USER', 'USER', 'USER']):
        name = f'{prefix}_{i}'
        uid = sql("INSERT INTO `User`(email,username,password_hash,full_name,role,status,verified_at) "
                  "VALUES(%s,%s,%s,'Temporary Admin Test',%s,'ACTIVE',UTC_TIMESTAMP())",
                  (name + '@example.com', name, hashed, role))
        uids.append(uid)
        sql('INSERT INTO UserProfile(user_id) VALUES(%s)', (uid,))
        tokens.append(call('POST', '/api/login', data={'identifier': name, 'password': PASSWORD})['token'])
        if i == 0:
            stats_before = call('GET', '/api/admin/stats', token=tokens[0])
    admin_id, a, b, c = uids
    tm, ta, tb, tc = tokens
    sql('UPDATE `User` SET created_at=%s WHERE user_id IN (%s,%s)', (last_week, b, c))

    # Access: every admin route and page refuses members and guests.
    for path in ('/api/admin/reports', '/api/admin/reports/priority', '/api/admin/stats', '/api/admin/activity', '/api/admin/settings'):
        call('GET', path, 403, ta)
        call('GET', path, 401)
    for path in ('/admin', '/admin/reports', '/admin/settings', '/ranking'):
        web('GET', path, expected=302)

    skill = sql('SELECT skill_id FROM Skill WHERE is_active=TRUE ORDER BY skill_id LIMIT 1')[0]['skill_id']
    listing = {u: sql("INSERT INTO UserSkill(user_id,skill_id,skill_type,proficiency) VALUES(%s,%s,'OFFER','BEGINNER')", (u, skill)) for u in (a, b, c)}
    def chat(x, y):
        return sql('INSERT INTO Conversation(user_low_id,user_high_id) VALUES(%s,%s)', (min(x, y), max(x, y)))
    chats = {'ab': chat(a, b), 'bc': chat(b, c), 'ac': chat(a, c)}
    def propose(where, x, y, status='PENDING'):
        answered = 'NULL' if status in ('PENDING', 'CANCELED') else 'UTC_TIMESTAMP()'
        done = 'UTC_TIMESTAMP()' if status == 'COMPLETED' else 'NULL'
        return sql('INSERT INTO ExchangeRequest(requester_skill_id,recipient_skill_id,'
                   f'status,created_at,responded_at,completed_at) VALUES(%s,%s,%s,UTC_TIMESTAMP(),{answered},{done})',
                   (listing[x], listing[y], status))
    sql("INSERT INTO Message(conversation_id,sender_id,message_text) VALUES(%s,%s,'First <b>line</b>'),(%s,%s,'Second line')",
        (chats['ab'], a, chats['ab'], b))

    # FR-17: filters by status, reason and date, alone and together.
    tag = prefix[-8:]
    old = call('POST', '/api/reports', 201, ta, {'reported_user_id': b, 'reason': f'Spam {tag} 100%'})['report_id']
    new = call('POST', '/api/reports', 201, ta, {'reported_user_id': b, 'conversation_id': chats['ab'], 'reason': f'No-show {tag}'})['report_id']
    other = call('POST', '/api/reports', 201, tb, {'reported_user_id': c, 'reason': f'Spam {tag}'})['report_id']
    sql("UPDATE Report SET created_at='2001-05-10 23:59:59' WHERE report_id=%s", (old,))
    def found(**filters):
        rows = call('GET', '/api/admin/reports?' + '&'.join(f'{k}={v}' for k, v in filters.items()), token=tm)
        return {row['report_id'] for row in rows} & {old, new, other}
    assert found(reason=tag) == {old, new, other}
    assert found(reason='spam%20' + tag) == {old, other}
    assert found(reason=tag + '%20100%25') == {old}, 'percent signs are ordinary text'
    assert found(**{'from': '2001-05-10', 'to': '2001-05-10'}) == {old}, 'both days are included'
    assert found(to='2001-05-09') == set() and found(**{'from': '2001-05-11', 'reason': tag}) == {new, other}
    assert found(to='9999-12-31', reason=tag) == {old, new, other}
    assert found(status='OPEN', reason='spam%20' + tag, to='2001-12-31') == {old}
    assert found(status='RESOLVED', reason=tag) == set()
    for bad in ('from=10-05-2001', 'to=2001-02-30', 'from=2002-01-01&to=2001-01-01', 'status=CLOSED', 'page=0'):
        call('GET', '/api/admin/reports?' + bad, 400, tm)
    html = web('GET', f'/admin/reports?reason={tag}&status=OPEN', tm)
    assert all(f'#{n}<' in html for n in (old, new, other))
    assert 'Invalid from date' in web('GET', '/admin/reports?from=nonsense', tm)

    # Q-07: repeated open reports first, with earlier resolved ones counted.
    def priority(uid, minimum=2):
        return next((r for r in call('GET', f'/api/admin/reports/priority?min_open={minimum}', token=tm) if r['user_id'] == uid), None)
    row = priority(b)
    assert (row['open_reports'], row['resolved_before'], row['conversations_to_check']) == (2, 0, 1)
    assert row['open_report_ids'] == f'{old},{new}'
    assert priority(c) is None and priority(c, 1)['open_reports'] == 1
    call('PATCH', f'/api/admin/reports/{old}', token=tm, data={'status': 'RESOLVED'})
    assert priority(b) is None and priority(b, 1)['resolved_before'] == 1
    call('GET', '/api/admin/reports/priority?min_open=0', 400, tm)

    # Reading a reported chat happens only on request, and is escaped.
    assert 'Second line' not in web('GET', f'/admin/reports/{new}', tm)
    assert not access_log.lines
    html = web('GET', f'/admin/reports/{new}?messages=1', tm)
    assert 'First &lt;b&gt;line' in html and html.index('First') < html.index('Second line')
    assert len(call('GET', f'/api/admin/reports/{new}/messages', token=tm)) == 2
    call('GET', f'/api/admin/reports/{old}/messages', 404, tm)
    # Each successful read, and only those, leaves one access-log line.
    assert len(access_log.lines) == 2 and all(f'inspected report {new} ' in line for line in access_log.lines)

    # FR-18: a ban cancels only this member's PENDING requests, in both directions.
    incoming, outgoing = propose('ab', a, b), propose('bc', b, c)
    accepted, completed = propose('ab', b, a, 'ACCEPTED'), propose('bc', c, b, 'COMPLETED')
    unrelated = propose('ac', a, c)
    def states():
        rows = sql('SELECT request_id,status FROM ExchangeRequest WHERE request_id IN (%s,%s,%s,%s,%s)',
                   (incoming, outgoing, accepted, completed, unrelated))
        return {r['request_id']: r['status'] for r in rows}
    before = {incoming: 'PENDING', outgoing: 'PENDING', accepted: 'ACCEPTED', completed: 'COMPLETED', unrelated: 'PENDING'}
    after = {**before, incoming: 'CANCELED', outgoing: 'CANCELED'}
    for bad in ({'status': 'UNDER_REVIEW', 'ban': True}, {'status': 'RESOLVED', 'ban': None}, {'status': 'RESOLVED', 'ban': 1}, {'status': 'OPEN'}):
        call('PATCH', f'/api/admin/reports/{new}', 400, tm, bad)
    call('PATCH', '/api/admin/reports/999999999', 404, tm, {'status': 'RESOLVED'})
    assert 'Report updated' in web('POST', f'/admin/reports/{new}', tm, form={'action': 'review'})
    assert 'Choose an action' in web('POST', f'/admin/reports/{new}', tm, form={'action': 'erase'})
    assert states() == before
    assert '2 pending exchange request(s) canceled' in web('POST', f'/admin/reports/{new}', tm, form={'action': 'ban'})
    assert states() == after
    saved = sql('SELECT r.status,r.handled_by_id,u.status AS account FROM Report r JOIN `User` u ON u.user_id=r.reported_user_id WHERE r.report_id=%s', (new,))[0]
    assert saved == {'status': 'RESOLVED', 'handled_by_id': admin_id, 'account': 'BANNED'}
    call('GET', '/api/me/ranking', 401, tb)
    call('POST', '/api/login', 401, data={'identifier': prefix + '_2', 'password': PASSWORD})
    # The default search also returns similar names, so check only that the banned member is missing.
    assert b not in [row['user_id'] for row in call('GET', f'/api/search?q={prefix}_2')]
    assert call('PATCH', f'/api/admin/reports/{new}', token=tm, data={'status': 'RESOLVED', 'ban': False})['canceled_requests'] == 0
    assert states() == after and sql('SELECT status FROM `User` WHERE user_id=%s', (b,))[0]['status'] == 'ACTIVE'
    on_admin = call('POST', '/api/reports', 201, ta, {'reported_user_id': admin_id, 'reason': tag})['report_id']
    call('PATCH', f'/api/admin/reports/{on_admin}', 409, tm, {'status': 'RESOLVED', 'ban': True})
    assert sql('SELECT status FROM Report WHERE report_id=%s', (on_admin,))[0]['status'] == 'OPEN'

    # FR-19 and Q-08: compare with the numbers taken before the test data.
    stats = call('GET', '/api/admin/stats', token=tm)
    def week(source, day):
        return next(w for w in source['weekly'] if w['week_start'] == str(day))
    def grown(day):
        return {k: v - week(stats_before, day)[k] for k, v in week(stats, day).items() if k != 'week_start'}
    assert len(stats['weekly']) == 8 and stats['weekly'][0]['week_start'] == str(this_week)
    # Admin was counted in the first reading; a registered this week, b and c last week.
    assert grown(last_week)['registrations'] == 2
    assert grown(this_week) == dict(registrations=1, active_users=3, messages=2, requests_pending=1, requests_accepted=1,
                                    requests_rejected=0, requests_completed=1, requests_canceled=2, reports=3)
    assert len(call('GET', '/api/admin/activity?weeks=1', token=tm)) == 1
    weeks = [w['week_start'] for w in call('GET', '/api/admin/activity?weeks=52', token=tm)]
    assert weeks == [str(this_week - timedelta(days=7 * n)) for n in range(52)], 'no missing or repeated week'
    for bad in ('0', '53', 'x'):
        call('GET', '/api/admin/activity?weeks=' + bad, 400, tm)
    html = web('GET', '/admin', tm)
    assert str(this_week) in html and 'Weekly activity' in html

    # FR-17 Create: an admin reports the member who sent a chat report.
    def rows_for(chat_id):
        return sql('SELECT report_id,reporter_id,reported_user_id,status,handled_by_id,details FROM Report WHERE conversation_id=%s ORDER BY report_id', (chat_id,))
    first = call('POST', '/api/reports', 201, tb, {'reported_user_id': c, 'conversation_id': chats['bc'], 'reason': tag})['report_id']
    url, page = f'/api/admin/reports/{first}/report-reporter', f'/admin/reports/{first}'
    good = {'reason': 'Harassment', 'details': 'Insults from <b>both</b> sides'}
    call('POST', url, 401, data=good)
    call('POST', url, 403, ta, good)
    call('POST', url, 400, tm, {'reason': 'Not in the list'})
    call('POST', '/api/admin/reports/999999999/report-reporter', 404, tm, good)
    call('POST', f'/api/admin/reports/{other}/report-reporter', 409, tm, good)  # a profile report has no chat
    assert 'Choose a reason' in web('POST', page, tm, form={'action': 'report_reporter', 'reason': ''})
    web('POST', page, ta, 403, {'action': 'report_reporter', **good})
    assert len(rows_for(chats['bc'])) == 1
    assert 'Report the other person' in web('GET', page, tm)
    html = web('POST', page, tm, form={'action': 'report_reporter', **good})
    created = rows_for(chats['bc'])[-1]
    assert created == {'report_id': created['report_id'], 'reporter_id': admin_id, 'reported_user_id': b, 'status': 'OPEN',
                       'handled_by_id': None, 'details': good['details']}
    second = created['report_id']
    assert f'Report #{second} opened' in html and 'Insults from &lt;b&gt;both' in html and 'Report the other person' not in html
    assert f'Report #{second} is already about' in web('POST', page, tm, form={'action': 'report_reporter', **good})
    call('POST', f'/api/admin/reports/{second}/report-reporter', 409, tm, good)  # opened by an admin: nobody left to report
    call('GET', f'/api/admin/reports/{second}/messages', token=tm)

    # Two requests at the same moment still create one report.
    again = call('POST', '/api/reports', 201, ta, {'reported_user_id': c, 'conversation_id': chats['ac'], 'reason': tag})['report_id']
    def race(_):
        return app.test_client().post(f'/api/admin/reports/{again}/report-reporter', json=good,
                                      headers={'Authorization': 'Bearer ' + tm}).status_code
    with ThreadPoolExecutor(6) as pool:
        codes = sorted(pool.map(race, range(6)))
    checks += 6
    assert codes == [201] + [409] * 5 and len(rows_for(chats['ac'])) == 2, codes

    # A closed report cannot be used to open its chat again.
    call('PATCH', f'/api/admin/reports/{first}', token=tm, data={'status': 'RESOLVED'})
    call('POST', url, 409, tm, good)
    assert 'Report the other person' not in web('GET', page, tm)

    # FR-17 Delete: only DISMISSED reports, and a ban keeps its RESOLVED report.
    def exists(report_id):
        return bool(sql('SELECT 1 AS found FROM Report WHERE report_id=%s', (report_id,)))
    target = f'/api/admin/reports/{second}'
    call('DELETE', target, 401)
    call('DELETE', target, 403, tb)
    call('DELETE', '/api/admin/reports/999999999', 404, tm)
    for status in ('OPEN', 'UNDER_REVIEW', 'RESOLVED'):
        if status != 'OPEN':
            call('PATCH', target, token=tm, data={'status': status})
        call('DELETE', target, 409, tm)
    assert 'Only a dismissed report' in web('POST', f'/admin/reports/{second}', tm, form={'action': 'delete'}) and exists(second)
    assert 'value="delete"' not in web('GET', f'/admin/reports/{second}', tm)
    sql("UPDATE Report SET status='DISMISSED',handled_by_id=%s WHERE reported_user_id=%s AND report_id<>%s", (admin_id, b, second))
    call('PATCH', target, token=tm, data={'status': 'RESOLVED', 'ban': True})
    for status in ('DISMISSED', 'UNDER_REVIEW'):
        call('PATCH', target, 409, tm, {'status': status})
    assert 'reason for a ban' in web('POST', f'/admin/reports/{second}', tm, form={'action': 'dismiss'})
    assert sql('SELECT status FROM Report WHERE report_id=%s', (second,))[0]['status'] == 'RESOLVED'
    call('PATCH', target, token=tm, data={'status': 'RESOLVED', 'ban': False})
    call('PATCH', target, token=tm, data={'status': 'DISMISSED'})
    assert 'value="delete"' in web('GET', f'/admin/reports/{second}', tm)
    assert f'Report #{second} deleted' in web('POST', f'/admin/reports/{second}', tm, form={'action': 'delete'})
    assert not exists(second) and exists(first) and access_log.lines[-1] == f'Admin {admin_id} deleted dismissed report {second}'
    call('DELETE', target, 404, tm)
    call('PATCH', f'/api/admin/reports/{again}', token=tm, data={'status': 'DISMISSED'})
    call('DELETE', f'/api/admin/reports/{again}', token=tm)
    assert not exists(again)

    # FR-16: values are checked, saved together, and record the editor and time.
    sql("UPDATE SystemSetting SET updated_at='2001-01-01',updated_by_id=NULL")
    def stored():
        return {r['setting_key']: r for r in sql('SELECT * FROM SystemSetting')}
    start = stored()
    for key, value in (('rating_weight', 1.1), ('rating_weight', -0.1), ('rating_weight', 'nan'), ('rating_weight', True),
                       ('rating_weight', None), ('search_limit', 0), ('search_limit', 2.5), ('search_limit', 'inf'), ('unknown', 1)):
        call('PATCH', '/api/admin/settings', 400, tm, {'setting_key': key, 'setting_value': value})
    assert 'outside its allowed range' in web('POST', '/admin/settings', tm, form={'activity_weight': '0.5', 'search_limit': '500'})
    assert stored() == start, 'one bad value saves nothing'
    form = {k: str(v['setting_value']) for k, v in start.items()}
    form['activity_weight'] = '0.5' if form['activity_weight'] != '0.5000' else '0.4'
    assert '1 setting(s) changed' in web('POST', '/admin/settings', tm, form=form)
    now = stored()
    assert now['activity_weight']['updated_by_id'] == admin_id and now['activity_weight']['updated_at'].year > 2001
    assert {k: v for k, v in now.items() if k != 'activity_weight'} == {k: v for k, v in start.items() if k != 'activity_weight'}

    # FR-15: components add up to the score, ties share a rank, ranks have no gaps.
    mine, theirs = call('GET', '/api/me/ranking', token=ta), call('GET', '/api/me/ranking', token=tm)
    assert mine['score'] == theirs['score'] and mine['rank'] == theirs['rank'], 'both are only recently active'
    for row in (mine, call('GET', '/api/me/ranking', token=tc)):
        parts = sum(float(row[k]) for k in ('rating_component', 'exchange_component', 'activity_component'))
        assert abs(parts - float(row['score'])) < 1e-6
    better = call('GET', '/api/me/ranking', token=tc)
    assert better['completed_count'] == 1 and better['rank'] < mine['rank']
    active = sql("SELECT COUNT(*) AS n FROM `User` WHERE status='ACTIVE'")[0]['n']
    assert mine['total_active_users'] == active
    html = web('GET', '/ranking', ta)
    assert f"#{mine['rank']}<" in html and 'Dashboard' not in html
    print('PASS:', checks, 'HTTP checks for ranking, settings, reports, bans and statistics.')
finally:
    for row in settings_before:
        sql('UPDATE SystemSetting SET setting_value=%s,updated_by_id=%s,updated_at=%s WHERE setting_key=%s',
            (row['setting_value'], row['updated_by_id'], row['updated_at'], row['setting_key']))
    if uids:
        marks = ','.join(['%s'] * len(uids))
        for statement in ('DELETE FROM Report WHERE reporter_id IN ({0})', 'DELETE FROM ExchangeRequest WHERE requester_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id IN ({0}))',
                          'DELETE FROM Message WHERE sender_id IN ({0})', 'DELETE FROM Conversation WHERE user_low_id IN ({0})',
                          'DELETE FROM UserSkill WHERE user_id IN ({0})', 'DELETE FROM UserProfile WHERE user_id IN ({0})',
                          'DELETE FROM `User` WHERE user_id IN ({0})'):
            sql(statement.format(marks), tuple(uids))
    assert sql('SELECT * FROM SystemSetting') == settings_before
    cursor.close()
    connection.close()
    print('Temporary records removed and settings restored.')
