import psycopg

from api.config import DB_CONFIG


def open_connection():
    return psycopg.connect(**DB_CONFIG)