"""Sarvar: administrator tools and own ranking (FR-15 to FR-19). Used by the JSON API and the web pages."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import wraps
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException
from db import execute, get_db, query
from auth import page_admin_required, page_login_required
from profiles import REASONS
from queries import MODERATION_PRIORITY, OWN_RANKING, WEEKLY_ACTIVITY

admin = Blueprint('admin', __name__)

STATUSES = ('OPEN', 'UNDER_REVIEW', 'RESOLVED', 'DISMISSED')
WEIGHTS = ('rating_weight', 'exchange_weight', 'skill_match_weight', 'activity_weight')
LIMITS = ('search_limit', 'recommendation_limit')
REPORTS_PER_PAGE = 20


# FR-15: own popularity rank
def own_ranking(uid):
    return query(OWN_RANKING, (uid,), one=True)


# FR-16: settings
def all_settings():
    return query('SELECT s.*, u.username AS updated_by FROM SystemSetting s '
                 'LEFT JOIN `User` u ON u.user_id=s.updated_by_id ORDER BY s.setting_key')


def setting_number(key, raw):
    try:
        value = float(raw)
    except (ValueError, TypeError):
        abort(400, 'Invalid numeric setting.')
    if key in WEIGHTS:
        valid = 0 <= value <= 1
    else:
        valid = key in LIMITS and 1 <= value <= 100 and value.is_integer()
    if isinstance(raw, bool) or not valid:
        abort(400, 'Setting name or value is outside its allowed range.')
    return Decimal(str(round(value, 4)))


def save_settings(values, admin_id):
    """Check every value first, then save the changed ones together. Returns how many changed."""
    checked = {key: setting_number(key, raw) for key, raw in values.items()}
    rows = query('SELECT setting_key,setting_value FROM SystemSetting ORDER BY setting_key FOR UPDATE')
    current = {row['setting_key']: row['setting_value'] for row in rows}
    changed = 0
    for key, value in checked.items():
        if key not in current:
            abort(404, 'Setting not found.')
        if current[key] != value:
            execute('UPDATE SystemSetting SET setting_value=%s,updated_by_id=%s,updated_at=UTC_TIMESTAMP() '
                    'WHERE setting_key=%s', (value, admin_id, key))
            changed += 1
    get_db().commit()
    return changed


# FR-17: reports
def report_filters(args):
    status = args.get('status', '')
    if status not in ('',) + STATUSES:
        abort(400, 'Invalid report status.')
    days = {}
    for name in ('from', 'to'):
        raw = args.get(name, '')
        try:
            days[name] = datetime.strptime(raw, '%Y-%m-%d').date() if raw else None
        except ValueError:
            abort(400, f'Invalid {name} date; use YYYY-MM-DD.')
    if days['from'] and days['to'] and days['from'] > days['to']:
        abort(400, 'The from date must not be after the to date.')
    return dict(status=status, reason=args.get('reason', '').strip()[:120], **days)


def list_reports(filters, limit, offset=0):
    where, values = ['TRUE'], []
    if filters['status']:
        where.append('r.status=%s')
        values.append(filters['status'])
    if filters['reason']:
        # LOCATE treats % and _ as ordinary characters, unlike LIKE.
        where.append('LOCATE(%s,r.reason)>0')
        values.append(filters['reason'])
    if filters['from']:
        where.append('r.created_at>=%s')
        values.append(filters['from'])
    if filters['to'] and filters['to'] < date.max:
        where.append('r.created_at<%s')
        values.append(filters['to'] + timedelta(days=1))
    return query('SELECT r.*, a.username AS reporter, b.username AS reported_user, b.status AS reported_status '
                 'FROM Report r JOIN `User` a ON a.user_id=r.reporter_id JOIN `User` b ON b.user_id=r.reported_user_id '
                 'WHERE ' + ' AND '.join(where) + ' ORDER BY r.created_at DESC,r.report_id DESC LIMIT %s OFFSET %s',
                 tuple(values) + (limit, offset))


def report_messages(report_id, admin_id):
    row = query("SELECT conversation_id FROM Report WHERE report_id=%s AND status IN ('OPEN','UNDER_REVIEW')",
                (report_id,), one=True)
    if not row or not row['conversation_id']:
        abort(404, 'No conversation under investigation for this report.')
    current_app.logger.info('Admin %s inspected report %s conversation %s at %s',
                            admin_id, report_id, row['conversation_id'], datetime.now(timezone.utc).isoformat())
    return query('SELECT m.*, u.username AS sender FROM Message m JOIN `User` u ON u.user_id=m.sender_id '
                 'WHERE m.conversation_id=%s ORDER BY m.sent_at DESC,m.message_id DESC LIMIT 100',
                 (row['conversation_id'],))


def reports_by_priority(minimum=2):
    return query(MODERATION_PRIORITY, (minimum,))


def keep_ban_reason(report_id, uid):
    """A banned member must keep at least one RESOLVED report. The account lock makes two admins take turns."""
    account = query('SELECT status FROM `User` WHERE user_id=%s FOR UPDATE', (uid,), one=True)
    if account['status'] == 'BANNED' and not query(
            "SELECT report_id FROM Report WHERE reported_user_id=%s AND status='RESOLVED' AND report_id<>%s LIMIT 1 FOR UPDATE",
            (uid, report_id), one=True):
        abort(409, 'This report is the reason for a ban, so it must stay resolved. Unban the member first.')


# FR-17: an admin reports the member who sent a chat report, when that member was abusive too
def report_reporter(report_id, admin_id, reason, details):
    first = query('SELECT reporter_id,conversation_id,status FROM Report WHERE report_id=%s FOR UPDATE', (report_id,), one=True)
    if not first:
        abort(404, 'Report not found.')
    # Same rule as reading the chat, so a closed chat cannot be opened again this way.
    if not first['conversation_id'] or first['status'] not in STATUSES[:2]:
        abort(409, 'The other person can only be reported while a chat report is open or under review.')
    uid, cid = first['reporter_id'], first['conversation_id']
    if reason not in REASONS:
        abort(400, 'Choose a reason from the list.')
    if len(details) > 1000:
        abort(400, 'Keep the details under 1000 characters.')
    # Locking the chat makes two admins take turns, so both cannot pass the duplicate check.
    chat = query('SELECT user_low_id,user_high_id FROM Conversation WHERE conversation_id=%s FOR UPDATE', (cid,), one=True)
    if uid == admin_id or uid not in (chat['user_low_id'], chat['user_high_id']):
        abort(409, 'This report was opened by an admin, so there is no other person to report.')
    if query('SELECT status FROM `User` WHERE user_id=%s', (uid,), one=True)['status'] == 'DELETED':
        abort(409, 'This account is deleted.')
    existing = query('SELECT report_id FROM Report WHERE conversation_id=%s AND reported_user_id=%s LIMIT 1 FOR UPDATE',
                     (cid, uid), one=True)
    if existing:
        abort(409, f"Report #{existing['report_id']} is already about this person and this chat.")
    new_id, _ = execute('INSERT INTO Report (reporter_id,reported_user_id,conversation_id,reason,details) VALUES (%s,%s,%s,%s,%s)',
                        (admin_id, uid, cid, reason, details or None))
    get_db().commit()
    return new_id


# FR-17: remove an invalid report; only a DISMISSED one, because a ban needs its RESOLVED report
def delete_report(report_id, admin_id):
    row = query('SELECT status FROM Report WHERE report_id=%s FOR UPDATE', (report_id,), one=True)
    if not row:
        abort(404, 'Report not found.')
    if row['status'] != 'DISMISSED':
        abort(409, 'Only a dismissed report can be deleted.')
    execute("DELETE FROM Report WHERE report_id=%s AND status='DISMISSED'", (report_id,))
    get_db().commit()
    current_app.logger.info('Admin %s deleted dismissed report %s', admin_id, report_id)


# FR-17, FR-18: report decision with an optional ban or unban, all in one transaction
def moderate(report_id, status, admin_id, ban=None):
    row = query('SELECT reported_user_id,status FROM Report WHERE report_id=%s FOR UPDATE', (report_id,), one=True)
    if not row:
        abort(404, 'Report not found.')
    if status not in STATUSES[1:]:
        abort(400, 'Invalid report status.')
    if row['status'] == 'RESOLVED' and status != 'RESOLVED':
        keep_ban_reason(report_id, row['reported_user_id'])
    canceled = 0
    if ban is not None:
        if not isinstance(ban, bool) or status != 'RESOLVED':
            abort(400, 'A ban/unban action requires boolean ban and RESOLVED status.')
        uid = row['reported_user_id']
        target = query('SELECT role,status FROM `User` WHERE user_id=%s FOR UPDATE', (uid,), one=True)
        if target['role'] == 'ADMIN' or target['status'] in ('DELETED', 'PENDING'):
            abort(409, 'This account cannot be banned or unbanned here.')
        execute('UPDATE `User` SET status=%s WHERE user_id=%s', ('BANNED' if ban else 'ACTIVE', uid))
        if ban:
            # The account lock above blocks new proposals and responses until this commits.
            # Separate updates let each side use its own index.
            for listing in ('requester_skill_id', 'recipient_skill_id'):
                _, affected = execute("UPDATE ExchangeRequest SET status='CANCELED' "
                                      f"WHERE status='PENDING' AND {listing} IN "
                                      '(SELECT user_skill_id FROM UserSkill WHERE user_id=%s)', (uid,))
                canceled += affected
    execute('UPDATE Report SET status=%s,handled_by_id=%s WHERE report_id=%s', (status, admin_id, report_id))
    get_db().commit()
    return canceled


# FR-19: statistics
def weekly_activity(weeks=8):
    return query(WEEKLY_ACTIVITY, (weeks - 1, weeks))


def platform_stats():
    return dict(
        users=query('SELECT status,COUNT(*) AS count FROM `User` GROUP BY status'),
        requests=query('SELECT status,COUNT(*) AS count FROM ExchangeRequest GROUP BY status'),
        totals=query('''SELECT (SELECT COUNT(*) FROM Message) AS messages,
            (SELECT COUNT(*) FROM Report WHERE status='OPEN') AS open_reports,
            (SELECT COUNT(*) FROM `User` WHERE last_active_at>=UTC_TIMESTAMP()-INTERVAL 7 DAY) AS active_7_days,
            (SELECT COUNT(*) FROM `User` WHERE last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY) AS active_30_days''', one=True),
        weekly=weekly_activity())


# Web pages
def form_errors(target):
    """Show a rejected form as a message on the page it came from."""
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            try:
                return view(*args, **kwargs)
            except HTTPException as error:
                get_db().rollback()
                flash(error.description, 'error')
                return redirect(url_for(target, **kwargs))
        return wrapped
    return decorate


@admin.get('/ranking')
@page_login_required
def ranking_page():
    weights = {row['setting_key']: row['setting_value'] for row in all_settings()}
    return render_template('admin/ranking.html', row=own_ranking(g.user['user_id']), weights=weights)


@admin.get('/admin')
@page_admin_required
def dashboard():
    return render_template('admin/dashboard.html', stats=platform_stats(), priority=reports_by_priority())


@admin.get('/admin/reports')
@page_admin_required
def reports_page():
    try:
        filters = report_filters(request.args)
    except HTTPException as error:
        flash(error.description, 'error')
        filters = report_filters({})
    number = request.args.get('page', '1')
    number = int(number) if number.isascii() and number.isdigit() and 0 < int(number[:6]) and len(number) < 6 else 1
    rows = list_reports(filters, REPORTS_PER_PAGE + 1, (number - 1) * REPORTS_PER_PAGE)
    shown = {key: str(value) for key, value in filters.items() if value}
    return render_template('admin/reports.html', rows=rows[:REPORTS_PER_PAGE], more=len(rows) > REPORTS_PER_PAGE,
                           page=number, filters=shown, statuses=STATUSES, reasons=REASONS)


@admin.get('/admin/reports/<int:report_id>')
@page_admin_required
def report_page(report_id):
    report = query('SELECT r.*, a.username AS reporter, b.username AS reported_user, b.status AS reported_status, '
                   'b.role AS reported_role, a.role AS reporter_role, a.status AS reporter_status, h.username AS handler FROM Report r '
                   'JOIN `User` a ON a.user_id=r.reporter_id JOIN `User` b ON b.user_id=r.reported_user_id '
                   'LEFT JOIN `User` h ON h.user_id=r.handled_by_id WHERE r.report_id=%s', (report_id,), one=True)
    if not report:
        abort(404, 'Report not found.')
    # Private messages are only read, and logged, when the admin asks for them.
    messages = None
    if request.args.get('messages') == '1' and report['conversation_id'] and report['status'] in STATUSES[:2]:
        messages = report_messages(report_id, g.user['user_id'])[::-1]
    return render_template('admin/report.html', report=report, messages=messages, reasons=REASONS)


@admin.post('/admin/reports/<int:report_id>')
@page_admin_required
@form_errors('admin.report_page')
def decide_report(report_id):
    choices = {'review': ('UNDER_REVIEW', None), 'resolve': ('RESOLVED', None), 'dismiss': ('DISMISSED', None),
               'ban': ('RESOLVED', True), 'unban': ('RESOLVED', False)}
    action = request.form.get('action')
    if action == 'report_reporter':
        new_id = report_reporter(report_id, g.user['user_id'], request.form.get('reason', ''),
                                 request.form.get('details', '').strip())
        flash(f'Report #{new_id} opened against the other person.', 'success')
        return redirect(url_for('admin.report_page', report_id=new_id))
    if action == 'delete':
        delete_report(report_id, g.user['user_id'])
        flash(f'Report #{report_id} deleted.', 'success')
        return redirect(url_for('admin.reports_page'))
    if action not in choices:
        abort(400, 'Choose an action.')
    status, ban = choices[action]
    canceled = moderate(report_id, status, g.user['user_id'], ban)
    text = {'ban': f'Member banned, report resolved, {canceled} pending exchange request(s) canceled.',
            'unban': 'Member unbanned and report resolved.'}
    flash(text.get(action, 'Report updated.'), 'success')
    return redirect(url_for('admin.report_page', report_id=report_id))


@admin.get('/admin/settings')
@page_admin_required
def settings_page():
    return render_template('admin/settings.html', rows=all_settings(), weights=WEIGHTS)


@admin.post('/admin/settings')
@page_admin_required
@form_errors('admin.settings_page')
def change_settings():
    values = {key: request.form[key] for key in WEIGHTS + LIMITS if key in request.form}
    changed = save_settings(values, g.user['user_id'])
    flash(f'{changed} setting(s) changed.', 'success')
    return redirect(url_for('admin.settings_page'))
