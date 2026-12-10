"""Assigned review/maintenance: Nigar, generation; Rafi, timing and concurrent reads.
Run ONLY against the isolated skills_performance database; never the demo database.
"""
import argparse
import csv
import json
import os
import platform
import statistics
import sys
import time
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from argparse import Namespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mysql.connector
from queries import MESSAGE_HISTORY, POPULAR_USERS, RECOMMENDATIONS, SEARCH_USERS
from generate_data import generate, load_mysql, SCALES, DEMO_PASSWORD

TABLES = ['User', 'AuthToken', 'UserProfile', 'Skill', 'UserSkill', 'Conversation',
          'Message', 'ExchangeRequest', 'ExchangeConsent', 'Review', 'Report', 'SystemSetting']

def connect():
    if os.getenv('DB_NAME') != 'skills_performance':
        raise RuntimeError('Refusing to operate outside skills_performance.')
    return mysql.connector.connect(host=os.getenv('DB_HOST','mysql-performance'),
        port=int(os.getenv('DB_PORT','3306')), user=os.getenv('DB_USER','skills_app'),
        password=os.environ['DB_PASSWORD'], database='skills_performance', autocommit=False)


def load_scale(connection, scale, seed, now):
    # Use Nigar's generator unchanged. This file only loads and measures its output.
    rows = generate(scale, seed, now)
    cursor = connection.cursor()
    for table in reversed(TABLES):
        cursor.execute('DROP TABLE IF EXISTS `'+table+'`')
    schema = Path(__file__).resolve().parents[1]/'sql/schema_complete.sql'
    for statement in schema.read_text().split(';'):
        statement = '\n'.join(line for line in statement.splitlines() if not line.strip().startswith('--')).strip()
        if statement:
            cursor.execute(statement)
    cursor.close()
    options = Namespace(host=os.getenv('DB_HOST','mysql-performance'),
        port=int(os.getenv('DB_PORT','3306')), user=os.getenv('DB_USER','skills_app'),
        password=os.environ['DB_PASSWORD'], database='skills_performance')
    load_mysql(rows, options)
    verify_seed(connection, now)
    return {table: len(records) for table, (columns, records) in rows.items()}


def verify_seed(connection, now):
    source = Path(__file__).resolve().parents[1]/'sql/03_verify.sql'
    sql = '\n'.join(line for line in source.read_text().splitlines() if not line.strip().startswith('--'))
    check = next(part.strip() for part in sql.split(';') if part.strip().startswith('SELECT check_name, violations'))
    cursor = connection.cursor()
    cursor.execute('SET @now=%s', (now,))
    cursor.execute(check)
    violations = [(name, number) for name, number in cursor.fetchall() if number]
    cursor.close()
    connection.rollback()
    if violations:
        raise RuntimeError('Generated data failed verification: '+str(violations))
    print('Generator consistency checks: PASS',flush=True)


def select_inputs(connection):
    # IDs and usernames vary with the generator's scale; do not assume user 3.
    cursor = connection.cursor(dictionary=True)
    cursor.execute("SELECT user_id,username FROM `User` WHERE username='demo1' AND status='ACTIVE'")
    user = cursor.fetchone()
    if user is None:
        raise RuntimeError('The generated scale has no ACTIVE demo1 account.')
    # Use the same core skill at every size so search comparisons are meaningful.
    cursor.execute("SELECT skill_name FROM Skill WHERE skill_name='Python' AND is_active=TRUE")
    skill = cursor.fetchone()
    if skill is None:
        raise RuntimeError('The generated catalog has no active Python skill.')
    cursor.execute('SELECT c.conversation_id FROM Conversation c JOIN Message m USING(conversation_id) WHERE c.user_low_id=%s OR c.user_high_id=%s GROUP BY c.conversation_id ORDER BY COUNT(*) DESC,c.conversation_id LIMIT 1', (user['user_id'],user['user_id']))
    chat = cursor.fetchone()
    if chat is None:
        raise RuntimeError('demo1 has no message history to benchmark.')
    cursor.close()
    connection.rollback()
    return dict(user_id=user['user_id'],username=user['username'],keyword=skill['skill_name'],conversation_id=chat['conversation_id'])


def workload(inputs):
    user_id = inputs['user_id']
    keyword = '%' + inputs['keyword'] + '%'
    return {
        'message_history':(MESSAGE_HISTORY,(inputs['conversation_id'],),200),
        'profile':('SELECT user_id,bio FROM UserProfile WHERE user_id=%s',(user_id,),200),
        'search':(SEARCH_USERS,('OFFER',keyword,keyword,keyword,keyword,'','','','',0,20,0),2000),
        'recommendations':(RECOMMENDATIONS,(user_id,)*4,2000),
        'popular':(POPULAR_USERS+' LIMIT 10',(),2000),
    }


def timed_read(item):
    name, (sql,params,target) = item
    connection = connect()
    cursor = connection.cursor()
    try:
        begin=time.perf_counter_ns()
        cursor.execute(sql,params)
        cursor.fetchall()
        return (time.perf_counter_ns()-begin)/1e6
    finally:
        cursor.close()
        connection.close()


def measure(connection, counts, scale, repeats, workers, inputs):
    rows=[]
    cursor=connection.cursor()
    for name,(sql,params,target) in workload(inputs).items():
        for _ in range(3):
            cursor.execute(sql,params)
            cursor.fetchall()
        samples=[]
        for _ in range(repeats):
            begin=time.perf_counter_ns()
            cursor.execute(sql,params)
            cursor.fetchall()
            samples.append((time.perf_counter_ns()-begin)/1e6)
        ordered=sorted(samples)
        p95=ordered[max(0, int(len(ordered)*.95+.999)-1)]
        rows.append(dict(scale=scale,users=counts['User'],listings=counts['UserSkill'],messages=counts['Message'],
                         query=name,mode='sequential',workers=1,repeats=repeats,
                         median_ms=statistics.median(samples),p95_ms=p95,target_ms=target,passes_p95=p95<=target))
    cursor.close()
    # Controlled read stress: each worker has its own DB connection.
    for name in ('message_history','search','recommendations'):
        item=(name,workload(inputs)[name])
        with ThreadPoolExecutor(max_workers=workers) as pool:
            values=list(pool.map(timed_read,[item]*(repeats*workers)))
        values.sort()
        p95=values[max(0,int(len(values)*.95+.999)-1)]
        rows.append(dict(scale=scale,users=counts['User'],listings=counts['UserSkill'],messages=counts['Message'],
                         query=name,mode='concurrent',workers=workers,repeats=len(values),
                         median_ms=statistics.median(values),p95_ms=p95,target_ms=item[1][2],passes_p95=p95<=item[1][2]))
    return rows



def http_read(item):
    base, path, token = item
    headers = {'Authorization': 'Bearer '+token}
    begin = time.perf_counter_ns()
    with urllib.request.urlopen(urllib.request.Request(base+path, headers=headers), timeout=120) as response:
        payload = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError('HTTP benchmark request failed')
    return (time.perf_counter_ns()-begin)/1e6


def measure_http(base, counts, scale, repeats, workers, inputs):
    login = urllib.request.Request(base+'/api/login',
        data=json.dumps({'identifier':inputs['username'],'password':DEMO_PASSWORD}).encode(),
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(login) as response:
        token=json.loads(response.read())['token']
    rows=[]
    for name,path,target in [('profile',f"/api/users/{inputs['user_id']}",200),('search','/api/search?q='+urllib.parse.quote(inputs['keyword']),2000),('recommendations','/api/recommendations',2000)]:
        item=(base,path,token)
        for _ in range(3):
            http_read(item)
        for mode in ('http-sequential','http-concurrent'):
            if mode=='http-sequential':
                values=[http_read(item) for _ in range(repeats)]
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    values=list(pool.map(http_read,[item]*(repeats*workers)))
            values.sort()
            p95=values[max(0,int(len(values)*.95+.999)-1)]
            rows.append(dict(scale=scale,users=counts['User'],listings=counts['UserSkill'],messages=counts['Message'],
                query=name,mode=mode,workers=1 if mode=='http-sequential' else workers,repeats=len(values),
                median_ms=statistics.median(values),p95_ms=p95,target_ms=target,passes_p95=p95<=target))
    return rows


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scales',choices=list(SCALES),nargs='+',default=['small','medium','large','xlarge'])
    parser.add_argument('--seed',type=int,default=302)
    parser.add_argument('--now',default='2026-12-07 08:00:00')
    parser.add_argument('--repeats',type=int,default=30)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--output',default='/results')
    parser.add_argument('--http-base',default='http://flask-performance:5001')
    parser.add_argument('--reset-performance-database',action='store_true',required=True,
                        help='Explicitly allow replacing only the isolated performance database.')
    args=parser.parse_args()
    if not 5<=args.repeats<=1000 or not 1<=args.workers<=16:
        parser.error('Use repeats 5–1000 and workers 1–16.')
    now = datetime.strptime(args.now, '%Y-%m-%d %H:%M:%S')
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=True)
    all_rows=[]
    manifests=[]
    connection=connect()
    try:
        for scale in args.scales:
            begin=time.perf_counter()
            counts=load_scale(connection,scale,args.seed,now)
            inputs=select_inputs(connection)
            elapsed=time.perf_counter()-begin
            manifests.append(dict(scale=scale,row_counts=counts,generation_seconds=elapsed,inputs=inputs))
            print(json.dumps(manifests[-1]),flush=True)
            all_rows.extend(measure(connection,counts,scale,args.repeats,args.workers,inputs))
            all_rows.extend(measure_http(args.http_base,counts,scale,args.repeats,args.workers,inputs))
            with (output/'query_times.csv').open('w',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=list(all_rows[0]))
                writer.writeheader()
                writer.writerows(all_rows)
            (output/'dataset_sizes.json').write_text(json.dumps(manifests,indent=2))
        cursor=connection.cursor()
        cursor.execute('SELECT VERSION()')
        version=cursor.fetchone()[0]
        cursor.close()
        (output/'environment.json').write_text(json.dumps(dict(mysql=version,python=platform.python_version(),
            platform=platform.platform(),workers=args.workers,repeats=args.repeats,
            clock='perf_counter_ns',warmups=3,generator='scripts/generate_data.py (Nigar)',seed=args.seed,data_ends_at=args.now,
            sql_measurement='execute plus fetchall; connection setup excluded',
            http_measurement='full Flask HTTP response including connection/authentication/SQL/JSON; login excluded',
            cache='warm; three warmups',cpu_count=os.cpu_count(),host_scope='one host'),indent=2))
    finally:
        connection.close()
