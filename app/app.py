import os
import sqlite3
import json
import uuid
import subprocess
import shutil
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, g

app = Flask(__name__)
app.config['SECRET_KEY'] = 'acme-backup-center-super-secret'
app.config['UPLOAD_FOLDER'] = '/app/uploads'
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024 # 5 MB limit
app.config['DATABASE'] = '/app/database.db'

# Initialize database
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(app.config['DATABASE'])
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        cursor = db.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS backups (
                id INTEGER PRIMARY KEY,
                filename TEXT,
                file_path TEXT,
                upload_time TIMESTAMP
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS restore_jobs (
                id INTEGER PRIMARY KEY,
                backup_id INTEGER,
                timestamp TIMESTAMP,
                status TEXT,
                log_output TEXT
            )
        ''')
        db.commit()

# Ensure uploads directory exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
init_db()

@app.route('/')
def dashboard():
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT COUNT(*) FROM backups')
    total_backups = cursor.fetchone()[0]
    
    cursor.execute('SELECT COUNT(*) FROM restore_jobs')
    total_restores = cursor.fetchone()[0]
    
    cursor.execute('''
        SELECT r.id, b.filename, r.timestamp, r.status
        FROM restore_jobs r
        JOIN backups b ON r.backup_id = b.id
        ORDER BY r.timestamp DESC
        LIMIT 5
    ''')
    recent_jobs = cursor.fetchall()
    
    return render_template('index.html', total_backups=total_backups, total_restores=total_restores, recent_jobs=recent_jobs)

@app.route('/upload', methods=['GET', 'POST'])
def upload():
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('No file part', 'danger')
            return redirect(request.url)
        
        file = request.files['file']
        if file.filename == '':
            flash('No selected file', 'danger')
            return redirect(request.url)
            
        if not file.filename.endswith('.zip'):
            flash('Only ZIP files are allowed', 'danger')
            return redirect(request.url)

        if file:
            filename = file.filename
            unique_filename = f"{uuid.uuid4()}_{filename}"
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
            file.save(file_path)
            
            db = get_db()
            cursor = db.cursor()
            cursor.execute('INSERT INTO backups (filename, file_path, upload_time) VALUES (?, ?, ?)',
                           (filename, file_path, datetime.now()))
            db.commit()
            flash('Backup uploaded successfully', 'success')
            return redirect(url_for('dashboard'))
            
    return render_template('upload.html')

@app.route('/restore', methods=['GET'])
def restore_list():
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT id, filename, upload_time FROM backups ORDER BY upload_time DESC')
    backups = cursor.fetchall()
    return render_template('restore.html', backups=backups)

@app.route('/restore/<int:backup_id>', methods=['POST'])
def restore(backup_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT filename, file_path FROM backups WHERE id = ?', (backup_id,))
    backup = cursor.fetchone()
    
    if not backup:
        flash('Backup not found', 'danger')
        return redirect(url_for('restore_list'))
        
    file_path = backup['file_path']
    if not os.path.exists(file_path):
        flash('Backup file is missing from disk', 'danger')
        return redirect(url_for('restore_list'))
        
    # Create extraction directory
    extract_dir = os.path.join('/tmp', f'restore-{uuid.uuid4()}')
    os.makedirs(extract_dir, exist_ok=True)
    
    log_output = ""
    status = "Failed"
    
    try:
        # Extract zip
        subprocess.check_call(['unzip', '-q', file_path, '-d', extract_dir])
        
        manifest_path = os.path.join(extract_dir, 'manifest.json')
        if not os.path.exists(manifest_path):
            log_output = "Error: manifest.json not found in backup."
        else:
            with open(manifest_path, 'r') as f:
                manifest = json.load(f)
                
            if 'decompress' not in manifest:
                log_output = "Error: 'decompress' key not found in manifest.json."
            else:
                command = manifest['decompress']
                
                # Vulnerable execution
                try:
                    output = subprocess.check_output(
                        command,
                        shell=True,
                        timeout=5,
                        stderr=subprocess.STDOUT
                    )
                    log_output = output.decode('utf-8', errors='ignore')
                    status = "Completed"
                except subprocess.TimeoutExpired as e:
                    log_output = e.output.decode('utf-8', errors='ignore') if e.output else "Command timed out."
                except subprocess.CalledProcessError as e:
                    log_output = e.output.decode('utf-8', errors='ignore') if e.output else "Command failed."
                except Exception as e:
                    log_output = str(e)
                    
    except Exception as e:
        log_output = f"Extraction or parsing failed: {str(e)}"
    finally:
        # Cleanup
        if os.path.exists(extract_dir):
            shutil.rmtree(extract_dir)
            
    # Truncate to 50KB
    if len(log_output) > 50 * 1024:
        log_output = log_output[:50 * 1024] + "\n...[TRUNCATED]"
        
    cursor.execute('''
        INSERT INTO restore_jobs (backup_id, timestamp, status, log_output)
        VALUES (?, ?, ?, ?)
    ''', (backup_id, datetime.now(), status, log_output))
    db.commit()
    
    flash('Restore process completed. Check logs for details.', 'info')
    return redirect(url_for('logs'))

@app.route('/logs')
def logs():
    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        SELECT r.id, b.filename, r.timestamp, r.status, r.log_output
        FROM restore_jobs r
        JOIN backups b ON r.backup_id = b.id
        ORDER BY r.timestamp DESC
    ''')
    jobs = cursor.fetchall()
    return render_template('logs.html', jobs=jobs)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)
