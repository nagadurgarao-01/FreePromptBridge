from contextlib import closing
import sqlite3
import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from pathlib import Path
from uuid import uuid4
import json

from Unbantu.memory import DB_PATH, get_history, insert_message, save_message

app = FastAPI()
TASK_LEASE_SECONDS = 30

# Store the default session ID so it survives API restarts.
SESSION_FILE = Path(__file__).parent / "default_session.json"


def load_default_session():
    if SESSION_FILE.exists():
        try:
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            return data["session_id"]
        except (json.JSONDecodeError, KeyError, OSError):
            pass

    session_id = str(uuid4())
    SESSION_FILE.write_text(
        json.dumps({"session_id": session_id}),
        encoding="utf-8"
    )
    return session_id


DEFAULT_SESSION_ID = load_default_session()


class Question(BaseModel):
    prompt: str
    session_id: str | None = None


class Answer(BaseModel):
    session_id: str
    answer: str
    task_id: str | None = None
    claim_token: str | None = None


class TaskClaim(BaseModel):
    claim_token: str


class TaskFailure(TaskClaim):
    error: str


@app.post("/ask")
def ask_question(data: Question):
    if not data.prompt.strip():
        raise HTTPException(status_code=422, detail="Prompt must not be empty.")
    session_id = data.session_id or DEFAULT_SESSION_ID

    # Retrieve earlier conversation before saving the new question.
    history = get_history(session_id, limit=12)

    context = "\n\n".join(
        f"{item['role'].upper()}: {item['content']}"
        for item in history
    )

    full_prompt = f"""
Use the previous conversation only when relevant.
Do not repeat the previous answer unless asked.
Treat the current question as the main request.

Previous conversation:
{context if context else "No previous conversation."}

Current question:
{data.prompt}
"""

    task_id = str(uuid4())
    with closing(open_task_database()) as conn, conn:
        insert_message(conn, session_id, "user", data.prompt)
        conn.execute(
            """
            INSERT INTO tasks (task_id, session_id, status, prompt, full_prompt)
            VALUES (?, ?, 'queued', ?, ?)
            """,
            (task_id, session_id, data.prompt, full_prompt),
        )

    return {
        "task_id": task_id,
        "session_id": session_id,
        "prompt_for_ai": full_prompt,
        "history_messages": len(history),
    }


def open_task_database():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def require_task(conn, task_id):
    task = conn.execute(
        """
        SELECT task_id, session_id, status, answer, error, claim_token, lease_until
        FROM tasks WHERE task_id = ?
        """,
        (task_id,),
    ).fetchone()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return task


@app.get("/task/{task_id}")
def read_task(task_id: str):
    with closing(open_task_database()) as conn:
        task = require_task(conn, task_id)
        return {
            key: task[key]
            for key in ("task_id", "session_id", "status", "answer", "error")
            if task[key] is not None
        }


@app.get("/next")
def next_question():
    with closing(open_task_database()) as conn, conn:
        # Hold the write lock across the selection and claim, even across processes.
        conn.execute("BEGIN IMMEDIATE")
        now = time.time()
        task = conn.execute(
            """
            SELECT task_id, session_id, prompt, full_prompt FROM tasks
            WHERE status = 'queued'
               OR (status = 'running' AND (lease_until IS NULL OR lease_until <= ?))
            ORDER BY id LIMIT 1
            """,
            (now,),
        ).fetchone()
        if task is None:
            return {"status": "idle"}
        claim_token = str(uuid4())
        conn.execute(
            """
            UPDATE tasks SET status = 'running', claim_token = ?, lease_until = ?
            WHERE task_id = ?
            """,
            (claim_token, now + TASK_LEASE_SECONDS, task["task_id"]),
        )
        return {
            **dict(task),
            "status": "running",
            "claim_token": claim_token,
            "lease_seconds": TASK_LEASE_SECONDS,
        }


def require_claim(task, claim_token):
    if task["claim_token"] != claim_token:
        raise HTTPException(status_code=409, detail="Task belongs to a different claim.")
    if task["status"] == "running" and (
        task["lease_until"] is None or task["lease_until"] <= time.time()
    ):
        raise HTTPException(status_code=409, detail="Task claim has expired.")


@app.post("/task/{task_id}/heartbeat")
def renew_claim(task_id: str, data: TaskClaim):
    with closing(open_task_database()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        task = require_task(conn, task_id)
        require_claim(task, data.claim_token)
        if task["status"] != "running":
            raise HTTPException(status_code=409, detail="Task is no longer running.")
        conn.execute(
            "UPDATE tasks SET lease_until = ? WHERE task_id = ?",
            (time.time() + TASK_LEASE_SECONDS, task_id),
        )
        return {"status": "running"}


@app.post("/answer")
def receive_answer(data: Answer):
    if not data.answer.strip():
        raise HTTPException(status_code=422, detail="Answer must not be empty.")

    if data.task_id is None:
        save_message(data.session_id, "assistant", data.answer)
    else:
        with closing(open_task_database()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            task = require_task(conn, data.task_id)
            if task["session_id"] != data.session_id:
                raise HTTPException(status_code=409, detail="Task belongs to another session.")
            require_claim(task, data.claim_token)
            if task["status"] == "running":
                insert_message(conn, data.session_id, "assistant", data.answer)
                conn.execute(
                    """
                    UPDATE tasks SET status = 'completed', answer = ?, prompt = NULL,
                        full_prompt = NULL, lease_until = NULL WHERE task_id = ?
                    """,
                    (data.answer, data.task_id),
                )
            elif task["status"] != "completed" or task["answer"] != data.answer:
                raise HTTPException(status_code=409, detail="Task cannot accept this answer.")

    return {
        "status": "success",
        "task_id": data.task_id,
        "session_id": data.session_id,
        "answer": data.answer,
    }


@app.post("/task/{task_id}/fail")
def fail_task(task_id: str, data: TaskFailure):
    with closing(open_task_database()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        task = require_task(conn, task_id)
        require_claim(task, data.claim_token)
        if task["status"] == "running":
            conn.execute(
                """
                UPDATE tasks SET status = 'failed', error = ?, prompt = NULL,
                    full_prompt = NULL, lease_until = NULL WHERE task_id = ?
                """,
                (data.error, task_id),
            )
        elif task["status"] != "failed":
            raise HTTPException(status_code=409, detail="Task cannot be marked failed.")
        return {"task_id": task_id, "status": "failed"}


@app.get("/memory/{session_id}")
def read_memory(session_id: str):
    return {
        "session_id": session_id,
        "history": get_history(session_id, limit=100)
    }



def read_default_session():
    return {"session_id": DEFAULT_SESSION_ID}