import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import Enum

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///storyboard.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'index'

# ---------- Models ----------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Board(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, default='')
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    owner = db.relationship('User', backref='owned_boards')
    cards = db.relationship('Card', backref='board', lazy='dynamic', order_by='Card.order')
    members = db.relationship('BoardUser', backref='board', lazy='dynamic')

class BoardUser(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    board_id = db.Column(db.Integer, db.ForeignKey('board.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    role = db.Column(db.String(20), default='editor')  # owner, editor, viewer
    user = db.relationship('User', backref='board_memberships')

class Card(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    board_id = db.Column(db.Integer, db.ForeignKey('board.id'), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    order = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default='not_started')  # not_started, in_progress, done
    character_arc = db.Column(db.String(100), default='')
    plot_type = db.Column(db.String(100), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    assigned_to = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    assignee = db.relationship('User', backref='assigned_cards')
    comments = db.relationship('Comment', backref='card', lazy='dynamic')

class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    card_id = db.Column(db.Integer, db.ForeignKey('card.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship('User', backref='comments')

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ---------- Helper ----------
def user_can_edit_board(board, user):
    if board.owner_id == user.id:
        return True
    membership = BoardUser.query.filter_by(board_id=board.id, user_id=user.id).first()
    return membership and membership.role in ('owner', 'editor')

def user_can_view_board(board, user):
    if board.owner_id == user.id:
        return True
    membership = BoardUser.query.filter_by(board_id=board.id, user_id=user.id).first()
    return membership is not None

# ---------- Routes ----------
@app.route('/')
def index():
    if current_user.is_authenticated:
        owned_boards = Board.query.filter_by(owner_id=current_user.id).all()
        member_boards = [bu.board for bu in BoardUser.query.filter_by(user_id=current_user.id).all()]
        # avoid duplicates
        all_boards = list(set(owned_boards + member_boards))
        return render_template('index.html', boards=all_boards)
    return render_template('index.html', boards=None)

@app.route('/login', methods=['POST'])
def login():
    username = request.form.get('username')
    password = request.form.get('password')
    user = User.query.filter_by(username=username).first()
    if user and user.check_password(password):
        login_user(user)
        flash('Logged in successfully.', 'success')
        return redirect(url_for('index'))
    flash('Invalid username or password.', 'danger')
    return redirect(url_for('index'))

@app.route('/register', methods=['POST'])
def register():
    username = request.form.get('username')
    email = request.form.get('email')
    password = request.form.get('password')
    if User.query.filter_by(username=username).first():
        flash('Username already taken.', 'danger')
        return redirect(url_for('index'))
    if User.query.filter_by(email=email).first():
        flash('Email already registered.', 'danger')
        return redirect(url_for('index'))
    user = User(username=username, email=email)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    login_user(user)
    flash('Registered and logged in.', 'success')
    return redirect(url_for('index'))

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/board/create', methods=['POST'])
@login_required
def create_board():
    name = request.form.get('name')
    description = request.form.get('description', '')
    if not name:
        flash('Board name is required.', 'danger')
        return redirect(url_for('index'))
    board = Board(name=name, description=description, owner_id=current_user.id)
    db.session.add(board)
    db.session.commit()
    # Add owner as member
    bm = BoardUser(board_id=board.id, user_id=current_user.id, role='owner')
    db.session.add(bm)
    db.session.commit()
    flash('Board created.', 'success')
    return redirect(url_for('view_board', board_id=board.id))

@app.route('/board/<int:board_id>')
@login_required
def view_board(board_id):
    board = Board.query.get_or_404(board_id)
    if not user_can_view_board(board, current_user):
        flash('You do not have access to this board.', 'danger')
        return redirect(url_for('index'))
    cards = Card.query.filter_by(board_id=board.id).order_by(Card.order).all()
    members = [bu.user for bu in BoardUser.query.filter_by(board_id=board.id).all()]
    return render_template('board.html', board=board, cards=cards, members=members, can_edit=user_can_edit_board(board, current_user))

@app.route('/board/<int:board_id>/add_user', methods=['POST'])
@login_required
def add_user_to_board(board_id):
    board = Board.query.get_or_404(board_id)
    if board.owner_id != current_user.id:
        flash('Only the board owner can add members.', 'danger')
        return redirect(url_for('view_board', board_id=board_id))
    username = request.form.get('username')
    user = User.query.filter_by(username=username).first()
    if not user:
        flash('User not found.', 'danger')
        return redirect(url_for('view_board', board_id=board_id))
    existing = BoardUser.query.filter_by(board_id=board.id, user_id=user.id).first()
    if existing:
        flash('User is already a member.', 'warning')
        return redirect(url_for('view_board', board_id=board_id))
    bm = BoardUser(board_id=board.id, user_id=user.id, role='editor')
    db.session.add(bm)
    db.session.commit()
    flash('User added to board.', 'success')
    return redirect(url_for('view_board', board_id=board_id))

@app.route('/board/<int:board_id>/card/add', methods=['POST'])
@login_required
def add_card(board_id):
    board = Board.query.get_or_404(board_id)
    if not user_can_edit_board(board, current_user):
        flash('You do not have permission to edit this board.', 'danger')
        return redirect(url_for('view_board', board_id=board_id))
    title = request.form.get('title')
    description = request.form.get('description', '')
    character_arc = request.form.get('character_arc', '')
    plot_type = request.form.get('plot_type', '')
    if not title:
        flash('Card title is required.', 'danger')
        return redirect(url_for('view_board', board_id=board_id))
    # Determine order: place at end
    max_order = db.session.query(db.func.max(Card.order)).filter_by(board_id=board.id).scalar()
    new_order = (max_order or 0) + 1
    card = Card(
        board_id=board.id,
        title=title,
        description=description,
        character_arc=character_arc,
        plot_type=plot_type,
        order=new_order,
        assigned_to=current_user.id
    )
    db.session.add(card)
    db.session.commit()
    flash('Card added.', 'success')
    return redirect(url_for('view_board', board_id=board_id))

@app.route('/card/<int:card_id>/edit', methods=['POST'])
@login_required
def edit_card(card_id):
    card = Card.query.get_or_404(card_id)
    board = card.board
    if not user_can_edit_board(board, current_user):
        flash('Permission denied.', 'danger')
        return redirect(url_for('view_board', board_id=board.id))
    card.title = request.form.get('title', card.title)
    card.description = request.form.get('description', card.description)
    card.character_arc = request.form.get('character_arc', card.character_arc)
    card.plot_type = request.form.get('plot_type', card.plot_type)
    card.status = request.form.get('status', card.status)
    db.session.commit()
    flash('Card updated.', 'success')
    return redirect(url_for('view_board', board_id=board.id))

@app.route('/card/<int:card_id>/delete', methods=['POST'])
@login_required
def delete_card(card_id):
    card = Card.query.get_or_404(card_id)
    board = card.board
    if not user_can_edit_board(board, current_user):
        flash('Permission denied.', 'danger')
        return redirect(url_for('view_board', board_id=board.id))
    db.session.delete(card)
    db.session.commit()
    flash('Card deleted.', 'success')
    return redirect(url_for('view_board', board_id=board.id))

@app.route('/card/<int:card_id>/toggle_status', methods=['POST'])
@login_required
def toggle_status(card_id):
    card = Card.query.get_or_404(card_id)
    board = card.board
    if not user_can_edit_board(board, current_user):
        return jsonify({'error': 'Permission denied'}), 403
    if card.status == 'done':
        card.status = 'not_started'
    elif card.status == 'in_progress':
        card.status = 'done'
    else:
        card.status = 'in_progress'
    db.session.commit()
    return jsonify({'status': card.status})

@app.route('/board/<int:board_id>/reorder', methods=['POST'])
@login_required
def reorder_cards(board_id):
    board = Board.query.get_or_404(board_id)
    if not user_can_edit_board(board, current_user):
        return jsonify({'error': 'Permission denied'}), 403
    data = request.get_json()
    card_ids = data.get('card_ids', [])
    for idx, cid in enumerate(card_ids):
        card = Card.query.get(cid)
        if card and card.board_id == board_id:
            card.order = idx
    db.session.commit()
    return jsonify({'success': True})

@app.route('/card/<int:card_id>/comment', methods=['POST'])
@login_required
def add_comment(card_id):
    card = Card.query.get_or_404(card_id)
    board = card.board
    if not user_can_view_board(board, current_user):
        flash('Permission denied.', 'danger')
        return redirect(url_for('view_board', board_id=board.id))
    text = request.form.get('text')
    if not text:
        flash('Comment text is required.', 'danger')
        return redirect(url_for('view_board', board_id=board.id))
    comment = Comment(card_id=card.id, user_id=current_user.id, text=text)
    db.session.add(comment)
    db.session.commit()
    flash('Comment added.', 'success')
    return redirect(url_for('view_board', board_id=board.id))

# ---------- Init DB ----------
with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True)
# recheck this
# recheck this
