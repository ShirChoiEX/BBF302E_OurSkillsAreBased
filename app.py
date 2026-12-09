"""Skill catalog demo and protected messaging routes."""
from flask import Flask, jsonify, render_template_string, request
from mysql.connector import Error
from db import connect
from db import close_db
from messaging import messaging

app=Flask(__name__)
app.teardown_appcontext(close_db)
app.register_blueprint(messaging)


def query(sql, parameters=()):
    connection=connect()
    try:
        cursor=connection.cursor(dictionary=True)
        cursor.execute(sql,parameters)
        rows=cursor.fetchall()
        cursor.close()
        return rows
    finally:
        connection.close()


@app.errorhandler(Error)
def database_error(error):
    app.logger.error('Database operation failed: %s',error)
    return jsonify(error='Database unavailable; check server and connection settings.'),503


@app.get('/health')
def health():
    return jsonify(query('SELECT DATABASE() AS database_name, COUNT(*) AS user_count FROM `User`')[0])


@app.get('/api/skills')
def skills():
    search=request.args.get('q','').strip()
    # Parameters keep user input separate from SQL.
    return jsonify(query('''
        SELECT s.skill_id,s.skill_name,s.category,COUNT(us.user_skill_id) AS offer_count
        FROM Skill s
        LEFT JOIN (UserSkill us INNER JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
            ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE AND s.skill_name LIKE %s
        GROUP BY s.skill_id,s.skill_name,s.category ORDER BY s.skill_name
    ''',('%'+search+'%',)))


@app.get('/')
def index():
    rows=query('''SELECT s.skill_name,s.category,COUNT(us.user_skill_id) AS offers
        FROM Skill s
        LEFT JOIN (UserSkill us INNER JOIN `User` u ON u.user_id=us.user_id AND u.status='ACTIVE')
            ON us.skill_id=s.skill_id AND us.skill_type='OFFER' AND us.is_active=TRUE
        WHERE s.is_active=TRUE GROUP BY s.skill_id,s.skill_name,s.category
        ORDER BY s.skill_name''')
    return render_template_string('''<!doctype html><html lang="en"><meta charset="utf-8">
        <title>Our Skills Are Based</title><body>
        <h1>Skill Exchange Platform</h1><p>MySQL + Flask milestone demo</p>
        <p><a href="/health">Database connection check</a> |
        <a href="/api/skills">Skills JSON query</a></p>
        <table><thead><tr><th>Skill</th><th>Category</th><th>Active offers</th></tr></thead>
        <tbody>{% for row in rows %}<tr><td>{{ row.skill_name }}</td>
        <td>{{ row.category }}</td><td>{{ row.offers }}</td></tr>{% endfor %}</tbody></table>
        </body></html>''',rows=rows)


if __name__=='__main__':
    app.run(host='127.0.0.1',port=5001,debug=False)
