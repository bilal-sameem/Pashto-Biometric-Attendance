"""Official letters / inquiries / leave that excuse an employee's absence.

An APPROVED document makes the employee 'present by document' on every date in its range
(see reporting.evaluate_day). Pending or rejected documents have no effect.
"""
import uuid
from datetime import date

import calendar_af
import config
from reporting import DOC_CATEGORIES

ALLOWED_EXTENSIONS = {'.pdf': b'%PDF', '.jpg': b'\xff\xd8\xff', '.jpeg': b'\xff\xd8\xff',
                      '.png': b'\x89PNG\r\n\x1a\n'}
MAX_RANGE_DAYS = 366
STATUS_LABELS = {'pending': 'د پرېکړې په انتظار', 'approved': 'تایید شوی', 'rejected': 'رد شوی'}


class DocumentError(ValueError):
    """Message is meant to be shown to the user (Pashto)."""


def solar_date_from_form(form, prefix):
    try:
        return calendar_af.to_gregorian(form.get(f'{prefix}_year'), form.get(f'{prefix}_month'),
                                        form.get(f'{prefix}_day'))
    except (TypeError, ValueError):
        raise DocumentError('نېټه سمه نه ده.') from None


def validate_range(start_iso, end_iso):
    start, end = date.fromisoformat(start_iso), date.fromisoformat(end_iso)
    if end < start:
        raise DocumentError('د پای نېټه باید د پیل نېټې وروسته وي.')
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise DocumentError('د سند موده د یو کال څخه زیاته نه شي کېدای.')


def check_upload(file_storage):
    """Return (extension, bytes). Checks size, extension and the file's real signature."""
    if file_storage is None or not file_storage.filename:
        raise DocumentError('د سند فایل وټاکئ.')
    name = file_storage.filename
    ext = ('.' + name.rsplit('.', 1)[-1].lower()) if '.' in name else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentError('یوازې PDF، JPG یا PNG فایل منل کېږي.')
    data = file_storage.read(config.MAX_UPLOAD_BYTES + 1)
    if not data:
        raise DocumentError('فایل خالي دی.')
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise DocumentError('فایل تر ۱۰ MB لوی دی.')
    if not data.startswith(ALLOWED_EXTENSIONS[ext]):
        raise DocumentError('د فایل منځپانګه د هغه له ډول سره سمه نه ده.')
    return ext, data


def create_document(conn, form, file_storage, created_by, approve_now, upload_dir=None):
    """Validate and store a document. Returns its id. Raises DocumentError."""
    user_id = (form.get('user_id') or '').strip()
    if not conn.execute('SELECT 1 FROM employees WHERE user_id = ?', (user_id,)).fetchone():
        raise DocumentError('کارکوونکی وټاکئ.')
    category = form.get('category')
    if category not in DOC_CATEGORIES:
        raise DocumentError('د سند ډول وټاکئ.')
    start_iso = solar_date_from_form(form, 'start')
    end_iso = solar_date_from_form(form, 'end')
    validate_range(start_iso, end_iso)
    ext, data = check_upload(file_storage)
    description = (form.get('description') or '').strip()[:1000]
    number = (form.get('document_number') or '').strip()[:100]

    upload_dir = upload_dir or config.UPLOAD_DIR
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f'{uuid.uuid4().hex}{ext}'          # never trust the uploaded file name
    (upload_dir / stored_name).write_bytes(data)
    original = file_storage.filename.replace('\\', '/').rsplit('/', 1)[-1][:150]
    try:
        cursor = conn.execute('''INSERT INTO attendance_documents
            (user_id, category, document_number, start_date, end_date, description,
             file_name, stored_name, status, created_by, reviewed_by, reviewed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? = 'approved' THEN CURRENT_TIMESTAMP END)''',
            (user_id, category, number, start_iso, end_iso, description, original, stored_name,
             'approved' if approve_now else 'pending', created_by,
             created_by if approve_now else None, 'approved' if approve_now else 'pending'))
    except Exception:
        (upload_dir / stored_name).unlink(missing_ok=True)   # no orphan file if the insert fails
        raise
    return cursor.lastrowid


def set_decision(conn, document_id, decision, reviewer):
    if decision not in ('approved', 'rejected', 'pending'):
        raise DocumentError('پرېکړه سمه نه ده.')
    cursor = conn.execute('''UPDATE attendance_documents SET status = ?,
        reviewed_by = ?, reviewed_at = CASE WHEN ? = 'pending' THEN NULL ELSE CURRENT_TIMESTAMP END
        WHERE id = ?''', (decision, None if decision == 'pending' else reviewer, decision, document_id))
    if cursor.rowcount == 0:
        raise DocumentError('سند ونه موندل شو.')


def list_documents(conn, status=None, user_id=None):
    sql = '''SELECT d.*, e.name AS employee_name FROM attendance_documents d
             LEFT JOIN employees e ON e.user_id = d.user_id'''
    where, params = [], []
    if status in STATUS_LABELS:
        where.append('d.status = ?')
        params.append(status)
    if user_id:
        where.append('d.user_id = ?')
        params.append(user_id)
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    rows = conn.execute(sql + ' ORDER BY d.id DESC', params).fetchall()
    return [dict(r) | {'category_label': DOC_CATEGORIES.get(r['category'], r['category']),
                       'status_label': STATUS_LABELS.get(r['status'], r['status'])} for r in rows]
