import os, re, sys, json, time, hashlib, secrets, threading, socket
from functools import wraps
from datetime import datetime, date
from flask import Flask, request, jsonify, send_from_directory

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get('DATABASE_URL', '')

app = Flask(__name__, static_folder='assets')

class _ProxyFix:
    def __init__(self, app):
        self.app = app
    def __call__(self, environ, start_response):
        if 'HTTP_X_FORWARDED_FOR' in environ:
            environ['REMOTE_ADDR'] = environ['HTTP_X_FORWARDED_FOR'].split(',')[0].strip()
        if 'HTTP_X_FORWARDED_PROTO' in environ:
            environ['wsgi.url_scheme'] = environ['HTTP_X_FORWARDED_PROTO']
        return self.app(environ, start_response)

app.wsgi_app = _ProxyFix(app.wsgi_app)

_db_lock = threading.Lock()
_session_token = None
_MASTER_USER = os.environ.get('MASTER_USER', 'lordceuron@gmail.com')
_MASTER_PASS = os.environ.get('MASTER_PASS', 'Novavida@2')
_is_pg = DATABASE_URL.startswith('postgres')

if _is_pg:
    import pg8000
    import pg8000.native
else:
    import sqlite3
    APP_DIR = os.path.join(BASE_DIR, 'data')
    DB_PATH = os.path.join(APP_DIR, 'financeiro.db')
    os.makedirs(APP_DIR, exist_ok=True)

DEFAULT_CATS = {
    'receita': ['Salário', 'Freela', 'Investimentos', 'Vendas', 'Serviço', 'Troca de Tela', 'Outros'],
    'despesa': ['Moradia', 'Alimentação', 'Transporte', 'Uber', 'Saúde', 'Lazer', 'Educação', 'Assinaturas', 'Compras', 'Outros']
}

_pg_conn_obj = None
def _pg_conn():
    global _pg_conn_obj
    if _pg_conn_obj is None:
        _pg_conn_obj = pg8000.native.Connection.from_url(DATABASE_URL)
    return _pg_conn_obj

def connect():
    if _is_pg:
        conn = _pg_conn()
        return conn
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def _map_sql(sql):
    if not _is_pg: return sql
    sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY')
    sql = sql.replace('INTEGER PRIMARY KEY', 'SERIAL PRIMARY KEY')
    sql = sql.replace(' TEXT', ' VARCHAR')
    sql = sql.replace(' REAL', ' DOUBLE PRECISION')
    sql = sql.replace(' DEFAULT 0', ' DEFAULT 0')
    if 'CREATE TABLE' in sql and 'IF NOT EXISTS' not in sql:
        sql = sql.replace('CREATE TABLE', 'CREATE TABLE IF NOT EXISTS')
    return sql

def execute(sql, params=()):
    sql = _map_sql(sql)
    with _db_lock:
        if _is_pg:
            conn = connect()
            try:
                conn.run(sql, *params) if params else conn.run(sql)
            except: pass
            conn.commit()
            r = conn.run('SELECT LASTVAL()')
            return r[0][0] if r else 0
        else:
            conn = connect(); cur = conn.cursor()
            cur.execute(sql, params); conn.commit(); last = cur.lastrowid; conn.close(); return last

def query(sql, params=()):
    sql = _map_sql(sql)
    with _db_lock:
        if _is_pg:
            conn = connect()
            try:
                r = conn.run(sql, *params) if params else conn.run(sql)
            except: return []
            if not r: return []
            desc = [d[0] for d in conn.columns]
            return [dict(zip(desc, row)) for row in r]
        else:
            conn = connect(); cur = conn.cursor()
            cur.execute(sql, params)
            rows = [dict(r) for r in cur.fetchall()]; conn.close(); return rows

def one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None

def hash_pass(p, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac('sha256', p.encode(), salt.encode(), 150000).hex()
    return h, salt

def init_db():
    sqls = [
        '''CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, password_hash TEXT, salt TEXT, level TEXT DEFAULT 'user')''',
        '''CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT)''',
        '''CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, description TEXT, type TEXT, category TEXT, valor REAL, date TEXT, created_at TEXT)''',
        '''CREATE TABLE IF NOT EXISTS fixed_expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, description TEXT, category TEXT, dia INTEGER, valor REAL, status TEXT, dividaDesc TEXT, dividaTotal REAL, totalParcelas INTEGER DEFAULT 0, parcelasPagas INTEGER DEFAULT 0)''',
        '''CREATE TABLE IF NOT EXISTS receivables (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, description TEXT, de TEXT, tipo TEXT, valor REAL, dataPrevista TEXT, status TEXT, dataRecebimento TEXT, obs TEXT)''',
    ]
    for s in sqls:
        try: execute(s)
        except: pass
    if not one('SELECT id FROM users LIMIT 1'):
        h, salt = hash_pass(_MASTER_PASS)
        execute('INSERT INTO users(username,password_hash,salt,level) VALUES(?,?,?,?)', (_MASTER_USER, h, salt, 'master'))

def verify_user(username, password):
    if username == _MASTER_USER and password == _MASTER_PASS:
        return True
    u = one('SELECT * FROM users WHERE username=?', (username,))
    if not u: return False
    h, _ = hash_pass(password, u['salt'])
    return secrets.compare_digest(h, u['password_hash'])

def get_level(username):
    if username == _MASTER_USER: return 'master'
    u = one('SELECT level FROM users WHERE username=?', (username,))
    return u['level'] if u else None

require_auth_hooks = {}

def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not _session_token:
            return jsonify({'ok': False, 'error': 'Não autenticado'}), 401
        token = request.headers.get('Authorization', '').replace('Bearer ', '')
        if token != _session_token:
            return jsonify({'ok': False, 'error': 'Não autenticado'}), 401
        current_user = require_auth_hooks.get('current_user')
        return f(*args, **kwargs)
    return wrapper

@app.after_request
def add_cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Allow-Headers'] = '*'
    resp.headers['Access-Control-Allow-Methods'] = '*'
    return resp

@app.route('/')
def index():
    return send_from_directory(os.path.join(BASE_DIR, 'assets'), 'index.html')

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json or {}
    u, p = data.get('username', ''), data.get('password', '')
    if verify_user(u, p):
        global _session_token
        _session_token = secrets.token_hex(32)
        require_auth_hooks['current_user'] = u
        return jsonify({'ok': True, 'token': _session_token, 'level': get_level(u), 'username': u})
    exist = one('SELECT username FROM users WHERE username=?', (u,)) or u == _MASTER_USER
    if not exist:
        return jsonify({'ok': False, 'error': 'Usuário não encontrado'}), 401
    return jsonify({'ok': False, 'error': 'Senha inválida'}), 401

@app.route('/api/register', methods=['POST'])
def api_register():
    data = request.json or {}
    u, p = data.get('username', '').strip(), data.get('password', '')
    if not u or not p: return jsonify({'ok': False, 'error': 'Preencha usuário e senha'}), 400
    if len(p) < 6: return jsonify({'ok': False, 'error': 'Mínimo 6 caracteres'}), 400
    if not re.search(r'[A-Z]', p): return jsonify({'ok': False, 'error': 'Deve ter uma letra MAIÚSCULA'}), 400
    if not re.search(r'[a-z]', p): return jsonify({'ok': False, 'error': 'Deve ter uma letra minúscula'}), 400
    if not re.search(r'[0-9!@#$%^&*()_+\-=\[\]{};\':"\\|,.<>\/?]', p): return jsonify({'ok': False, 'error': 'Deve ter um número ou caractere especial'}), 400
    if u == _MASTER_USER: return jsonify({'ok': False, 'error': 'Usuário mestre não pode ser recadastrado'}), 400
    if one('SELECT id FROM users WHERE username=?', (u,)): return jsonify({'ok': False, 'error': 'Usuário já existe'}), 400
    h, salt = hash_pass(p)
    execute('INSERT INTO users(username,password_hash,salt,level) VALUES(?,?,?,?)', (u, h, salt, 'user'))
    return jsonify({'ok': True})

init_db()

@app.route('/api/data')
@require_auth
def api_data():
    cu = require_auth_hooks.get('current_user', '')
    level = get_level(cu)
    if level == 'master':
        return jsonify({'transactions': query('SELECT * FROM transactions ORDER BY date DESC, id DESC'), 'gastosFixos': query('SELECT * FROM fixed_expenses ORDER BY dia ASC, id DESC'), 'aReceber': query('SELECT * FROM receivables ORDER BY dataPrevista ASC, id DESC'), 'categories': DEFAULT_CATS, 'config': {'level': level, 'username': cu}})
    return jsonify({'transactions': query('SELECT * FROM transactions WHERE username=? ORDER BY date DESC, id DESC', (cu,)), 'gastosFixos': query('SELECT * FROM fixed_expenses WHERE username=? ORDER BY dia ASC, id DESC', (cu,)), 'aReceber': query('SELECT * FROM receivables WHERE username=? ORDER BY dataPrevista ASC, id DESC', (cu,)), 'categories': DEFAULT_CATS, 'config': {'level': level, 'username': cu}})

@app.route('/api/transactions', methods=['POST'])
@require_auth
def api_add_tx():
    d = request.json or {}
    cu = require_auth_hooks.get('current_user', '')
    if not d.get('description') or not d.get('type') or float(d.get('valor') or 0) <= 0:
        return jsonify({'ok': False, 'error': 'Dados inválidos'}), 400
    execute('INSERT INTO transactions(username,description,type,category,valor,date,created_at) VALUES(?,?,?,?,?,?,?)',
        cu, d['description'], d['type'], d['category'], float(d['valor']), d.get('date', date.today().isoformat()), datetime.now().isoformat(timespec='seconds'))
    return jsonify({'ok': True})

@app.route('/api/transactions/<int:item_id>', methods=['PUT', 'DELETE'])
@require_auth
def api_tx_item(item_id):
    cu = require_auth_hooks.get('current_user', '')
    level = get_level(cu)
    cond = '' if level == 'master' else ' AND username=?'
    params = () if level == 'master' else (cu,)
    if request.method == 'DELETE':
        execute(f'DELETE FROM transactions WHERE id=?{cond}', (item_id,) + params)
        return jsonify({'ok': True})
    d = request.json or {}
    execute(f'UPDATE transactions SET description=?,type=?,category=?,valor=?,date=? WHERE id=?{cond}',
        d.get('description'), d.get('type'), d.get('category'), float(d.get('valor') or 0), d.get('date'), item_id) + params
    return jsonify({'ok': True})

@app.route('/api/fixos', methods=['POST'])
@require_auth
def api_add_fixo():
    d = request.json or {}
    cu = require_auth_hooks.get('current_user', '')
    execute('INSERT INTO fixed_expenses(username,description,category,dia,valor,status,dividaDesc,dividaTotal,totalParcelas,parcelasPagas) VALUES(?,?,?,?,?,?,?,?,?,?)',
        cu, d.get('description'), d.get('category'), int(d.get('dia') or 1), float(d.get('valor') or 0), d.get('status', 'pendente'), d.get('dividaDesc', ''), float(d.get('dividaTotal') or 0), int(d.get('totalParcelas') or 0), int(d.get('parcelasPagas') or 0))
    return jsonify({'ok': True})

@app.route('/api/fixos/<int:item_id>', methods=['PUT', 'DELETE'])
@require_auth
def api_fixo_item(item_id):
    cu = require_auth_hooks.get('current_user', '')
    level = get_level(cu)
    cond = '' if level == 'master' else ' AND username=?'
    params = () if level == 'master' else (cu,)
    if request.method == 'DELETE':
        execute(f'DELETE FROM fixed_expenses WHERE id=?{cond}', (item_id,) + params)
        return jsonify({'ok': True})
    d = request.json or {}
    execute(f'UPDATE fixed_expenses SET description=?,category=?,dia=?,valor=?,status=?,dividaDesc=?,dividaTotal=?,totalParcelas=?,parcelasPagas=? WHERE id=?{cond}',
        d.get('description'), d.get('category'), int(d.get('dia') or 1), float(d.get('valor') or 0), d.get('status', 'pendente'), d.get('dividaDesc', ''), float(d.get('dividaTotal') or 0), int(d.get('totalParcelas') or 0), int(d.get('parcelasPagas') or 0), item_id)
    return jsonify({'ok': True})

@app.route('/api/receber', methods=['POST'])
@require_auth
def api_add_receber():
    d = request.json or {}
    cu = require_auth_hooks.get('current_user', '')
    execute('INSERT INTO receivables(username,description,de,tipo,valor,dataPrevista,status,dataRecebimento,obs) VALUES(?,?,?,?,?,?,?,?,?)',
        cu, d.get('description'), d.get('de'), d.get('tipo'), float(d.get('valor') or 0), d.get('dataPrevista'), d.get('status', 'pendente'), d.get('dataRecebimento', ''), d.get('obs', ''))
    return jsonify({'ok': True})

@app.route('/api/receber/<int:item_id>', methods=['PUT', 'DELETE'])
@require_auth
def api_receber_item(item_id):
    cu = require_auth_hooks.get('current_user', '')
    level = get_level(cu)
    cond = '' if level == 'master' else ' AND username=?'
    params = () if level == 'master' else (cu,)
    if request.method == 'DELETE':
        execute(f'DELETE FROM receivables WHERE id=?{cond}', (item_id,) + params)
        return jsonify({'ok': True})
    d = request.json or {}
    execute(f'UPDATE receivables SET description=?,de=?,tipo=?,valor=?,dataPrevista=?,status=?,dataRecebimento=?,obs=? WHERE id=?{cond}',
        d.get('description'), d.get('de'), d.get('tipo'), float(d.get('valor') or 0), d.get('dataPrevista'), d.get('status', 'pendente'), d.get('dataRecebimento', ''), d.get('obs', ''), item_id)
    return jsonify({'ok': True})

@app.route('/api/config/password', methods=['POST'])
@require_auth
def api_password():
    d = request.json or {}
    cu = require_auth_hooks.get('current_user', '')
    if cu == _MASTER_USER: return jsonify({'ok': False, 'error': 'Senha do mestre é fixa'}), 400
    p = d.get('password', '')
    if len(p) < 6: return jsonify({'ok': False, 'error': 'Mínimo 6 caracteres'}), 400
    if not re.search(r'[A-Z]', p): return jsonify({'ok': False, 'error': 'Deve ter MAIÚSCULA'}), 400
    if not re.search(r'[a-z]', p): return jsonify({'ok': False, 'error': 'Deve ter minúscula'}), 400
    if not re.search(r'[0-9!@#$%^&*()_+\-=\[\]{};\':"\\|,.<>\/?]', p): return jsonify({'ok': False, 'error': 'Deve ter número ou especial'}), 400
    h, salt = hash_pass(p)
    execute('UPDATE users SET password_hash=?, salt=? WHERE username=?', (h, salt, cu))
    return jsonify({'ok': True})

@app.route('/api/config/username', methods=['POST'])
@require_auth
def api_username():
    d = request.json or {}
    cu = require_auth_hooks.get('current_user', '')
    if cu == _MASTER_USER: return jsonify({'ok': False, 'error': 'Mestre não pode alterar nome'}), 400
    novo = d.get('username', '').strip()
    if not novo: return jsonify({'ok': False, 'error': 'Digite um nome'}), 400
    if one('SELECT id FROM users WHERE username=?', (novo,)): return jsonify({'ok': False, 'error': 'Nome já existe'}), 400
    execute('UPDATE users SET username=? WHERE username=?', (novo, cu))
    return jsonify({'ok': True, 'username': novo})

@app.route('/api/users', methods=['GET', 'POST'])
@require_auth
def api_users():
    cu = require_auth_hooks.get('current_user', '')
    if get_level(cu) != 'master': return jsonify({'ok': False, 'error': 'Apenas mestre'}), 403
    if request.method == 'GET':
        users = [{'username': r['username'], 'level': r['level']} for r in query('SELECT username, level FROM users ORDER BY id')]
        return jsonify({'users': users})
    d = request.json or {}
    u, p = d.get('username', '').strip(), d.get('password', '')
    if not u or not p: return jsonify({'ok': False, 'error': 'Preencha'}), 400
    if len(p) < 6 or not re.search(r'[A-Z]', p) or not re.search(r'[a-z]', p) or not re.search(r'[0-9!@#$%^&*()_+\-=\[\]{};\':"\\|,.<>\/?]', p):
        return jsonify({'ok': False, 'error': 'Senha: 6+ carac, 1 maiúsc, 1 minúsc, 1 número'}), 400
    if one('SELECT id FROM users WHERE username=?', (u,)): return jsonify({'ok': False, 'error': 'Usuário já existe'}), 400
    h, salt = hash_pass(p)
    execute('INSERT INTO users(username,password_hash,salt,level) VALUES(?,?,?,?)', (u, h, salt, 'user'))
    return jsonify({'ok': True})

@app.route('/api/users/<path:username>', methods=['DELETE'])
@require_auth
def api_delete_user(username):
    if get_level(require_auth_hooks.get('current_user', '')) != 'master': return jsonify({'ok': False, 'error': 'Apenas mestre'}), 403
    if username == _MASTER_USER: return jsonify({'ok': False, 'error': 'Mestre não pode ser removido'}), 400
    execute('DELETE FROM users WHERE username=?', (username,))
    execute('DELETE FROM transactions WHERE username=?', (username,))
    execute('DELETE FROM fixed_expenses WHERE username=?', (username,))
    execute('DELETE FROM receivables WHERE username=?', (username,))
    return jsonify({'ok': True})

@app.route('/api/users/<path:username>/password', methods=['POST'])
@require_auth
def api_user_password(username):
    if get_level(require_auth_hooks.get('current_user', '')) != 'master': return jsonify({'ok': False, 'error': 'Apenas mestre'}), 403
    p = (request.json or {}).get('password', '')
    if len(p) < 6 or not re.search(r'[A-Z]', p) or not re.search(r'[a-z]', p) or not re.search(r'[0-9!@#$%^&*()_+\-=\[\]{};\':"\\|,.<>\/?]', p):
        return jsonify({'ok': False, 'error': 'Senha: 6+ carac, 1 maiúsc, 1 minúsc, 1 número'}), 400
    h, salt = hash_pass(p)
    execute('UPDATE users SET password_hash=?, salt=? WHERE username=?', (h, salt, username))
    return jsonify({'ok': True})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8765))
    print(f'Servidor rodando em http://0.0.0.0:{port}')
    app.run(host='0.0.0.0', port=port, debug=False)
