"""Participant-only direct messaging routes (FR-21 through FR-24)."""
from flask import Blueprint, g, jsonify, request
from db import execute, get_db, query
from auth import login_required

messaging = Blueprint('messaging', __name__)


def error(message, status):
    return jsonify(error=message), status


def positive_id(value):
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def conversation_for_member(conversation_id):
    row = query(
        'SELECT conversation_id,user_low_id,user_high_id FROM Conversation '
        'WHERE conversation_id=%s', (conversation_id,), one=True)
    if row is None:
        return None, error('Conversation not found.', 404)
    if g.user['user_id'] not in (row['user_low_id'], row['user_high_id']):
        return None, error('Not a conversation participant.', 403)
    return row, None


@messaging.route('/api/conversations', methods=['GET', 'POST'])
@login_required
def conversations():
    uid = g.user['user_id']
    if request.method == 'GET':
        rows = query(
            'SELECT c.conversation_id,c.user_low_id,c.user_high_id,c.created_at,'
            'CASE WHEN c.user_low_id=%s THEN c.user_high_id ELSE c.user_low_id END AS other_user_id,'
            '(SELECT username FROM `User` u WHERE u.user_id=IF(c.user_low_id=%s,c.user_high_id,c.user_low_id)) AS other_username,'
            '(SELECT m.message_text FROM Message m WHERE m.conversation_id=c.conversation_id ORDER BY m.sent_at DESC,m.message_id DESC LIMIT 1) AS last_message,'
            '(SELECT MAX(m.sent_at) FROM Message m WHERE m.conversation_id=c.conversation_id) AS last_message_at,'
            '(SELECT COUNT(*) FROM Message m WHERE m.conversation_id=c.conversation_id '
            'AND m.sender_id<>%s AND m.read_at IS NULL) AS unread_count '
            'FROM Conversation c WHERE c.user_low_id=%s OR c.user_high_id=%s '
            'ORDER BY COALESCE(last_message_at,c.created_at) DESC,c.conversation_id DESC '
            'LIMIT 100', (uid, uid, uid, uid, uid))
        return jsonify(rows)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error('JSON object required.', 400)
    other = positive_id(data.get('other_user_id'))
    if other is None or other == uid:
        return error('A different valid user is required.', 400)
    low, high = sorted((uid, other))
    # Lock both accounts in the same order so concurrent chat creation serializes.
    users = query('SELECT user_id,status FROM `User` WHERE user_id IN (%s,%s) '
                  'ORDER BY user_id FOR UPDATE', (low, high))
    if len(users) != 2 or any(u['status'] != 'ACTIVE' for u in users):
        return error('Both users must be active.', 400)
    listing = data.get('initiated_from_user_skill_id')
    if listing is not None:
        listing = positive_id(listing)
        if listing is None or query(
            'SELECT user_skill_id FROM UserSkill WHERE user_skill_id=%s '
            "AND user_id=%s AND skill_type='OFFER' AND is_active=TRUE",
            (listing, other), one=True) is None:
            return error('An active offer owned by the other user is required.', 400)
    existing = query('SELECT conversation_id FROM Conversation '
                     'WHERE user_low_id=%s AND user_high_id=%s',
                     (low, high), one=True)
    if existing:
        return jsonify(conversation_id=existing['conversation_id']), 200
    cid, _ = execute(
        'INSERT INTO Conversation(user_low_id,user_high_id,initiated_from_user_skill_id) '
        'VALUES(%s,%s,%s)', (low, high, listing))
    get_db().commit()
    return jsonify(conversation_id=cid), 201


@messaging.route('/api/conversations/<int:cid>/messages', methods=['GET', 'POST'])
@login_required
def messages(cid):
    chat, denied = conversation_for_member(cid)
    if denied:
        return denied
    uid = g.user['user_id']
    if request.method == 'GET':
        before = request.args.get('before_id')
        before_id = positive_id(before) if before is not None else None
        if before is not None and before_id is None:
            return error('before_id must be a positive integer.', 400)
        term = request.args.get('q', '').strip()
        if len(term) > 100:
            return error('q must be at most 100 characters.', 400)
        rows = query(
            'SELECT message_id,conversation_id,sender_id,message_text,sent_at,read_at '
            'FROM Message WHERE conversation_id=%s AND message_id<%s AND message_text LIKE %s '
            'ORDER BY message_id DESC LIMIT 50',
            (cid, before_id or 2147483647, '%' + term + '%'))
        ids = [row['message_id'] for row in rows
               if row['sender_id'] != uid and row['read_at'] is None]
        if ids:
            placeholders = ','.join(['%s'] * len(ids))
            execute('UPDATE Message SET read_at=NOW() WHERE message_id IN (' +
                    placeholders + ') AND read_at IS NULL', tuple(ids))
            get_db().commit()
            read_times = query('SELECT message_id,read_at FROM Message WHERE message_id IN (' +
                               placeholders + ')', tuple(ids))
            changed = {row['message_id']: row['read_at'] for row in read_times}
            for row in rows:
                if row['message_id'] in changed:
                    row['read_at'] = changed[row['message_id']]
        return jsonify(list(reversed(rows)))
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('message_text'), str):
        return error('message_text must be a string.', 400)
    message = data['message_text'].strip()
    if not message or len(message) > 2000:
        return error('Message must contain 1 to 2000 characters.', 400)
    other = chat['user_high_id'] if uid == chat['user_low_id'] else chat['user_low_id']
    recipient = query('SELECT status FROM `User` WHERE user_id=%s FOR UPDATE',
                      (other,), one=True)
    if recipient is None or recipient['status'] != 'ACTIVE':
        return error('Recipient must be active.', 409)
    mid, _ = execute(
        'INSERT INTO Message(conversation_id,sender_id,message_text) VALUES(%s,%s,%s)',
        (cid, uid, message))
    execute('UPDATE `User` SET last_active_at=NOW() WHERE user_id=%s', (uid,))
    get_db().commit()
    return jsonify(message_id=mid), 201


@messaging.get('/api/messages')
@login_required
def search_messages():
    term = request.args.get('q', '').strip()
    if not term or len(term) > 100:
        return error('q must contain 1 to 100 characters.', 400)
    conversation = request.args.get('conversation_id')
    cid = positive_id(conversation) if conversation is not None else 0
    if cid is None:
        return error('conversation_id must be a positive integer.', 400)
    uid = g.user['user_id']
    rows = query(
        'SELECT m.message_id,m.conversation_id,m.sender_id,m.message_text,m.sent_at,'
        '(SELECT u.username FROM `User` u WHERE u.user_id=IF(c.user_low_id=%s,c.user_high_id,c.user_low_id)) AS other_username '
        'FROM Message m JOIN Conversation c ON c.conversation_id=m.conversation_id '
        'WHERE (c.user_low_id=%s OR c.user_high_id=%s) AND m.message_text LIKE %s '
        'AND (%s=0 OR c.conversation_id=%s) '
        'ORDER BY m.sent_at DESC,m.message_id DESC LIMIT 50',
        (uid, uid, uid, '%' + term + '%', cid, cid))
    return jsonify(rows)


@messaging.patch('/api/messages/<int:mid>/read')
@login_required
def read_message(mid):
    row = query(
        'SELECT m.message_id,m.sender_id,m.read_at,c.user_low_id,c.user_high_id '
        'FROM Message m JOIN Conversation c ON c.conversation_id=m.conversation_id '
        'WHERE m.message_id=%s FOR UPDATE', (mid,), one=True)
    if row is None:
        return error('Message not found.', 404)
    uid = g.user['user_id']
    if uid not in (row['user_low_id'], row['user_high_id']) or uid == row['sender_id']:
        return error('Only the recipient can mark this message read.', 403)
    if row['read_at'] is None:
        execute('UPDATE Message SET read_at=NOW() WHERE message_id=%s AND read_at IS NULL',
                (mid,))
        get_db().commit()
    return jsonify(message_id=mid, read=True)


def exchange_for_member(request_id, locked=False):
    suffix = ' FOR UPDATE' if locked else ''
    row = query(
        'SELECT request_id,conversation_id,requester_id,recipient_id,'
        'requester_skill_id,recipient_skill_id,status '
        'FROM ExchangeRequest WHERE request_id=%s' + suffix,
        (request_id,), one=True)
    if row is None:
        return None, error('Exchange request not found.', 404)
    if g.user['user_id'] not in (row['requester_id'], row['recipient_id']):
        return None, error('Not an exchange participant.', 403)
    return row, None


@messaging.route('/api/exchanges', methods=['GET', 'POST'])
@login_required
def exchanges():
    uid = g.user['user_id']
    if request.method == 'GET':
        direction = request.args.get('direction', 'all')
        status = request.args.get('status')
        if direction not in ('all', 'incoming', 'outgoing'):
            return error('direction must be all, incoming or outgoing.', 400)
        allowed = ('PENDING', 'ACCEPTED', 'REJECTED', 'COMPLETED', 'CANCELED')
        if status is not None and status not in allowed:
            return error('Invalid exchange status.', 400)
        where = ('recipient_id=%s' if direction == 'incoming' else
                 'requester_id=%s' if direction == 'outgoing' else
                 '(requester_id=%s OR recipient_id=%s)')
        parameters = (uid, uid) if direction == 'all' else (uid,)
        if status is not None:
            where += ' AND status=%s'
            parameters += (status,)
        rows = query(
            'SELECT request_id,conversation_id,requester_id,recipient_id,'
            'requester_skill_id,recipient_skill_id,status,note,created_at,'
            'responded_at,completed_at FROM ExchangeRequest WHERE ' + where +
            ' ORDER BY created_at DESC,request_id DESC LIMIT 100', parameters)
        return jsonify(rows)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error('JSON object required.', 400)
    cid = positive_id(data.get('conversation_id'))
    requester_listing = positive_id(data.get('requester_skill_id'))
    recipient_listing = positive_id(data.get('recipient_skill_id'))
    if None in (cid, requester_listing, recipient_listing):
        return error('Valid conversation and listing IDs are required.', 400)
    note = data.get('note')
    if note is not None and (not isinstance(note, str) or len(note) > 2000):
        return error('note must be text up to 2000 characters.', 400)
    chat, denied = conversation_for_member(cid)
    if denied:
        return denied
    recipient = chat['user_high_id'] if uid == chat['user_low_id'] else chat['user_low_id']
    low, high = sorted((uid, recipient))
    users = query('SELECT user_id,status FROM `User` WHERE user_id IN (%s,%s) '
                  'ORDER BY user_id FOR UPDATE', (low, high))
    if len(users) != 2 or any(user['status'] != 'ACTIVE' for user in users):
        return error('Both users must be active.', 409)
    # Lock the chat so two simultaneous proposals in it cannot pass the duplicate check.
    query('SELECT conversation_id FROM Conversation WHERE conversation_id=%s FOR UPDATE',
          (cid,), one=True)
    for listing, owner in ((requester_listing, uid), (recipient_listing, recipient)):
        if query('SELECT user_skill_id FROM UserSkill WHERE user_skill_id=%s '
                 "AND user_id=%s AND skill_type='OFFER' AND is_active=TRUE FOR UPDATE",
                 (listing, owner), one=True) is None:
            return error('Each user must select their own active OFFER listing.', 400)
    duplicate = query(
        'SELECT request_id FROM ExchangeRequest WHERE conversation_id=%s '
        'AND requester_skill_id=%s AND recipient_skill_id=%s '
        "AND status IN ('PENDING','ACCEPTED') LIMIT 1",
        (cid, requester_listing, recipient_listing), one=True)
    if duplicate:
        return error('An open request for these listings already exists.', 409)
    rid, _ = execute(
        'INSERT INTO ExchangeRequest(conversation_id,requester_id,recipient_id,'
        'requester_skill_id,recipient_skill_id,status,note) '
        "VALUES(%s,%s,%s,%s,%s,'PENDING',%s)",
        (cid, uid, recipient, requester_listing, recipient_listing, note))
    get_db().commit()
    return jsonify(request_id=rid, status='PENDING'), 201


@messaging.patch('/api/exchanges/<int:rid>/status')
@login_required
def exchange_status(rid):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get('status') not in (
            'ACCEPTED', 'REJECTED', 'CANCELED', 'COMPLETED'):
        return error('Valid target status required.', 400)
    target = data['status']
    # Match the account-first lock order used when creating requests or banning a user.
    initial, denied = exchange_for_member(rid)
    if denied:
        return denied
    low, high = sorted((initial['requester_id'], initial['recipient_id']))
    users = query('SELECT user_id,status FROM `User` WHERE user_id IN (%s,%s) '
                  'ORDER BY user_id FOR UPDATE', (low, high))
    if len(users) != 2 or any(user['status'] != 'ACTIVE' for user in users):
        return error('Both users must be active.', 409)
    row, denied = exchange_for_member(rid, locked=True)
    if denied:
        return denied
    uid = g.user['user_id']
    if row['status'] == 'PENDING' and target in ('ACCEPTED', 'REJECTED'):
        if uid != row['recipient_id']:
            return error('Only the recipient may respond.', 403)
        statement = 'UPDATE ExchangeRequest SET status=%s,responded_at=NOW() '
        expected = 'PENDING'
    elif row['status'] == 'PENDING' and target == 'CANCELED':
        if uid != row['requester_id']:
            return error('Only the requester may cancel.', 403)
        statement = 'UPDATE ExchangeRequest SET status=%s '
        expected = 'PENDING'
    elif row['status'] == 'ACCEPTED' and target == 'COMPLETED':
        statement = 'UPDATE ExchangeRequest SET status=%s,completed_at=NOW() '
        expected = 'ACCEPTED'
    else:
        return error('Invalid status transition.', 409)
    _, affected = execute(statement + 'WHERE request_id=%s AND status=%s',
                          (target, rid, expected))
    if affected != 1:
        return error('Request state changed; retry.', 409)
    get_db().commit()
    return jsonify(request_id=rid, status=target)
