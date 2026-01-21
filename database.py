import sqlite3

DB_NAME = 'seen_jobs.db'

def init_db():
    """Initializes the database and creates the jobs table."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY)')
    conn.commit()
    conn.close()

def is_new_job(job_id):
    """Checks the database to see if the job ID is unique."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('SELECT 1 FROM jobs WHERE id = ?', (job_id,))
    res = cursor.fetchone() is None
    conn.close()
    return res

def mark_seen(job_id):
    """Saves the job ID to the database."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute('INSERT INTO jobs (id) VALUES (?)', (job_id,))
        conn.commit()
    except sqlite3.IntegrityError:
        pass
    finally:
        conn.close()