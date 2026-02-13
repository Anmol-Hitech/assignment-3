from fastapi import FastAPI, HTTPException, Depends, Response
from typing import Optional, List
from pydantic import BaseModel, field_validator, model_validator
from sqlalchemy import Column, Integer, String, create_engine, DateTime, Date
from sqlalchemy.orm import sessionmaker, declarative_base, Session
from datetime import datetime, date, timedelta
import re

DATABASE_URL = "sqlite:///./task.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autoflush=False, autocommit=False, bind=engine)
Base = declarative_base()
priority_lst = ["low", "medium", "high"]
status_lst = ["pending", "in_progress", "completed"]

app = FastAPI()

class TaskDB(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True, nullable=False, index=True)
    title = Column(String(100), nullable=False)
    description = Column(String(255))
    priority = Column(String(6), nullable=False)
    status = Column(String, nullable=False, default="pending")
    due_date = Column(Date, nullable=False)
    completed_at = Column(DateTime)

Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

class CreateTask(BaseModel):  
    title: str
    description: Optional[str] = None
    priority: str
    status: Optional[str] = "pending"
    due_date: date
    completed_at: Optional[datetime] = None

    @field_validator("title")
    @classmethod
    def check_title(cls, v: str):
        if len(v) < 5:
            raise ValueError("Must be 5 characters long")
        if v.isnumeric():
            raise ValueError("Must not be all digits")
        if not v[0].isupper():
            raise ValueError("First Character must be capital")
        if not re.match(r"^[a-zA-Z0-9 ]*$", v):
            raise ValueError("No special characters allowed except spaces")
        return v

    @model_validator(mode="before")
    @classmethod
    def check_priority_rules(cls, data: any):
        if not isinstance(data, dict):
            return data

        priority = data.get("priority")
        description = data.get("description")
        due_date_raw = data.get("due_date")

        if priority == "high" and not description:
            raise ValueError("Description is mandatory for high priority")
        
        if priority == "low" and due_date_raw:
            today = date.today()
            if isinstance(due_date_raw, str):
                try:
                    check_date = date.fromisoformat(due_date_raw)
                except ValueError:
                    raise ValueError("Invalid date format. Use YYYY-MM-DD")
            else:
                check_date = due_date_raw

            if check_date > (today + timedelta(days=30)):
                raise ValueError("Due date cannot be more than 30 days in the future")
        
        return data

class response_task(BaseModel):
    id: int
    title: str
    description: Optional[str]
    priority: str
    status: str
    due_date: date
    completed_at: Optional[datetime]

class task_update(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    due_date: Optional[date] = None
    completed_at: Optional[datetime] = None

@app.get("/")
async def root():
    return {"message": "root"}

@app.post("/api/tasks", response_model=response_task)
def create_task(task: CreateTask, db: Session = Depends(get_db)):
    err_lst = []
    today = date.today()

    if task.due_date < today:
        err_lst.append("due_date must be current or future")
    if task.priority not in priority_lst:
        err_lst.append("priority must be low, medium, or high")
    if task.status not in status_lst:
        err_lst.append("status must be pending, in_progress, or completed")

    if err_lst:
        raise HTTPException(status_code=422, detail={"message": err_lst})

    if task.priority == "high":
        if db.query(TaskDB).filter(TaskDB.priority == "high").count() >= 5:
            raise HTTPException(status_code=400, detail={"message": "High priority tasks count reached maximum"})

    db_task = TaskDB(
        title=task.title,
        description=task.description,
        priority=task.priority,
        status=task.status,
        due_date=task.due_date,
        completed_at=datetime.now() if task.status == "completed" else None,
    )

    db.add(db_task)
    db.commit()
    db.refresh(db_task)
    return db_task

@app.get("/api/tasks/like", response_model=List[response_task])
def search_tasks(key: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, search: Optional[str] = None, db: Session = Depends(get_db)):
    query = db.query(TaskDB)
    if start: return query.filter(TaskDB.title.ilike(f"{start}%")).all()
    if end: return query.filter(TaskDB.title.ilike(f"%{end}")).all()
    if search: return query.filter((TaskDB.title.ilike(f"%{search}%")) | (TaskDB.description.ilike(f"%{search}%"))).all()
    if key: return query.filter(TaskDB.title.ilike(f"%{key}%")).all()
    return []

@app.get("/api/tasks/stats")
def stats(db: Session = Depends(get_db)):
    today = date.today()
    return {
        "total": db.query(TaskDB).count(),
        "pending": db.query(TaskDB).filter(TaskDB.status == "pending").count(),
        "in_progress": db.query(TaskDB).filter(TaskDB.status == "in_progress").count(),
        "completed": db.query(TaskDB).filter(TaskDB.status == "completed").count(),
        "overdue": db.query(TaskDB).filter(TaskDB.due_date < today, TaskDB.status != "completed").count(),
        "high_priority_pending": db.query(TaskDB).filter(TaskDB.priority == "high", TaskDB.status == "pending").count()
    }

@app.get("/api/tasks/", response_model=List[response_task])
def get_all(status: Optional[str] = None, priority: Optional[str] = None, overdue: Optional[bool] = False, page: int = 1, limit: int = 10, db: Session = Depends(get_db)):
    query = db.query(TaskDB)
    if status: query = query.filter(TaskDB.status == status)
    if priority: query = query.filter(TaskDB.priority == priority)
    if overdue: query = query.filter(TaskDB.due_date < date.today(), TaskDB.status != "completed")
    return query.offset((page - 1) * limit).limit(limit).all()

@app.get("/api/tasks/{task_id}", response_model=response_task)
def get_spec_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if not task: raise HTTPException(status_code=404, detail={"message": "No such task found"})
    return task

@app.put("/api/tasks/{task_id}", response_model=response_task)
def update_task(task_id: int, task: task_update, db: Session = Depends(get_db)):
    task_toup = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if not task_toup: raise HTTPException(status_code=404, detail={"message": "No such task"})

    if task.priority:
        if task.priority not in priority_lst: raise HTTPException(status_code=400, detail={"message": "Wrong priority state"})
        if task.priority == "high" and task_toup.priority != "high":
            if db.query(TaskDB).filter(TaskDB.priority == "high").count() >= 5:
                raise HTTPException(status_code=400, detail={"message": "High priority tasks limit reached"})
        task_toup.priority = task.priority

    if task.status:
        if not check_cred(task_toup.status, task.status): raise HTTPException(status_code=400, detail={"message": "Invalid status transition"})
        task_toup.status = task.status
        task_toup.completed_at = datetime.now() if task_toup.status == "completed" else None

    if task.title: task_toup.title = task.title
    if task.description: task_toup.description = task.description
    if task.due_date: task_toup.due_date = task.due_date

    db.commit()
    db.refresh(task_toup)
    return task_toup

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if not task: raise HTTPException(status_code=404, detail={"message": "No such task found"})
    db.delete(task)
    db.commit()
    return Response(status_code=204)

def check_cred(current, future):
    if future not in status_lst: return False
    c_ind, f_ind = status_lst.index(current), status_lst.index(future)
    if c_ind == 2 or (c_ind == 0 and f_ind == 2) or (c_ind > f_ind): return False
    return True

class StatusUpdate(BaseModel):
    status: str

@app.patch("/api/tasks/update-status/{task_id}", response_model=response_task)
def update_status(task_id: int, status_update: StatusUpdate, db: Session = Depends(get_db)):
    task = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if not task: raise HTTPException(status_code=404, detail={"message": "No such task found"})
    if not check_cred(task.status, status_update.status): raise HTTPException(status_code=400, detail={"message": "Invalid status transition"})
    task.status = status_update.status
    task.completed_at = datetime.now() if task.status == "completed" else None
    db.commit()
    db.refresh(task)
    return task