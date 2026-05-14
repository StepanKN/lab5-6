import os
import json
import smtplib
import imaplib
import poplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from contextlib import asynccontextmanager
from typing import Optional


import aiosqlite
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

DB_PATH = "/data/todo.db"

SMTP_HOST = os.getenv("SMTP_HOST", "sandbox.smtp.mailtrap.io")
SMTP_PORT = int(os.getenv("SMTP_PORT", "2525"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
IMAP_HOST = os.getenv("IMAP_HOST", "imap.mailtrap.io")
IMAP_PORT = int(os.getenv("IMAP_PORT", "143"))
POP3_HOST = os.getenv("POP3_HOST", "pop3.mailtrap.io")
POP3_PORT = int(os.getenv("POP3_PORT", "110"))
FROM_EMAIL = os.getenv("FROM_EMAIL", "todo@example.com")


class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        self.active.remove(ws)

    async def broadcast(self, event: str, data: dict):
        msg = json.dumps({"event": event, "data": data})
        for ws in list(self.active):
            try:
                await ws.send_text(msg)
            except Exception:
                self.active.remove(ws)


manager = ConnectionManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    os.makedirs("/data", exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                done INTEGER NOT NULL DEFAULT 0
            )
        """)
        await db.commit()
    yield


app = FastAPI(title="ToDo API + WebSocket", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class TaskIn(BaseModel):
    title: str
    description: Optional[str] = None
    done: Optional[bool] = False


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    done: Optional[bool] = None


class Task(BaseModel):
    id: int
    title: str
    description: Optional[str]
    done: bool


class EmailRequest(BaseModel):
    to: str
    subject: str
    body: str


def row_to_task(row) -> Task:
    return Task(id=row["id"], title=row["title"], description=row["description"], done=bool(row["done"]))


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.get("/tasks", response_model=list[Task])
async def list_tasks():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks") as cur:
            rows = await cur.fetchall()
    return [row_to_task(r) for r in rows]


@app.get("/tasks/{task_id}", response_model=Task)
async def get_task(task_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)) as cur:
            row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    return row_to_task(row)


@app.post("/tasks", response_model=Task, status_code=201)
async def create_task(payload: TaskIn):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO tasks (title, description, done) VALUES (?, ?, ?)",
            (payload.title, payload.description, int(payload.done)),
        )
        await db.commit()
        task_id = cur.lastrowid
    task = Task(id=task_id, title=payload.title, description=payload.description, done=payload.done)
    await manager.broadcast("task_created", task.model_dump())
    return task


@app.put("/tasks/{task_id}", response_model=Task)
async def update_task(task_id: int, payload: TaskUpdate):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        title = payload.title if payload.title is not None else row["title"]
        description = payload.description if payload.description is not None else row["description"]
        done = int(payload.done) if payload.done is not None else row["done"]
        await db.execute(
            "UPDATE tasks SET title=?, description=?, done=? WHERE id=?",
            (title, description, done, task_id),
        )
        await db.commit()
    task = Task(id=task_id, title=title, description=description, done=bool(done))
    await manager.broadcast("task_updated", task.model_dump())
    return task


@app.delete("/tasks/{task_id}", status_code=204)
async def delete_task(task_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        await db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        await db.commit()
    await manager.broadcast("task_deleted", {"id": task_id})


@app.post("/email/smtp")
def send_email_smtp(req: EmailRequest):
    if not SMTP_USER or not SMTP_PASS:
        raise HTTPException(status_code=500, detail="SMTP credentials not configured")
    try:
        msg = MIMEMultipart()
        msg["From"] = FROM_EMAIL
        msg["To"] = req.to
        msg["Subject"] = req.subject
        msg.attach(MIMEText(req.body, "plain"))
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.sendmail(FROM_EMAIL, req.to, msg.as_string())
        return {"status": "sent", "protocol": "SMTP"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/email/imap")
def check_email_imap():
    if not SMTP_USER or not SMTP_PASS:
        raise HTTPException(status_code=500, detail="IMAP credentials not configured")
    try:
        mail = imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
        mail.starttls()
        mail.login(SMTP_USER, SMTP_PASS)
        mail.select("INBOX")
        _, data = mail.search(None, "ALL")
        ids = data[0].split()
        mail.logout()
        return {"protocol": "IMAP", "inbox_count": len(ids), "message_ids": [i.decode() for i in ids[-5:]]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/email/pop3")
def check_email_pop3():
    if not SMTP_USER or not SMTP_PASS:
        raise HTTPException(status_code=500, detail="POP3 credentials not configured")
    try:
        mail = poplib.POP3(POP3_HOST, POP3_PORT)
        mail.stls()
        mail.user(SMTP_USER)
        mail.pass_(SMTP_PASS)
        count, size = mail.stat()
        mail.quit()
        return {"protocol": "POP3", "message_count": count, "mailbox_size_bytes": size}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
