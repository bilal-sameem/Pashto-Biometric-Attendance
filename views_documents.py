"""Official letters / inquiries / leave that make an employee present for a date range."""
from flask import (current_app, flash, redirect, render_template, request, send_from_directory,
                   session, url_for, abort)

import calendar_af
import documents
from web_utils import database, login_required


def register(app):
    @app.route('/documents', methods=['GET', 'POST'])
    @login_required
    def documents_page():
        if request.method == 'POST':
            try:
                with database() as conn:
                    documents.create_document(
                        conn, request.form, request.files.get('document_file'),
                        session.get('username', ''), approve_now=request.form.get('approve_now') == '1',
                        upload_dir=current_app.config['UPLOAD_DIR'])
                flash('سند ثبت شو.', 'success')
                return redirect(url_for('documents_page'))
            except documents.DocumentError as exc:
                flash(str(exc), 'error')
        status = request.args.get('status', '')
        with database() as conn:
            employees = conn.execute(
                'SELECT user_id, name FROM employees WHERE active = 1 ORDER BY name COLLATE NOCASE').fetchall()
            rows = documents.list_documents(conn, status or None)
        today = calendar_af.today()
        return render_template('documents.html', documents=rows, employees=employees, status=status,
                               today_af=today, form=request.form)

    @app.get('/documents/<int:document_id>/file')
    @login_required
    def document_file(document_id):
        with database() as conn:
            row = conn.execute('SELECT file_name, stored_name FROM attendance_documents WHERE id=?',
                               (document_id,)).fetchone()
        if row is None:
            abort(404)
        response = send_from_directory(current_app.config['UPLOAD_DIR'], row['stored_name'],
                                       download_name=row['file_name'])
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.post('/documents/<int:document_id>/decision')
    @login_required
    def document_decision(document_id):
        try:
            with database() as conn:
                documents.set_decision(conn, document_id, request.form.get('decision'),
                                       session.get('username', ''))
            flash('د سند پرېکړه خوندي شوه.', 'success')
        except documents.DocumentError as exc:
            flash(str(exc), 'error')
        return redirect(url_for('documents_page', status=request.form.get('back_status', '')))
