"""Integration tests for the BrightPath demo."""
import pytest
from app import create_app
from database import get_db


@pytest.fixture()
def app(tmp_path):
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False, "DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test-secret"})
    with app.app_context():
        yield app


@pytest.fixture()
def client(app):
    return app.test_client()


def register(client, email="learner@example.com"):
    return client.post("/register", data={"full_name": "Test Learner", "email": email, "password": "learning123", "confirm_password": "learning123"}, follow_redirects=True)


def test_seed_data_is_complete_and_idempotent(tmp_path):
    database_path = str(tmp_path / "seed.db")
    settings = {"TESTING": True, "WTF_CSRF_ENABLED": False, "DATABASE": database_path, "SECRET_KEY": "test-secret"}
    first_app = create_app(settings)
    with first_app.app_context():
        db = get_db()
        python_topics = db.execute("SELECT id FROM topics WHERE subject_id=(SELECT id FROM subjects WHERE slug='python')").fetchall()
        assert len(python_topics) == 4
        assert all(db.execute("SELECT COUNT(*) FROM questions WHERE topic_id=?", (topic["id"],)).fetchone()[0] >= 5 for topic in python_topics)
        initial_count = db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    second_app = create_app(settings)
    with second_app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM questions").fetchone()[0] == initial_count


def test_csrf_protects_form_submissions(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "csrf.db"), "SECRET_KEY": "test-secret"})
    response = app.test_client().post("/register", data={"full_name": "Test", "email": "test@example.com"})
    assert response.status_code == 400


def test_registration_login_logout_and_protection(client):
    response = client.get("/dashboard")
    assert response.status_code == 302 and "/login" in response.location
    response = register(client)
    assert response.status_code == 200 and b"Welcome to BrightPath" in response.data
    assert client.get("/dashboard").status_code == 200
    client.post("/logout", follow_redirects=True)
    assert client.get("/dashboard").status_code == 302
    response = client.post("/login", data={"email": "learner@example.com", "password": "learning123"}, follow_redirects=True)
    assert response.status_code == 200 and b"Here's your learning overview" in response.data


def test_duplicate_and_invalid_registration(client):
    register(client)
    client.post("/logout")
    response = client.post("/register", data={"full_name": "Another", "email": "learner@example.com", "password": "learning123", "confirm_password": "learning123"})
    assert b"already exists" in response.data
    response = client.post("/register", data={"full_name": "A", "email": "bad", "password": "123", "confirm_password": "123"})
    assert b"valid email" in response.data


def test_subject_quiz_scoring_storage_and_result(client, app):
    register(client)
    subject = client.get("/subjects/python")
    assert subject.status_code == 200 and b"Variables" in subject.data
    db = get_db()
    topic = db.execute("SELECT id FROM topics WHERE slug='variables'").fetchone()["id"]
    questions = db.execute("SELECT id,correct_answer FROM questions WHERE topic_id=? ORDER BY id", (topic,)).fetchall()
    assert len(questions) == 5
    page = client.get(f"/quiz/{topic}")
    assert page.status_code == 200
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    answers = {f"answer_{row['id']}": row["correct_answer"] for row in questions}
    response = client.post(f"/quiz/{topic}", data={**answers, "attempt_token": token}, follow_redirects=True)
    assert response.status_code == 200 and b"100" in response.data and b"correct out of 5" in response.data
    attempt = db.execute("SELECT * FROM quiz_attempts").fetchone()
    assert attempt["correct_count"] == 5 and attempt["percentage"] == 100
    assert db.execute("SELECT COUNT(*) FROM student_answers").fetchone()[0] == 5
    with client.session_transaction() as browser_session:
        browser_session[f"quiz_token_{topic}"] = token
    replay = client.post(f"/quiz/{topic}", data={**answers, "attempt_token": token})
    assert replay.status_code == 302
    assert db.execute("SELECT COUNT(*) FROM quiz_attempts").fetchone()[0] == 1


def test_incomplete_answers_are_not_saved(client, app):
    register(client)
    db = get_db()
    topic = db.execute("SELECT id FROM topics WHERE slug='loops'").fetchone()["id"]
    client.get(f"/quiz/{topic}")
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    response = client.post(f"/quiz/{topic}", data={"attempt_token": token})
    assert b"answer every question" in response.data
    assert db.execute("SELECT COUNT(*) FROM quiz_attempts").fetchone()[0] == 0


def test_progress_and_recommendations_use_actual_results(client):
    register(client)
    db = get_db()
    topic = db.execute("SELECT id FROM topics WHERE slug='loops'").fetchone()["id"]
    questions = db.execute("SELECT id,correct_answer FROM questions WHERE topic_id=? ORDER BY id", (topic,)).fetchall()
    answers = {f"answer_{row['id']}": "a" if row["correct_answer"] != "a" else "b" for row in questions}
    client.get(f"/quiz/{topic}")
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    client.post(f"/quiz/{topic}", data={**answers, "attempt_token": token})
    assert b"Needs Practice" in client.get("/recommendations").data
    assert b"Quiz history" in client.get("/progress").data
    client.get(f"/quiz/{topic}")
    with client.session_transaction() as browser_session:
        token = browser_session[f"quiz_token_{topic}"]
    perfect_answers = {f"answer_{row['id']}": row["correct_answer"] for row in questions}
    client.post(f"/quiz/{topic}", data={**perfect_answers, "attempt_token": token})
    recommendations = client.get("/recommendations").data
    assert b"Strong" in recommendations and b"Improved 100 pts" in recommendations
    assert client.get("/progress").data.count(b"history-item") == 2


def test_admin_role_is_enforced(client, app):
    register(client)
    assert client.get("/admin").status_code == 403
    client.post("/logout")
    db = get_db()
    from werkzeug.security import generate_password_hash
    db.execute("UPDATE users SET role='admin' WHERE email='learner@example.com'")
    db.commit()
    client.post("/login", data={"email": "learner@example.com", "password": "learning123"})
    response = client.get("/admin")
    assert response.status_code == 200 and b"Question management" in response.data
    topic_id = db.execute("SELECT id FROM topics WHERE slug='variables'").fetchone()["id"]
    response = client.post("/admin", data={
        "topic_id": topic_id, "question_text": "Which value is a string?",
        "option_a": "'hello'", "option_b": "42", "option_c": "True", "option_d": "3.0",
        "correct_answer": "a", "difficulty": "Beginner", "explanation": "Text in quotes is a string."
    }, follow_redirects=True)
    assert response.status_code == 200 and b"Question added" in response.data
    assert db.execute("SELECT COUNT(*) FROM questions WHERE question_text='Which value is a string?'").fetchone()[0] == 1
