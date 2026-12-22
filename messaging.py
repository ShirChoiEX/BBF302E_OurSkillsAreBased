"""Participant-only direct messaging and exchange requests (FR-21 to FR-25).

One set of raw-SQL operations serves both the JSON API (/api/...) and the web
pages (/messages, /exchanges). Each operation runs in the request's single
transaction, commits explicitly on success, and raises Refused when a rule is
broken; the teardown in db.close_db rolls back anything left uncommitted.
"""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from db import execute, get_db, query
from auth import login_required, page_login_required

messaging = Blueprint('messaging', __name__)

API_LIST_LIMIT = 100    # inbox and exchange lists per API page
PAGE_SIZE = 20          # inbox and exchange lists per web page
HISTORY_SIZE = 50       # messages per history page
SEARCH_LIMIT = 50
MAX_MESSAGE = 2000
STATUSES = ('PENDING', 'ACCEPTED', 'REJECTED', 'COMPLETED', 'CANCELED')
TARGETS = ('ACCEPTED', 'REJECTED', 'CANCELED', 'COMPLETED')
ACTIVE_OFFER = ("SELECT user_skill_id FROM UserSkill WHERE user_skill_id=%s "
                "AND user_id=%s AND skill_type='OFFER' AND is_active=TRUE")


class Refused(Exception):
    """A request the messaging rules do not allow, with its reply and HTTP status."""

    def __init__(self, message, status):
        super().__init__(message)
        self.message = message
        self.status = status


@messaging.errorhandler(Refused)
def refused(err):
    # Only API views let Refused escape; page views catch it and flash instead.
    return jsonify(error=err.message), err.status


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


def page_number():
    value = request.args.get('page', '1')
    return int(value) if value.isdigit() and 0 < int(value) < 10000 else 1


def page_count(total, size):
    return max(1, -(-total // size))


def like_pattern(term):
    """Match term literally: % and _ typed by a user are not wildcards."""
    escaped = term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return '%' + escaped + '%'


# ---------------------------------------------------------------- shared rules

def member_chat(cid, uid):
    row = query('SELECT conversation_id,user_low_id,user_high_id,initiated_from_user_skill_id,created_at '
                'FROM Conversation WHERE conversation_id=%s', (cid,), one=True)
    if row is None:
        raise Refused('Conversation not found.', 404)
    if uid not in (row['user_low_id'], row['user_high_id']):
        raise Refused('Not a conversation participant.', 403)
    row['other_user_id'] = row['user_high_id'] if uid == row['user_low_id'] else row['user_low_id']
    return row


def lock_active_pair(first, second, status):
    """Lock both accounts in user_id order so concurrent requests serialize without deadlock."""
    low, high = sorted((first, second))
    users = query('SELECT user_id,status FROM `User` WHERE user_id IN (%s,%s) '
                  'ORDER BY user_id FOR UPDATE', (low, high))
    if len(users) != 2 or any(user['status'] != 'ACTIVE' for user in users):
        raise Refused('Both users must be active.', status)


def exchange_for_member(rid, uid, locked=False):
    # Requester, recipient and conversation follow from the two listings (BCNF: not stored on the request).
    # When locking, only the request row is locked, not the listings or the conversation.
    row = query('SELECT e.request_id,c.conversation_id,rs.user_id AS requester_id,ts.user_id AS recipient_id,'
                'e.requester_skill_id,e.recipient_skill_id,e.status '
                'FROM ExchangeRequest e '
                'JOIN UserSkill rs ON rs.user_skill_id=e.requester_skill_id '
                'JOIN UserSkill ts ON ts.user_skill_id=e.recipient_skill_id '
                'JOIN Conversation c ON c.user_low_id=LEAST(rs.user_id,ts.user_id) '
                'AND c.user_high_id=GREATEST(rs.user_id,ts.user_id) '
                'WHERE e.request_id=%s' + (' FOR UPDATE OF e' if locked else ''),
                (rid,), one=True)
    if row is None:
        raise Refused('Exchange request not found.', 404)
    if uid not in (row['requester_id'], row['recipient_id']):
        raise Refused('Not an exchange participant.', 403)
    return row


def allowed_targets(row, uid):
    """Status changes this user may make now; mirrors change_exchange_status."""
    if row['status'] == 'PENDING':
        return ('ACCEPTED', 'REJECTED') if uid == row['recipient_id'] else ('CANCELED',)
    if row['status'] == 'ACCEPTED':
        return ('COMPLETED',)
    return ()


# ------------------------------------------------------- conversations (FR-21)

def inbox(uid, limit, offset):
    return query(
        'SELECT c.conversation_id,c.user_low_id,c.user_high_id,c.created_at,'
        'CASE WHEN c.user_low_id=%s THEN c.user_high_id ELSE c.user_low_id END AS other_user_id,'
        'o.username AS other_username,o.full_name AS other_name,o.status AS other_status,'
        '(SELECT m.message_text FROM Message m WHERE m.conversation_id=c.conversation_id '
        'ORDER BY m.sent_at DESC,m.message_id DESC LIMIT 1) AS last_message,'
        '(SELECT MAX(m.sent_at) FROM Message m WHERE m.conversation_id=c.conversation_id) AS last_message_at,'
        '(SELECT COUNT(*) FROM Message m WHERE m.conversation_id=c.conversation_id '
        'AND m.sender_id<>%s AND m.read_at IS NULL) AS unread_count '
        'FROM Conversation c JOIN `User` o ON o.user_id=IF(c.user_low_id=%s,c.user_high_id,c.user_low_id) '
        'WHERE c.user_low_id=%s OR c.user_high_id=%s '
        'ORDER BY COALESCE(last_message_at,c.created_at) DESC,c.conversation_id DESC '
        'LIMIT %s OFFSET %s', (uid, uid, uid, uid, uid, limit, offset))


def inbox_total(uid):
    return query('SELECT COUNT(*) AS n FROM Conversation WHERE user_low_id=%s OR user_high_id=%s',
                 (uid, uid), one=True)['n']


def open_conversation(uid, other, listing=None):
    """Return (conversation_id, created). Reuses the pair's existing chat."""
    if other is None or other == uid:
        raise Refused('A different valid user is required.', 400)
    lock_active_pair(uid, other, 400)
    if listing is not None and query(ACTIVE_OFFER, (listing, other), one=True) is None:
        raise Refused('An active offer owned by the other user is required.', 400)
    low, high = sorted((uid, other))
    existing = query('SELECT conversation_id FROM Conversation WHERE user_low_id=%s AND user_high_id=%s',
                     (low, high), one=True)
    if existing:
        return existing['conversation_id'], False
    cid, _ = execute('INSERT INTO Conversation(user_low_id,user_high_id,initiated_from_user_skill_id) '
                     'VALUES(%s,%s,%s)', (low, high, listing))
    get_db().commit()
    return cid, True


# ------------------------------------------- messages, read status (FR-22/23)

def history(chat, uid, before_id=None, term='', after_id=0):
    """One page of messages, oldest first; received unread ones on it become read."""
    rows = query('SELECT message_id,conversation_id,sender_id,message_text,sent_at,read_at '
                 'FROM Message WHERE conversation_id=%s AND message_id<%s AND message_id>%s AND message_text LIKE %s '
                 'ORDER BY message_id DESC LIMIT %s',
                 (chat['conversation_id'], before_id or 2147483647, after_id, like_pattern(term), HISTORY_SIZE))
    ids = [row['message_id'] for row in rows if row['sender_id'] != uid and row['read_at'] is None]
    if ids:
        placeholders = ','.join(['%s'] * len(ids))
        execute('UPDATE Message SET read_at=NOW() WHERE message_id IN (' + placeholders +
                ') AND read_at IS NULL', tuple(ids))
        get_db().commit()
        changed = {row['message_id']: row['read_at'] for row in query(
            'SELECT message_id,read_at FROM Message WHERE message_id IN (' + placeholders + ')', tuple(ids))}
        for row in rows:
            if row['message_id'] in changed:
                row['read_at'] = changed[row['message_id']]
    return list(reversed(rows))


def send_message(chat, uid, text):
    if not isinstance(text, str):
        raise Refused('message_text must be a string.', 400)
    message = text.strip()
    if not message or len(message) > MAX_MESSAGE:
        raise Refused('Message must contain 1 to 2000 characters.', 400)
    recipient = query('SELECT status FROM `User` WHERE user_id=%s FOR UPDATE',
                      (chat['other_user_id'],), one=True)
    if recipient is None or recipient['status'] != 'ACTIVE':
        raise Refused('Recipient must be active.', 409)
    mid, _ = execute('INSERT INTO Message(conversation_id,sender_id,message_text) VALUES(%s,%s,%s)',
                     (chat['conversation_id'], uid, message))
    execute('UPDATE `User` SET last_active_at=NOW() WHERE user_id=%s', (uid,))
    get_db().commit()
    return mid


def mark_read(mid, uid):
    row = query('SELECT m.message_id,m.sender_id,m.read_at,c.user_low_id,c.user_high_id '
                'FROM Message m JOIN Conversation c ON c.conversation_id=m.conversation_id '
                'WHERE m.message_id=%s FOR UPDATE', (mid,), one=True)
    if row is None:
        raise Refused('Message not found.', 404)
    if uid not in (row['user_low_id'], row['user_high_id']) or uid == row['sender_id']:
        raise Refused('Only the recipient can mark this message read.', 403)
    if row['read_at'] is None:
        execute('UPDATE Message SET read_at=NOW() WHERE message_id=%s AND read_at IS NULL', (mid,))
        get_db().commit()


# ------------------------------------------------------------ search (FR-24)

def search_messages_for(uid, term, cid=0):
    return query(
        'SELECT m.message_id,m.conversation_id,m.sender_id,m.message_text,m.sent_at,'
        'o.username AS other_username '
        'FROM Message m JOIN Conversation c ON c.conversation_id=m.conversation_id '
        'JOIN `User` o ON o.user_id=IF(c.user_low_id=%s,c.user_high_id,c.user_low_id) '
        'WHERE (c.user_low_id=%s OR c.user_high_id=%s) AND m.message_text LIKE %s '
        'AND (%s=0 OR c.conversation_id=%s) '
        'ORDER BY m.sent_at DESC,m.message_id DESC LIMIT %s',
        (uid, uid, uid, like_pattern(term), cid, cid, SEARCH_LIMIT))


# ------------------------------------------------------- exchanges (FR-25)

def exchange_filter(uid, direction, status, conversation_id=None):
    if direction not in ('all', 'incoming', 'outgoing'):
        raise Refused('direction must be all, incoming or outgoing.', 400)
    if status is not None and status not in STATUSES:
        raise Refused('Invalid exchange status.', 400)
    where = ('e.recipient_id=%s' if direction == 'incoming' else
             'e.requester_id=%s' if direction == 'outgoing' else
             '(e.requester_id=%s OR e.recipient_id=%s)')
    parameters = (uid, uid) if direction == 'all' else (uid,)
    if status is not None:
        where += ' AND e.status=%s'
        parameters += (status,)
    if conversation_id is not None:
        where += ' AND e.conversation_id=%s'
        parameters += (conversation_id,)
    return where, parameters


def exchange_list(uid, direction='all', status=None, limit=API_LIST_LIMIT, offset=0, conversation_id=None):
    where, parameters = exchange_filter(uid, direction, status, conversation_id)
    rows = query(
        'SELECT e.request_id,e.conversation_id,e.requester_id,e.recipient_id,'
        'e.requester_skill_id,e.recipient_skill_id,e.status,e.note,e.created_at,'
        'e.responded_at,e.completed_at,'
        'ru.username AS requester_username,cu.username AS recipient_username,'
        'rs.skill_name AS requester_skill,cs.skill_name AS recipient_skill '
        'FROM ExchangeRequestUsers e '
        'JOIN `User` ru ON ru.user_id=e.requester_id '
        'JOIN `User` cu ON cu.user_id=e.recipient_id '
        'JOIN UserSkill rus ON rus.user_skill_id=e.requester_skill_id '
        'JOIN Skill rs ON rs.skill_id=rus.skill_id '
        'JOIN UserSkill cus ON cus.user_skill_id=e.recipient_skill_id '
        'JOIN Skill cs ON cs.skill_id=cus.skill_id '
        'WHERE ' + where + ' ORDER BY e.created_at DESC,e.request_id DESC LIMIT %s OFFSET %s',
        parameters + (limit, offset))
    return rows


def exchange_total(uid, direction='all', status=None):
    where, parameters = exchange_filter(uid, direction, status)
    return query('SELECT COUNT(*) AS n FROM ExchangeRequestUsers e WHERE ' + where, parameters, one=True)['n']


def active_offers(user_id):
    return query("SELECT us.user_skill_id,s.skill_name,us.proficiency FROM UserSkill us "
                 "JOIN Skill s ON s.skill_id=us.skill_id "
                 "WHERE us.user_id=%s AND us.skill_type='OFFER' AND us.is_active=TRUE AND s.is_active=TRUE "
                 "ORDER BY s.skill_name", (user_id,))


def propose_exchange(uid, cid, requester_listing, recipient_listing, note):
    if None in (cid, requester_listing, recipient_listing):
        raise Refused('Valid conversation and listing IDs are required.', 400)
    if note is not None and (not isinstance(note, str) or len(note) > MAX_MESSAGE):
        raise Refused('note must be text up to 2000 characters.', 400)
    chat = member_chat(cid, uid)
    recipient = chat['other_user_id']
    lock_active_pair(uid, recipient, 409)
    # Lock the chat so two simultaneous proposals in it cannot both pass the duplicate check.
    query('SELECT conversation_id FROM Conversation WHERE conversation_id=%s FOR UPDATE', (cid,), one=True)
    for listing, owner in ((requester_listing, uid), (recipient_listing, recipient)):
        if query(ACTIVE_OFFER + ' FOR UPDATE', (listing, owner), one=True) is None:
            raise Refused('Each user must select their own active OFFER listing.', 400)
    if query("SELECT request_id FROM ExchangeRequest WHERE requester_skill_id=%s AND recipient_skill_id=%s "
             "AND status IN ('PENDING','ACCEPTED') LIMIT 1 FOR UPDATE",
             (requester_listing, recipient_listing), one=True):
        raise Refused('An open request for these listings already exists.', 409)
    # The listings checked above belong to this conversation's two members, so they identify
    # the requester (uid), the recipient and the conversation; none of these is stored.
    rid, _ = execute('INSERT INTO ExchangeRequest(requester_skill_id,recipient_skill_id,status,note) '
                     "VALUES(%s,%s,'PENDING',%s)",
                     (requester_listing, recipient_listing, note))
    get_db().commit()
    return rid


def change_exchange_status(uid, rid, target):
    if target not in TARGETS:
        raise Refused('Valid target status required.', 400)
    # Account-first lock order, matching request creation and banning.
    initial = exchange_for_member(rid, uid)
    lock_active_pair(initial['requester_id'], initial['recipient_id'], 409)
    row = exchange_for_member(rid, uid, locked=True)
    if row['status'] == 'PENDING' and target in ('ACCEPTED', 'REJECTED'):
        if uid != row['recipient_id']:
            raise Refused('Only the recipient may respond.', 403)
        statement = 'UPDATE ExchangeRequest SET status=%s,responded_at=NOW() '
    elif row['status'] == 'PENDING' and target == 'CANCELED':
        if uid != row['requester_id']:
            raise Refused('Only the requester may cancel.', 403)
        statement = 'UPDATE ExchangeRequest SET status=%s '
    elif row['status'] == 'ACCEPTED' and target == 'COMPLETED':
        statement = 'UPDATE ExchangeRequest SET status=%s,completed_at=NOW() '
    else:
        raise Refused('Invalid status transition.', 409)
    _, affected = execute(statement + 'WHERE request_id=%s AND status=%s', (target, rid, row['status']))
    if affected != 1:
        raise Refused('Request state changed; retry.', 409)
    get_db().commit()
    return target


def delete_exchange(uid, rid):
    """The requester removes their own request while it is still PENDING.

    Nothing can reference a pending request yet: consent needs ACCEPTED or COMPLETED,
    and reviews need COMPLETED. The ON DELETE RESTRICT keys on ExchangeConsent and
    Review still refuse the delete (409) if that ever stops being true.
    """
    # Account-first lock order, matching request creation, status changes and banning.
    initial = exchange_for_member(rid, uid)
    low, high = sorted((initial['requester_id'], initial['recipient_id']))
    query('SELECT user_id FROM `User` WHERE user_id IN (%s,%s) ORDER BY user_id FOR UPDATE', (low, high))
    row = exchange_for_member(rid, uid, locked=True)
    if uid != row['requester_id']:
        raise Refused('Only the requester may delete this request.', 403)
    if row['status'] != 'PENDING':
        raise Refused('Only a pending request can be deleted.', 409)
    _, affected = execute("DELETE FROM ExchangeRequest WHERE request_id=%s AND status='PENDING'", (rid,))
    if affected != 1:
        raise Refused('Request state changed; retry.', 409)
    get_db().commit()


# ================================================================ JSON API

@messaging.route('/api/conversations', methods=['GET', 'POST'])
@login_required
def conversations():
    uid = g.user['user_id']
    if request.method == 'GET':
        return jsonify(inbox(uid, API_LIST_LIMIT, (page_number() - 1) * API_LIST_LIMIT))
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error('JSON object required.', 400)
    raw_listing = data.get('initiated_from_user_skill_id')
    listing = None if raw_listing is None else positive_id(raw_listing)
    if raw_listing is not None and listing is None:
        return error('An active offer owned by the other user is required.', 400)
    cid, created = open_conversation(uid, positive_id(data.get('other_user_id')), listing)
    return jsonify(conversation_id=cid), 201 if created else 200


@messaging.route('/api/conversations/<int:cid>/messages', methods=['GET', 'POST'])
@login_required
def messages(cid):
    uid = g.user['user_id']
    chat = member_chat(cid, uid)
    if request.method == 'GET':
        before = request.args.get('before_id')
        before_id = positive_id(before) if before is not None else None
        if before is not None and before_id is None:
            return error('before_id must be a positive integer.', 400)
        term = request.args.get('q', '').strip()
        if len(term) > 100:
            return error('q must be at most 100 characters.', 400)
        return jsonify(history(chat, uid, before_id, term))
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error('message_text must be a string.', 400)
    return jsonify(message_id=send_message(chat, uid, data.get('message_text'))), 201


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
    return jsonify(search_messages_for(g.user['user_id'], term, cid))


@messaging.patch('/api/messages/<int:mid>/read')
@login_required
def read_message(mid):
    mark_read(mid, g.user['user_id'])
    return jsonify(message_id=mid, read=True)


@messaging.route('/api/exchanges', methods=['GET', 'POST'])
@login_required
def exchanges():
    uid = g.user['user_id']
    if request.method == 'GET':
        return jsonify(exchange_list(uid, request.args.get('direction', 'all'), request.args.get('status'),
                                     API_LIST_LIMIT, (page_number() - 1) * API_LIST_LIMIT))
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error('JSON object required.', 400)
    rid = propose_exchange(uid, positive_id(data.get('conversation_id')),
                           positive_id(data.get('requester_skill_id')),
                           positive_id(data.get('recipient_skill_id')), data.get('note'))
    return jsonify(request_id=rid, status='PENDING'), 201


@messaging.patch('/api/exchanges/<int:rid>/status')
@login_required
def exchange_status(rid):
    data = request.get_json(silent=True)
    target = data.get('status') if isinstance(data, dict) else None
    return jsonify(request_id=rid, status=change_exchange_status(g.user['user_id'], rid, target))


@messaging.delete('/api/exchanges/<int:rid>')
@login_required
def exchange_delete(rid):
    delete_exchange(g.user['user_id'], rid)
    return jsonify(request_id=rid, deleted=True)


# ================================================================ web pages

def back_to(default):
    """Redirect target from a form's hidden 'next' field; local paths only."""
    target = request.form.get('next', '')
    if target.startswith('/') and not target.startswith('//') and '\\' not in target:
        return target
    return default


@messaging.get('/messages')
@page_login_required
def inbox_page():
    uid = g.user['user_id']
    term = request.args.get('q', '').strip()
    results = None
    if len(term) > 100:
        flash('Search for at most 100 characters.', 'error')
        term = ''
    elif term:
        results = search_messages_for(uid, term)
    pages = page_count(inbox_total(uid), PAGE_SIZE)
    page = min(page_number(), pages)
    return render_template('messaging/inbox.html', chats=inbox(uid, PAGE_SIZE, (page - 1) * PAGE_SIZE),
                           page=page, pages=pages, term=term, results=results,
                           start_with=request.args.get('with', '')[:50])


def find_member(user_id=None, username=''):
    if user_id is not None:
        return query('SELECT user_id,username,full_name,status FROM `User` WHERE user_id=%s', (user_id,), one=True)
    if username:
        return query('SELECT user_id,username,full_name,status FROM `User` WHERE username=%s', (username,), one=True)
    return None


def existing_chat(first, second):
    low, high = sorted((first, second))
    row = query('SELECT conversation_id FROM Conversation WHERE user_low_id=%s AND user_high_id=%s',
                (low, high), one=True)
    return row['conversation_id'] if row else None


@messaging.get('/messages/new')
@page_login_required
def new_chat_page():
    """Choose a member's offered skill (FR-25) and write the first message."""
    uid = g.user['user_id']
    member = find_member(positive_id(request.args.get('user_id')), request.args.get('username', '').strip()[:50])
    if member is None or member['status'] != 'ACTIVE':
        flash('No active member has that username.', 'error')
        return redirect(url_for('messaging.inbox_page'))
    if member['user_id'] == uid:
        flash('You cannot start a conversation with yourself.', 'error')
        return redirect(url_for('messaging.inbox_page'))
    offers = active_offers(member['user_id'])
    chosen = positive_id(request.args.get('listing_id'))
    if chosen not in [offer['user_skill_id'] for offer in offers]:
        chosen = None
    return render_template('messaging/new.html', member=member, offers=offers, chosen=chosen,
                           existing=existing_chat(uid, member['user_id']), max_message=MAX_MESSAGE)


@messaging.post('/messages/new')
@page_login_required
def new_chat_send():
    uid = g.user['user_id']
    other = positive_id(request.form.get('user_id'))
    raw_listing = request.form.get('listing_id') or None
    listing = positive_id(raw_listing) if raw_listing else None
    text = request.form.get('message_text', '')
    retry = url_for('messaging.new_chat_page', user_id=other, listing_id=listing)
    try:
        if raw_listing and listing is None:
            raise Refused('An active offer owned by the other user is required.', 400)
        if not text.strip() or len(text.strip()) > MAX_MESSAGE:
            raise Refused('Message must contain 1 to 2000 characters.', 400)  # checked before any chat is created
        cid, _ = open_conversation(uid, other, listing)
        send_message(member_chat(cid, uid), uid, text)
    except Refused as err:
        flash(err.message, 'error')
        return redirect(retry if other else url_for('messaging.inbox_page'))
    return redirect(url_for('messaging.chat_page', cid=cid) + '#latest')


@messaging.get('/listings/<int:lid>/message')
@page_login_required
def listing_message_page(lid):
    """Entry point for FR-25: link here from any OFFER listing."""
    listing = query("SELECT us.user_id FROM UserSkill us JOIN Skill s ON s.skill_id=us.skill_id "
                    "JOIN `User` u ON u.user_id=us.user_id "
                    "WHERE us.user_skill_id=%s AND us.skill_type='OFFER' AND us.is_active=TRUE "
                    "AND s.is_active=TRUE AND u.status='ACTIVE'", (lid,), one=True)
    if listing is None:
        abort(404)
    return redirect(url_for('messaging.new_chat_page', user_id=listing['user_id'], listing_id=lid))


@messaging.get('/messages/<int:cid>')
@page_login_required
def chat_page(cid):
    uid = g.user['user_id']
    try:
        chat = member_chat(cid, uid)
    except Refused as err:
        abort(err.status)
    before_id = positive_id(request.args.get('before_id'))
    term = request.args.get('q', '').strip()[:100]
    rows = history(chat, uid, before_id, term)
    other = query('SELECT user_id,username,full_name,status FROM `User` WHERE user_id=%s',
                  (chat['other_user_id'],), one=True)
    origin = None
    if chat['initiated_from_user_skill_id']:
        origin = query('SELECT s.skill_name,u.user_id,u.username FROM UserSkill us '
                       'JOIN Skill s ON s.skill_id=us.skill_id JOIN `User` u ON u.user_id=us.user_id '
                       'WHERE us.user_skill_id=%s', (chat['initiated_from_user_skill_id'],), one=True)
    deals = exchange_list(uid, conversation_id=cid)
    for deal in deals:
        deal['actions'] = allowed_targets(deal, uid)
    other_label = other['full_name'] if other['status'] != 'DELETED' else 'Deleted user'
    return render_template('messaging/chat.html', chat=chat, other=other, other_label=other_label, origin=origin,
                           messages=rows, term=term,
                           older=rows[0]['message_id'] if len(rows) == HISTORY_SIZE else None,
                           paged=before_id is not None, exchanges=deals,
                           my_offers=active_offers(uid), their_offers=active_offers(other['user_id']),
                           max_message=MAX_MESSAGE)


@messaging.post('/messages/<int:cid>')
@page_login_required
def send_page(cid):
    """Send from the chat page. static/chat.js asks for JSON and adds the new bubbles itself;
    without JavaScript the same form redirects back to the chat."""
    uid = g.user['user_id']
    in_place = request.accept_mimetypes.best == 'application/json'
    try:
        chat = member_chat(cid, uid)
        send_message(chat, uid, request.form.get('message_text', ''))
        if in_place:
            # Everything newer than the last bubble on the page, including replies that arrived meanwhile.
            rows = history(chat, uid, after_id=positive_id(request.form.get('after_id')) or 0)
            other = query('SELECT full_name,status FROM `User` WHERE user_id=%s', (chat['other_user_id'],), one=True)
            other_label = other['full_name'] if other['status'] != 'DELETED' else 'Deleted user'
            return jsonify(html=render_template('messaging/_bubbles.html', messages=rows, other_label=other_label)), 201
    except Refused as err:
        if in_place:
            return error(err.message, err.status)
        if err.status in (403, 404):
            abort(err.status)
        flash(err.message, 'error')
    return redirect(url_for('messaging.chat_page', cid=cid) + '#latest')


@messaging.post('/messages/<int:cid>/exchanges')
@page_login_required
def propose_page(cid):
    uid = g.user['user_id']
    note = request.form.get('note', '').strip() or None
    try:
        propose_exchange(uid, cid, positive_id(request.form.get('requester_skill_id')),
                         positive_id(request.form.get('recipient_skill_id')), note)
        flash('Exchange proposed. The other member can accept or decline it.', 'success')
    except Refused as err:
        if err.status in (403, 404):
            abort(err.status)
        flash(err.message, 'error')
    return redirect(url_for('messaging.chat_page', cid=cid) + '#exchanges')


@messaging.get('/exchanges')
@page_login_required
def exchanges_page():
    uid = g.user['user_id']
    direction = request.args.get('direction', 'all')
    status = request.args.get('status') or None
    if direction not in ('all', 'incoming', 'outgoing'):
        direction = 'all'
    if status not in STATUSES:
        status = None
    pages = page_count(exchange_total(uid, direction, status), PAGE_SIZE)
    page = min(page_number(), pages)
    rows = exchange_list(uid, direction, status, PAGE_SIZE, (page - 1) * PAGE_SIZE)
    for row in rows:
        row['actions'] = allowed_targets(row, uid)
    return render_template('messaging/exchanges.html', exchanges=rows, direction=direction, status=status,
                           statuses=STATUSES, page=page, pages=pages)


@messaging.post('/exchanges/<int:rid>/status')
@page_login_required
def exchange_status_page(rid):
    labels = {'ACCEPTED': 'accepted', 'REJECTED': 'declined', 'CANCELED': 'canceled',
              'COMPLETED': 'marked as completed'}
    try:
        target = change_exchange_status(g.user['user_id'], rid, request.form.get('status'))
        flash(f'Exchange {labels[target]}.', 'success')
    except Refused as err:
        if err.status in (403, 404):
            abort(err.status)
        flash(err.message, 'error')
    return redirect(back_to(url_for('messaging.exchanges_page')))


@messaging.post('/exchanges/<int:rid>/delete')
@page_login_required
def exchange_delete_page(rid):
    try:
        delete_exchange(g.user['user_id'], rid)
        flash('Exchange request deleted.', 'success')
    except Refused as err:
        if err.status in (403, 404):
            abort(err.status)
        flash(err.message, 'error')
    return redirect(back_to(url_for('messaging.exchanges_page')))
