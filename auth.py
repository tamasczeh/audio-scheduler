from functools import wraps
from flask import session, redirect, url_for, request, jsonify
import hashlib
import os

# File to store credentials
CREDENTIALS_FILE = 'credentials.json'

def hash_password(password):
    """Hash password with salt"""
    salt = os.urandom(32)
    key = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt,
        100000
    )
    return salt + key

def verify_password(stored_password, provided_password):
    """Verify password against stored hash"""
    salt = stored_password[:32]
    key = stored_password[32:]
    new_key = hashlib.pbkdf2_hmac(
        'sha256',
        provided_password.encode('utf-8'),
        salt,
        100000
    )
    return key == new_key

ROLES = ('admin', 'operator')


def ensure_users():
    """Make sure at least one administrator exists.

    The original program kept one login in credentials.json; the first time
    (or after restoring an old backup) that login becomes the first admin.
    Without it the default admin/admin is created. Needs an app context."""
    import json
    from models import db, User
    if User.query.count():
        return
    username, hashed = 'admin', None
    try:
        with open(CREDENTIALS_FILE, encoding='utf-8') as f:
            cred = json.load(f)
        # salt (32 bytes) + PBKDF2-SHA256 key (32 bytes); older install
        # scripts wrote a different format that can never match
        if len(bytes.fromhex(cred['password'])) != 64:
            raise ValueError('unknown password format')
        if str(cred.get('username', '')).strip():
            username, hashed = cred['username'].strip(), cred['password']
    except Exception:
        pass
    if hashed is None:
        hashed = hash_password('admin').hex()
    db.session.add(User(username=username, password_hash=hashed, role='admin'))
    db.session.commit()


def set_password(user, password):
    user.password_hash = hash_password(password).hex()


def check_credentials(username, password):
    """The User if the name and password are right, otherwise None."""
    from models import User
    try:
        user = User.query.filter_by(username=(username or '').strip()).first()
        if user and verify_password(bytes.fromhex(user.password_hash), password or ''):
            return user
    except Exception:
        pass
    return None


def login_required(f):
    """Decorator to require login for routes"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'logged_in' not in session:
            # Browser page loads get redirected to the login page; API calls
            # made from JavaScript (fetch) get a JSON 401 so the page can react.
            wants_html = request.method == 'GET' and (
                not request.accept_mimetypes or
                request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html')
            if wants_html:
                return redirect(url_for('login'))
            return jsonify({'success': False, 'error': 'Login required'}), 401
        return f(*args, **kwargs)
    return decorated_function