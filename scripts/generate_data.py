"""Generate 50 fictional users and related records, reproducibly."""
import csv
import hashlib
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import bcrypt
from faker import Faker

ROOT = Path(__file__).resolve().parents[1]
CATALOG = [
    ('Python', 'Programming'), ('SQL', 'Programming'),
    ('Web Development', 'Programming'), ('Data Analysis', 'Data'),
    ('Excel', 'Data'), ('Graphic Design', 'Design'),
    ('Photography', 'Creative Arts'), ('Guitar', 'Music'),
    ('Piano', 'Music'), ('English Conversation', 'Languages'),
    ('Turkish Conversation', 'Languages'), ('French', 'Languages'),
    ('Public Speaking', 'Communication'), ('Video Editing', 'Creative Arts'),
    ('Calculus', 'Mathematics'),
]


def generate():
    rng = random.Random(302)
    fake = Faker('en_US')
    fake.seed_instance(302)
    start = datetime(2026, 10, 1, 9)
    data = {}
    # Fixed demo-only bcrypt salt makes the exported dataset reproducible.
    # Real registrations must use bcrypt.gensalt() for a new random salt.
    password_hash = bcrypt.hashpw(b'SkillsDemo2026!', b'$2b$12$abcdefghijklmnopqrstuu').decode()
    users, profiles = [], []
    for uid in range(1, 51):
        status = 'ACTIVE' if uid <= 46 else ('PENDING' if uid <= 48 else ('BANNED' if uid == 49 else 'DELETED'))
        users.append(dict(user_id=uid, email=f'member{uid:02}@example.com',
            username=f'member{uid:02}', password_hash=password_hash,
            full_name=fake.name(), role='ADMIN' if uid <= 2 else 'USER',
            status=status, verified_at=None if status == 'PENDING' else start,
            created_at=start, last_active_at=start+timedelta(days=60) if status == 'ACTIVE' else None,
            deleted_at=start+timedelta(days=55) if status == 'DELETED' else None))
        profiles.append(dict(user_id=uid,
            bio=None if status == 'DELETED' else 'University student interested in practical skill exchanges.',
            profile_image_url=None,
            contact_email=None if status == 'DELETED' else f'member{uid:02}@example.com',
            contact_phone=None, updated_at=start))
    data['User'], data['UserProfile'] = users, profiles
    tokens = []
    for i in range(1,36):
        purpose = ['VERIFY_EMAIL','RESET_PASSWORD','CHANGE_EMAIL'][(i-1)%3]
        created = start+timedelta(days=59)
        tokens.append(dict(token_id=i, user_id=47 if purpose=='VERIFY_EMAIL' else 3+(i%44),
            token_hash=hashlib.sha256(f'fictional-unused-demo-token-{i}'.encode()).hexdigest(),
            purpose=purpose, created_at=created,
            expires_at=created+timedelta(hours=1 if i%3==0 else 96),
            used_at=created+timedelta(minutes=20) if i%4==0 else None,
            pending_email=f'new.member{i}@example.com' if purpose=='CHANGE_EMAIL' else None))
    data['AuthToken'] = tokens
    data['Skill'] = [dict(skill_id=i,skill_name=name,category=cat,
        description=f'Peer learning sessions covering {name.lower()}.',is_active=1)
        for i,(name,cat) in enumerate(CATALOG,1)]
    listings, offers = [], {}
    for uid in range(1,51):
        for offset,kind in [(0,'OFFER'),(4,'LEARN'),(7,'OFFER')]:
            sid = (uid+offset-1)%15+1
            lid = len(listings)+1
            listings.append(dict(user_skill_id=lid,user_id=uid,skill_id=sid,skill_type=kind,
                proficiency='INTERMEDIATE' if kind=='OFFER' else 'BEGINNER',
                description=(f'I offer weekly {CATALOG[sid-1][0]} practice.' if kind=='OFFER'
                    else f'I want help learning {CATALOG[sid-1][0]}.'),
                created_at=start+timedelta(days=1),is_active=int(uid<=46)))
            if offset==0:
                offers[uid]=lid
    for uid in range(3,13):
        sid=(uid+10-1)%15+1
        listings.append(dict(user_skill_id=len(listings)+1,user_id=uid,skill_id=sid,
            skill_type='LEARN',proficiency='BEGINNER',description=f'Looking for {CATALOG[sid-1][0]} lessons.',
            created_at=start+timedelta(days=2),is_active=1))
    data['UserSkill']=listings
    pairs=[(a,b) for a in range(3,47) for b in range(a+1,47)]
    rng.shuffle(pairs)
    conversations=[]
    for cid,(a,b) in enumerate(pairs[:110],1):
        conversations.append(dict(conversation_id=cid,user_low_id=a,user_high_id=b,
            initiated_from_user_skill_id=offers[b],created_at=start+timedelta(days=3)))
    data['Conversation']=conversations
    messages=[]
    for i in range(1500):
        c=conversations[i%110]
        a,b=c['user_low_id'],c['user_high_id']
        sender=a if (i//110)%2==0 else b
        skill=CATALOG[(b-1)%15][0]
        texts=[f'Hi! I saw your {skill} listing. Would you like to exchange skills?',
            'Yes, a weekly session would work for me. Are you free on Saturday?',
            'Saturday at 14:00 works. Shall we meet at the university library?',
            'That sounds good. I will bring some practice exercises.']
        sent=start+timedelta(days=4,minutes=i)
        messages.append(dict(message_id=i+1,conversation_id=c['conversation_id'],sender_id=sender,
            message_text=texts[(i//110)%4],sent_at=sent,
            read_at=sent+timedelta(minutes=5) if i%4 else None))
    data['Message']=messages
    requests=[]
    for i in range(1,181):
        c=conversations[(i-1)%110]
        a,b=c['user_low_id'],c['user_high_id']
        status='COMPLETED' if i<=100 else ['PENDING','ACCEPTED','REJECTED','CANCELED'][(i-101)%4]
        day=10 if i<=110 else 30
        requests.append(dict(request_id=i,conversation_id=c['conversation_id'],requester_id=a,
            recipient_id=b,requester_skill_id=offers[a],recipient_skill_id=offers[b],status=status,
            note='Exchange two one-hour peer learning sessions at the library.',
            created_at=start+timedelta(days=day),
            responded_at=start+timedelta(days=day+1) if status in ('ACCEPTED','REJECTED','COMPLETED') else None,
            completed_at=start+timedelta(days=day+7) if status=='COMPLETED' else None))
    data['ExchangeRequest']=requests
    reviews=[]
    comments=['Clear explanations and useful practice exercises.',
              'Helpful session. We agreed on a follow-up practice plan.',
              'Good exchange, although scheduling took some time.']
    for r in requests[:90]:
        for reviewer,reviewed in [(r['requester_id'],r['recipient_id']),(r['recipient_id'],r['requester_id'])]:
            reviews.append(dict(review_id=len(reviews)+1,exchange_request_id=r['request_id'],
                reviewer_id=reviewer,reviewed_user_id=reviewed,rating=rng.choice([3,4,4,5,5]),
                comment=rng.choice(comments),created_at=r['completed_at']+timedelta(days=1)))
    data['Review']=reviews
    consents=[]
    eligible=requests[:50]+[r for r in requests[100:] if r['status']=='ACCEPTED'][:10]
    for r in eligible:
        for uid in [r['requester_id'],r['recipient_id']]:
            when=r['responded_at']+timedelta(hours=1)
            consents.append(dict(request_id=r['request_id'],user_id=uid,consented_at=when,
                revoked_at=when+timedelta(days=2) if r['request_id']%7==0 and uid==r['recipient_id'] else None))
    data['ExchangeConsent']=consents
    reports=[]
    for i in range(1,61):
        c=conversations[i-1]
        status=['OPEN','UNDER_REVIEW','RESOLVED','DISMISSED'][(i-1)%4]
        reports.append(dict(report_id=i,reporter_id=c['user_low_id'],reported_user_id=c['user_high_id'],
            conversation_id=c['conversation_id'] if i%2 else None,
            reason=['Missed session','Unwanted repeated messages','Inaccurate skill description'][(i-1)%3],
            details='Fictional moderation scenario for testing the report workflow.',status=status,
            handled_by_id=None if status=='OPEN' else 1+(i%2),created_at=start+timedelta(days=50)))
    data['Report']=reports
    settings=[('rating_weight',.35),('exchange_weight',.25),('skill_match_weight',.3),
              ('activity_weight',.1),('search_limit',20),('recommendation_limit',20)]
    data['SystemSetting']=[dict(setting_key=k,setting_value=v,description=k.replace('_',' ').capitalize(),
        updated_by_id=1,updated_at=start) for k,v in settings]
    # Dict order is also the foreign-key insertion order.
    return {t:data[t] for t in ['User','UserProfile','AuthToken','Skill','UserSkill',
        'Conversation','Message','ExchangeRequest','ExchangeConsent','Review','Report','SystemSetting']}


def literal(value):
    if value is None:
        return 'NULL'
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def export(data):
    folder = ROOT / 'data'
    folder.mkdir(exist_ok=True)
    seed_folder = ROOT / 'sql' / 'seed'
    seed_folder.mkdir(parents=True, exist_ok=True)
    order = ['User', 'AuthToken', 'UserProfile', 'Skill', 'UserSkill',
             'Conversation', 'Message', 'ExchangeRequest', 'ExchangeConsent',
             'Review', 'Report', 'SystemSetting']
    owners = {
        'User': 'Nigar Hajiyeva', 'AuthToken': 'Nigar Hajiyeva',
        'ExchangeConsent': 'Nigar Hajiyeva', 'UserProfile': 'Emina Mandzukic',
        'Review': 'Emina Mandzukic', 'Skill': 'Rafi Putra Abdurrahman',
        'UserSkill': 'Rafi Putra Abdurrahman', 'Report': 'Sarvar Abdulloev',
        'SystemSetting': 'Sarvar Abdulloev', 'Conversation': 'Anthony Yua Ior',
        'Message': 'Anthony Yua Ior', 'ExchangeRequest': 'Anthony Yua Ior',
    }
    statements = []
    for index, table in enumerate(order, 1):
        rows = data[table]
        columns = list(rows[0])
        with (folder / f'{table}.csv').open('w', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        sql = f'-- {table}: {len(rows)} synthetic rows. Responsible: {owners[table]}\n'
        sql += f"INSERT INTO `{table}` (" + ', '.join(f'`{c}`' for c in columns) + ') VALUES\n'
        values = []
        for row in rows:
            values.append('(' + ', '.join(literal(row[c]) for c in columns) + ')')
        sql += ',\n'.join(values) + ';\n'
        (seed_folder / f'{index:02}_{table}.sql').write_text(sql)
        statements.append(sql)
    header = '-- Run in an empty skills_exchange database after creating all tables.\n'
    header += 'SET NAMES utf8mb4;\nSTART TRANSACTION;\n\n'
    (ROOT / 'sql' / 'seed_complete.sql').write_text(header + '\n'.join(statements) + '\nCOMMIT;\n')
    counts = {table: len(rows) for table, rows in data.items()}
    (folder / 'manifest.json').write_text(json.dumps({
        'seed': 302, 'users': 50, 'total_rows': sum(counts.values()),
        'row_counts': counts,
    }, indent=2) + '\n')
    print(json.dumps(counts, indent=2))


if __name__ == '__main__':
    export(generate())
