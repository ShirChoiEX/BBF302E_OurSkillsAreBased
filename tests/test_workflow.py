"""Real MySQL integration checks. Temporary users and their records are removed."""
import json
import sys
import uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import app
from db import connect

client=app.test_client()
connection=connect()
cursor=connection.cursor(dictionary=True)
uids=[]
skill_ids=[]
evidence=[]


def call(method,path,expected=200,token=None,data=None):
    headers={'Authorization':'Bearer '+token} if token else {}
    response=client.open(path,method=method,headers=headers,json=data)
    payload=response.get_json()
    assert response.status_code==expected,(method,path,response.status_code,payload)
    # Record actual outputs without tokens, credentials or private contacts.
    if path != '/api/login' and '/consent' not in path and '/me/profile' not in path:
        evidence.append(dict(method=method,path=path,status=response.status_code,
                             response=payload if len(str(payload))<2500 else 'Response validated; shortened in evidence file.'))
    return payload


try:
    cursor.execute('SELECT COUNT(*) AS n FROM `User`')
    original_users=cursor.fetchone()['n']
    cursor.execute('SELECT password_hash FROM `User` WHERE user_id=3')
    hashed=cursor.fetchone()['password_hash']
    cursor.execute("SELECT skill_id,skill_name FROM Skill WHERE skill_name IN ('Python','Guitar') AND is_active=TRUE")
    skill_map={row['skill_name']:row['skill_id'] for row in cursor.fetchall()}
    python_id,guitar_id=skill_map['Python'],skill_map['Guitar']
    prefix='m3test_'+uuid.uuid4().hex[:8]
    for i in range(4):
        username=f'{prefix}_{i}'
        cursor.execute("INSERT INTO `User`(email,username,password_hash,full_name,role,status,verified_at) VALUES(%s,%s,%s,%s,%s,'ACTIVE',UTC_TIMESTAMP())",
            (username+'@example.com',username,hashed,'Temporary Integration User','ADMIN' if i==3 else 'USER'))
        uid=cursor.lastrowid
        uids.append(uid)
        cursor.execute('INSERT INTO UserProfile(user_id,contact_email) VALUES(%s,%s)',(uid,username+'@example.com'))
    connection.commit()
    a,b,outsider,admin=uids
    tokens=[]
    for i in range(4):
        tokens.append(call('POST','/api/login',data={'identifier':f'{prefix}_{i}','password':'SkillsDemo2026!'})['token'])
    ta,tb,to,tm=tokens
    call('POST','/api/login',401,data={'identifier':prefix+'_0','password':'wrongpassword'})
    call('GET','/api/me/profile',401)
    call('GET','/api/admin/stats',403,ta)
    assert client.get('/').status_code==200
    call('GET','/health')
    call('GET','/api/skills?q=Python')
    call('GET','/api/search?q=Python')
    assert call('GET',"/api/search?q=%27%20OR%201%3D1%20--")==[]
    call('GET','/api/search?min_rating=nan',400)
    call('PATCH','/api/me/profile',token=ta,data={'bio':'I offer Python practice.'})
    profile=call('GET',f'/api/users/{a}')
    assert 'contact_email' not in profile and 'password_hash' not in profile
    la=call('POST','/api/listings',201,ta,{'skill_id':python_id,'skill_type':'OFFER','description':'Python sessions.'})['user_skill_id']
    lb=call('POST','/api/listings',201,tb,{'skill_id':guitar_id,'skill_type':'OFFER'})['user_skill_id']
    call('POST','/api/listings',409,ta,{'skill_id':python_id,'skill_type':'OFFER'})
    call('PATCH',f'/api/listings/{la}',403,tb,{'proficiency':'ADVANCED'})
    call('PATCH',f'/api/listings/{la}',token=ta,data={'proficiency':'ADVANCED','description':'Weekend practice.'})
    call('POST','/api/listings',201,ta,{'skill_id':guitar_id,'skill_type':'LEARN'})
    cid=call('POST','/api/conversations',201,ta,{'other_user_id':b,'initiated_from_user_skill_id':lb})['conversation_id']
    assert call('POST','/api/conversations',token=tb,data={'other_user_id':a})['conversation_id']==cid
    call('GET',f'/api/conversations/{cid}/messages',403,to)
    mid=call('POST',f'/api/conversations/{cid}/messages',201,ta,{'message_text':'Shall we meet at the library?'})['message_id']
    call('PATCH',f'/api/messages/{mid}/read',403,ta,{})
    call('PATCH',f'/api/messages/{mid}/read',token=tb,data={})
    call('GET',f'/api/conversations/{cid}/messages?q=library',token=tb)
    inbox=call('GET','/api/conversations',token=ta)
    assert inbox[0]['other_user_id']==b
    assert inbox[0]['unread_count']==0
    found=call('GET',f'/api/messages?q=library&conversation_id={cid}',token=tb)
    assert len(found)==1 and found[0]['other_username']==prefix+'_0'
    assert call('GET',f'/api/conversations/{cid}/messages?q=not_in_this_chat',token=tb)==[]
    assert call('GET','/api/messages?q=library',token=to)==[]
    call('GET','/api/messages?q=library&conversation_id=bad',400,tb)
    call('POST',f'/api/conversations/{cid}/messages',400,ta,{'message_text':'x'*2001})
    call('POST','/api/exchanges',400,ta,{'conversation_id':cid,'requester_skill_id':lb,'recipient_skill_id':la})
    rid=call('POST','/api/exchanges',201,ta,{'conversation_id':cid,'requester_skill_id':la,'recipient_skill_id':lb,'note':'Two one-hour sessions.'})['request_id']
    call('POST',f'/api/exchanges/{rid}/reviews',409,ta,{'rating':5})
    call('PUT',f'/api/exchanges/{rid}/consent',409,ta,{})
    call('PATCH',f'/api/exchanges/{rid}/status',403,ta,{'status':'ACCEPTED'})
    call('PATCH',f'/api/exchanges/{rid}/status',token=tb,data={'status':'ACCEPTED'})
    assert not call('PUT',f'/api/exchanges/{rid}/consent',token=ta,data={})['contacts']
    consent=call('PUT',f'/api/exchanges/{rid}/consent',token=tb,data={})
    assert consent['mutual_consent'] and len(consent['contacts'])==2
    assert not call('DELETE',f'/api/exchanges/{rid}/consent',token=ta,data={})['contacts']
    assert call('PUT',f'/api/exchanges/{rid}/consent',token=ta,data={})['mutual_consent']
    call('GET',f'/api/exchanges/{rid}/consent',403,to)
    call('PATCH',f'/api/exchanges/{rid}/status',token=ta,data={'status':'COMPLETED'})
    call('PATCH',f'/api/exchanges/{rid}/status',409,tb,{'status':'ACCEPTED'})
    call('POST',f'/api/exchanges/{rid}/reviews',400,ta,{'rating':6})
    review=call('POST',f'/api/exchanges/{rid}/reviews',201,ta,{'rating':5,'comment':'Clear explanations.'})['review_id']
    call('POST',f'/api/exchanges/{rid}/reviews',409,ta,{'rating':4})
    call('PATCH',f'/api/reviews/{review}',403,tb,{'rating':4})
    call('PATCH',f'/api/reviews/{review}',token=ta,data={'rating':4,'comment':'Helpful exercises.'})
    call('DELETE',f'/api/reviews/{review}',token=ta,data={})
    call('GET','/api/exchanges?status=COMPLETED',token=tb)
    call('GET','/api/popular')
    call('GET','/api/recommendations',token=ta)
    call('GET','/api/me/ranking',token=ta)
    report=call('POST','/api/reports',201,ta,{'reported_user_id':b,'conversation_id':cid,'reason':'Missed session'})['report_id']
    call('GET','/api/reports',token=ta)
    call('GET','/api/admin/reports?status=OPEN',token=tm)
    call('GET',f'/api/admin/reports/{report}/messages',403,ta)
    call('GET',f'/api/admin/reports/{report}/messages',token=tm)
    call('PATCH',f'/api/admin/reports/{report}',400,tm,{'status':'UNDER_REVIEW','ban':True})
    call('PATCH',f'/api/admin/reports/{report}',token=tm,data={'status':'RESOLVED','ban':True})
    call('GET','/api/me/profile',401,tb)
    call('POST',f'/api/conversations/{cid}/messages',409,ta,{'message_text':'Blocked while banned.'})
    call('GET',f'/api/admin/reports/{report}/messages',404,tm)
    call('PATCH',f'/api/admin/reports/{report}',token=tm,data={'status':'RESOLVED','ban':False})
    call('GET','/api/me/profile',token=tb)
    call('GET','/api/admin/settings',token=tm)
    call('PATCH','/api/admin/settings',400,tm,{'setting_key':'rating_weight','setting_value':2})
    # Assign the temporary admin only briefly; restore the original editor below.
    cursor.execute("SELECT setting_value,updated_by_id,updated_at FROM SystemSetting WHERE setting_key='rating_weight'")
    original_setting=cursor.fetchone()
    connection.rollback()
    call('PATCH','/api/admin/settings',token=tm,data={'setting_key':'rating_weight','setting_value':float(original_setting['setting_value'])})
    cursor.execute("UPDATE SystemSetting SET setting_value=%s,updated_by_id=%s,updated_at=%s WHERE setting_key='rating_weight'",tuple(original_setting.values()))
    connection.commit()
    sid=call('POST','/api/admin/skills',201,tm,{'skill_name':prefix+' skill','category':'Testing'})['skill_id']
    skill_ids.append(sid)
    call('PATCH',f'/api/admin/skills/{sid}',token=tm,data={'skill_name':prefix+' renamed','category':'Testing'})
    call('DELETE',f'/api/admin/skills/{sid}',token=tm,data={})
    call('GET','/api/admin/stats',token=tm)
    registered=call('POST','/api/register',201,data={'email':prefix+'new@example.com','username':prefix+'new','full_name':'Temporary Pending User','password':'TemporaryPass123!'})
    uids.append(registered['user_id'])
    call('POST','/api/login',401,data={'identifier':prefix+'new','password':'TemporaryPass123!'})
    call('DELETE','/api/me',403,to,{'password':'badpassword'})
    call('DELETE','/api/me',token=to,data={'password':'SkillsDemo2026!'})
    call('GET','/api/me/profile',401,to)
    Path('/results').mkdir(exist_ok=True)
    Path('/results/workflow_evidence.json').write_text(json.dumps(evidence,indent=2,default=str))
    print('PASS:',len(evidence),'recorded HTTP checks; login, authorization, CRUD, exchange, consent, review, moderation and rollback boundaries.')
finally:
    connection.rollback()
    if 'original_setting' in globals():
        cursor.execute("UPDATE SystemSetting SET setting_value=%s,updated_by_id=%s,updated_at=%s WHERE setting_key='rating_weight'", tuple(original_setting.values()))
        connection.commit()
    if uids:
        # Cleanup only records belonging to the temporary test users.
        marks=','.join(['%s']*len(uids))
        cursor.execute('DELETE FROM Review WHERE reviewer_id IN ('+marks+') OR reviewed_user_id IN ('+marks+')',tuple(uids)*2)
        cursor.execute('DELETE FROM ExchangeConsent WHERE user_id IN ('+marks+')',tuple(uids))
        cursor.execute('DELETE FROM Report WHERE reporter_id IN ('+marks+') OR reported_user_id IN ('+marks+')',tuple(uids)*2)
        cursor.execute('DELETE FROM ExchangeRequest WHERE requester_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id IN ('+marks+')) OR recipient_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id IN ('+marks+'))',tuple(uids)*2)
        cursor.execute('DELETE FROM Message WHERE conversation_id IN (SELECT conversation_id FROM Conversation WHERE user_low_id IN ('+marks+') OR user_high_id IN ('+marks+'))',tuple(uids)*2)
        cursor.execute('DELETE FROM Conversation WHERE user_low_id IN ('+marks+') OR user_high_id IN ('+marks+')',tuple(uids)*2)
        cursor.execute('DELETE FROM UserSkill WHERE user_id IN ('+marks+')',tuple(uids))
        cursor.execute('DELETE FROM AuthToken WHERE user_id IN ('+marks+')',tuple(uids))
        cursor.execute('DELETE FROM `User` WHERE user_id IN ('+marks+')',tuple(uids))
        for sid in skill_ids:
            cursor.execute('DELETE FROM Skill WHERE skill_id=%s',(sid,))
        connection.commit()
    cursor.execute('SELECT COUNT(*) AS n FROM `User`')
    assert cursor.fetchone()['n']==original_users
    cursor.close()
    connection.close()
    print('Temporary integration records removed; demo user count preserved.')
