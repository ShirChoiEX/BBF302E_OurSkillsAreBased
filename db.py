"""Direct MySQL connection; no ORM."""
import os
import mysql.connector


def connect():
    return mysql.connector.connect(
        host=os.getenv('DB_HOST', '127.0.0.1'),
        port=int(os.getenv('DB_PORT', '3307')),
        user=os.getenv('DB_USER', 'skills_app'),
        password=os.environ['DB_PASSWORD'],
        database=os.getenv('DB_NAME', 'skills_exchange'),
        autocommit=False,
        time_zone='+00:00',
    )
