"""BrightPath: a beginner-friendly Flask learning analytics application."""
import sqlite3
import secrets
import hashlib
import re
from functools import wraps
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash
from config import Config
from database import close_db, get_db, init_db
from analytics.performance import performance_label, recommendation_for, summarize_topics

csrf = CSRFProtect()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    csrf.init_app(app)
    app.teardown_appcontext(close_db)

    with app.app_context():
        init_db()

    @app.before_request
    def load_user():
        user_id = session.get("user_id")
        g.user = get_db().execute("SELECT id,full_name,email,role FROM users WHERE id=?", (user_id,)).fetchone() if user_id else None

    @app.context_processor
    def inject_user():
        return {"current_user": g.get("user")}

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                flash("Please sign in to continue.", "info")
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)
        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                flash("Please sign in with an admin account.", "info")
                return redirect(url_for("login"))
            if g.user["role"] != "admin":
                abort(403)
            return view(*args, **kwargs)
        return wrapped

    def topics_for_user(user_id):
        db = get_db()
        rows = db.execute("""SELECT t.id,t.name,t.description,t.guidance,s.name AS subject,
            a.percentage,a.submitted_at FROM topics t JOIN subjects s ON s.id=t.subject_id
            LEFT JOIN quiz_attempts a ON a.topic_id=t.id AND a.user_id=? ORDER BY t.id,a.submitted_at,a.id""", (user_id,)).fetchall()
        grouped = {}
        for row in rows:
            topic = grouped.setdefault(row["id"], {"id": row["id"], "name": row["name"], "subject": row["subject"], "description": row["description"], "guidance": row["guidance"], "attempts": []})
            if row["percentage"] is not None:
                topic["attempts"].append({"percentage": row["percentage"], "submitted_at": row["submitted_at"]})
        return summarize_topics(list(grouped.values()))

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            if not name or len(name) > 100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
                flash("Enter a name and a valid email address.", "error")
            elif len(password) < 8:
                flash("Choose a password with at least 8 characters.", "error")
            elif password != confirm:
                flash("The passwords do not match.", "error")
            else:
                try:
                    db = get_db()
                    db.execute("INSERT INTO users(full_name,email,password_hash) VALUES(?,?,?)", (name, email, generate_password_hash(password)))
                    db.commit()
                    user = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
                    session.clear()
                    session["user_id"] = user["id"]
                    flash("Welcome to BrightPath! Your account is ready.", "success")
                    return redirect(url_for("dashboard"))
                except sqlite3.IntegrityError:
                    flash("An account with that email already exists.", "error")
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                flash("You are signed in.", "success")
                destination = request.args.get("next", "")
                return redirect(destination if destination.startswith("/") and not destination.startswith("//") else url_for("dashboard"))
            flash("Email or password was not recognized.", "error")
        return render_template("login.html")

    @app.post("/logout")
    @login_required
    def logout():
        session.clear()
        flash("You have been signed out.", "info")
        return redirect(url_for("index"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        db = get_db()
        stats = db.execute("SELECT COUNT(*) AS attempts, AVG(percentage) AS average FROM quiz_attempts WHERE user_id=?", (g.user["id"],)).fetchone()
        topics = topics_for_user(g.user["id"])
        attempted = [topic for topic in topics if topic["latest"] is not None]
        recent = db.execute("""SELECT a.id,a.percentage,a.submitted_at,t.name AS topic,s.name AS subject
            FROM quiz_attempts a JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id
            WHERE a.user_id=? ORDER BY a.submitted_at DESC,a.id DESC LIMIT 5""", (g.user["id"],)).fetchall()
        subjects = db.execute("SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id GROUP BY s.id ORDER BY s.id").fetchall()
        strong = [item for item in attempted if item["latest"] >= 80]
        weak = sorted((item for item in attempted if item["latest"] < 60), key=lambda item: item["latest"])
        return render_template("dashboard.html", stats=stats, topics=topics, attempted=attempted, recent=recent, subjects=subjects, strong=strong, weak=weak)

    @app.route("/subjects")
    @login_required
    def subjects():
        items = get_db().execute("SELECT s.*,COUNT(t.id) AS topic_count FROM subjects s LEFT JOIN topics t ON t.subject_id=s.id GROUP BY s.id ORDER BY s.id").fetchall()
        return render_template("subjects.html", subjects=items)

    @app.route("/subjects/<slug>")
    @login_required
    def subject_detail(slug):
        subject = get_db().execute("SELECT * FROM subjects WHERE slug=?", (slug,)).fetchone()
        if not subject:
            abort(404)
        topics = get_db().execute("""SELECT t.*,COUNT(q.id) AS question_count FROM topics t LEFT JOIN questions q ON q.topic_id=t.id
            WHERE t.subject_id=? GROUP BY t.id ORDER BY t.id""", (subject["id"],)).fetchall()
        return render_template("topics.html", subject=subject, topics=topics)

    @app.route("/quiz/<int:topic_id>", methods=["GET", "POST"])
    @login_required
    def quiz(topic_id):
        db = get_db()
        topic = db.execute("SELECT t.*,s.name AS subject,s.id AS subject_id FROM topics t JOIN subjects s ON s.id=t.subject_id WHERE t.id=?", (topic_id,)).fetchone()
        if not topic:
            abort(404)
        questions = db.execute("SELECT id,question_text,option_a,option_b,option_c,option_d FROM questions WHERE topic_id=? ORDER BY id", (topic_id,)).fetchall()
        if not questions:
            flash("This topic does not have any questions yet.", "info")
            return redirect(url_for("subject_detail", slug=topic["subject"].lower().replace(" ", "-")))
        if request.method == "POST":
            expected_token = session.get(f"quiz_token_{topic_id}")
            submitted_token = request.form.get("attempt_token", "")
            if not expected_token or not secrets.compare_digest(expected_token, submitted_token):
                flash("That quiz attempt has expired or was already submitted. Start a new attempt.", "info")
                return redirect(url_for("subject_detail", slug=topic["subject"].lower().replace(" ", "-")))
            answers = {str(q["id"]): request.form.get(f"answer_{q['id']}", "") for q in questions}
            if any(value not in {"a", "b", "c", "d"} for value in answers.values()):
                flash("Please answer every question before submitting.", "error")
                return render_template("quiz.html", topic=topic, questions=questions, form_answers=answers, attempt_token=expected_token)
            correct = 0
            token_hash = hashlib.sha256(submitted_token.encode("utf-8")).hexdigest()
            try:
                db.execute("INSERT INTO quiz_submission_tokens(token_hash,user_id,topic_id) VALUES(?,?,?)",
                           (token_hash, g.user["id"], topic_id))
            except sqlite3.IntegrityError:
                db.rollback()
                session.pop(f"quiz_token_{topic_id}", None)
                flash("This quiz was already submitted. Start a new attempt to try again.", "info")
                return redirect(url_for("subject_detail", slug=topic["subject"].lower().replace(" ", "-")))
            question_map = {str(q["id"]): q for q in db.execute("SELECT id,correct_answer FROM questions WHERE topic_id=?", (topic_id,)).fetchall()}
            if set(answers) != set(question_map):
                abort(400)
            for qid, answer in answers.items():
                correct += answer == question_map[qid]["correct_answer"]
            percentage = round(correct * 100 / len(questions), 1)
            cursor = db.execute("INSERT INTO quiz_attempts(user_id,subject_id,topic_id,total_questions,correct_count,percentage) VALUES(?,?,?,?,?,?)",
                                (g.user["id"], topic["subject_id"], topic_id, len(questions), correct, percentage))
            attempt_id = cursor.lastrowid
            db.executemany("INSERT INTO student_answers(attempt_id,question_id,selected_answer,is_correct) VALUES(?,?,?,?)",
                           [(attempt_id, int(qid), answer, int(answer == question_map[qid]["correct_answer"])) for qid, answer in answers.items()])
            db.commit()
            session.pop(f"quiz_token_{topic_id}", None)
            return redirect(url_for("result", attempt_id=attempt_id))
        token = secrets.token_urlsafe(24)
        session[f"quiz_token_{topic_id}"] = token
        return render_template("quiz.html", topic=topic, questions=questions, form_answers={}, attempt_token=token)

    @app.route("/results/<int:attempt_id>")
    @login_required
    def result(attempt_id):
        db = get_db()
        attempt = db.execute("""SELECT a.*,t.name AS topic,s.name AS subject FROM quiz_attempts a
            JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id WHERE a.id=? AND a.user_id=?""", (attempt_id, g.user["id"])).fetchone()
        if not attempt:
            abort(404)
        answers = db.execute("""SELECT q.question_text,q.option_a,q.option_b,q.option_c,q.option_d,q.correct_answer,q.explanation,
            sa.selected_answer,sa.is_correct FROM student_answers sa JOIN questions q ON q.id=sa.question_id
            WHERE sa.attempt_id=? ORDER BY q.id""", (attempt_id,)).fetchall()
        return render_template("result.html", attempt=attempt, answers=answers, label=performance_label(attempt["percentage"]))

    @app.route("/progress")
    @login_required
    def progress():
        topics = topics_for_user(g.user["id"])
        history = get_db().execute("""SELECT a.id,a.percentage,a.correct_count,a.total_questions,a.submitted_at,t.name AS topic,s.name AS subject
            FROM quiz_attempts a JOIN topics t ON t.id=a.topic_id JOIN subjects s ON s.id=a.subject_id
            WHERE a.user_id=? ORDER BY a.submitted_at DESC,a.id DESC""", (g.user["id"],)).fetchall()
        return render_template("progress.html", topics=topics, history=history)

    @app.route("/recommendations")
    @login_required
    def recommendations():
        topics = topics_for_user(g.user["id"])
        attempted = [item for item in topics if item["latest"] is not None]
        recs = [recommendation_for(item) for item in sorted(attempted, key=lambda x: x["latest"]) ]
        return render_template("recommendations.html", recommendations=recs, unattempted=[item for item in topics if item["latest"] is None])

    @app.route("/admin", methods=["GET", "POST"])
    @admin_required
    def admin():
        db = get_db()
        if request.method == "POST":
            topic = db.execute("SELECT id,subject_id FROM topics WHERE id=?", (request.form.get("topic_id", type=int),)).fetchone()
            text = request.form.get("question_text", "").strip()
            options = [request.form.get(f"option_{letter}", "").strip() for letter in "abcd"]
            correct = request.form.get("correct_answer", "")
            difficulty = request.form.get("difficulty", "")
            explanation = request.form.get("explanation", "").strip()
            if not topic or not text or any(not option for option in options) or correct not in {"a", "b", "c", "d"} or difficulty not in {"Beginner", "Intermediate", "Advanced"} or not explanation:
                flash("Complete each question field with a valid topic and answer.", "error")
            else:
                db.execute("""INSERT INTO questions(subject_id,topic_id,question_text,option_a,option_b,option_c,option_d,correct_answer,difficulty,explanation)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""", (topic["subject_id"], topic["id"], text, *options, correct, difficulty, explanation))
                db.commit()
                flash("Question added to the bank.", "success")
                return redirect(url_for("admin"))
        topics = db.execute("SELECT t.id,t.name,s.name AS subject FROM topics t JOIN subjects s ON s.id=t.subject_id ORDER BY s.id,t.id").fetchall()
        questions = db.execute("""SELECT q.id,q.question_text,q.difficulty,t.name AS topic,s.name AS subject FROM questions q
            JOIN topics t ON t.id=q.topic_id JOIN subjects s ON s.id=q.subject_id ORDER BY q.id DESC LIMIT 50""").fetchall()
        return render_template("admin.html", topics=topics, questions=questions)

    @app.cli.command("create-admin")
    def create_admin():
        """Create an admin account: flask --app app create-admin (interactive)."""
        import getpass
        email = input("Admin email: ").strip().lower()
        name = input("Admin name: ").strip()
        password = getpass.getpass("Admin password (8+ characters): ")
        if not name or "@" not in email or len(password) < 8:
            raise SystemExit("Provide a name, valid email, and password with at least 8 characters.")
        try:
            get_db().execute("INSERT INTO users(full_name,email,password_hash,role) VALUES(?,?,?,'admin')", (name, email, generate_password_hash(password)))
            get_db().commit()
            print("Admin account created.")
        except sqlite3.IntegrityError:
            raise SystemExit("That email is already registered.")

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("404.html", message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html", message="We couldn't find that page."), 404

    return app


app = create_app()
if __name__ == "__main__":
    app.run(debug=True)
