"""Direct MySQL connection; no ORM."""
import os
import mysql.connector
from flask import g


def connect():
    options = dict(
        host=os.getenv('DB_HOST', '127.0.0.1'),
        port=int(os.getenv('DB_PORT', '3307')),
        user=os.getenv('DB_USER', 'skills_app'),
        password=os.environ['DB_PASSWORD'],
        database=os.getenv('DB_NAME', 'skills_exchange'),
        autocommit=False,
        time_zone='+00:00',
    )
    if os.getenv('DB_SOCKET'):
        options['unix_socket'] = os.environ['DB_SOCKET']
    return mysql.connector.connect(**options)


def get_db():
    if 'db' not in g:
        g.db = connect()
    return g.db


def query(sql, parameters=(), one=False):
    cursor = get_db().cursor(dictionary=True)
    try:
        cursor.execute(sql, parameters)
        return cursor.fetchone() if one else cursor.fetchall()
    finally:
        cursor.close()


def execute(sql, parameters=()):
    cursor = get_db().cursor()
    try:
        cursor.execute(sql, parameters)
        return cursor.lastrowid, cursor.rowcount
    finally:
        cursor.close()


def close_db(error=None):
    connection = g.pop('db', None)
    if connection is not None:
        connection.rollback()
        connection.close()
