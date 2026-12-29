import os
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from .agent import router as agent_router
from .buddy import router as buddy_router
from .celebrations import router as celebrations_router
from .focus import router as focus_router
from .insights import router as insights_router
from .models import Approval, Goal, Profile, Task
from .sarvam import Sarvam, availability
from .store import Store, verified_store
from .voice import router as voice_router


load_dotenv(Path(__file__).resolve().parents[1] / ".env")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=10) as client:
        app.state.http = client
        yield


app = FastAPI(title="Sankalp AI", version="0.4.0", lifespan=lifespan)
origins = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").split(",")
app.add_middleware(
    CORSMiddleware, allow_origins=[origin.strip() for origin in origins],
    allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"],
)
Database = Annotated[Store, Depends(verified_store)]
profile_router = APIRouter(prefix="/profile")
goals = APIRouter(prefix="/goals")
tasks = APIRouter(prefix="/tasks")


@app.get("/health")
async def health():
    return {"status": "ok"}


@profile_router.get("")
async def read_profile(db: Database):
    rows = await db.rows("profiles")
    return rows[0] if rows else None


@profile_router.put("")
async def save_profile(profile: Profile, db: Database):
    return await db.create("profiles", profile, upsert=True)


@profile_router.delete("", status_code=204)
async def delete_profile(db: Database):
    await db.change("profiles", "DELETE")
    return Response(status_code=204)


@goals.get("")
async def list_goals(db: Database):
    return await db.rows("goals")


@goals.post("", status_code=201)
async def create_goal(goal: Goal, db: Database):
    return await db.create("goals", goal)


@goals.post("/generate")
async def generate(goal: Goal, db: Database):
    sarvam = Sarvam(db.client)
    if not sarvam.key:
        raise HTTPException(503, "Sarvam is not configured. You can still plan manually.")
    profile = await read_profile(db)
    if not profile:
        raise HTTPException(409, "Complete onboarding before generating a plan.")
    profile = Profile.model_validate(profile)
    last_day = min(goal.start_date + timedelta(days=6), goal.due_date)
    existing = await db.rows(
        "tasks", select="scheduled_date,estimated_minutes",
        **{"and": f"(scheduled_date.gte.{goal.start_date},scheduled_date.lte.{last_day})"},
    )
    capacity = availability(goal, profile, existing)
    if not capacity:
        raise HTTPException(422, "There are no available minutes in the first week. Adjust the dates, availability or existing tasks.")
    if not await db.send("POST", "rpc/claim_generation", data={}):
        raise HTTPException(429, "The daily AI limit has been reached. Try tomorrow or plan manually.")
    plan = await sarvam.generate(goal, profile, capacity)
    return Approval(id=uuid4(), goal=goal, plan=plan)


@goals.post("/approve", status_code=201)
async def approve(approval: Approval, db: Database):
    if any(not approval.goal.start_date <= m.due_date <= approval.goal.due_date for m in approval.plan.milestones):
        raise HTTPException(422, "A milestone falls outside the goal dates.")
    plan = approval.plan.model_dump(mode="json")
    goal = approval.goal.model_dump(mode="json")
    saved_id = await db.send("POST", "rpc/save_initial_plan", data={
        "goal_data": {"id": str(approval.id), **goal},
        "milestone_data": plan["milestones"], "task_data": plan["tasks"],
    })
    return {"id": saved_id}


@goals.get("/{goal_id}")
async def get_goal(goal_id: UUID, db: Database):
    goal = await db.one("goals", id=f"eq.{goal_id}")
    milestones = await db.rows("milestones", goal_id=f"eq.{goal_id}")
    return {**goal, "milestones": milestones}


@goals.put("/{goal_id}")
async def update_goal(goal_id: UUID, goal: Goal, db: Database):
    return await db.change("goals", "PATCH", id=f"eq.{goal_id}", data=goal.model_dump(mode="json"))


@goals.delete("/{goal_id}", status_code=204)
async def delete_goal(goal_id: UUID, db: Database):
    await db.change("goals", "DELETE", id=f"eq.{goal_id}")
    return Response(status_code=204)


@tasks.get("")
async def list_tasks(db: Database, goal_id: UUID | None = None):
    return await db.rows("tasks", **({"goal_id": f"eq.{goal_id}"} if goal_id else {}))


@tasks.post("", status_code=201)
async def create_task(task: Task, db: Database):
    await db.one("goals", id=f"eq.{task.goal_id}")
    return await db.create("tasks", task)


@tasks.get("/{task_id}")
async def get_task(task_id: UUID, db: Database):
    return await db.one("tasks", id=f"eq.{task_id}")


@tasks.put("/{task_id}")
async def update_task(task_id: UUID, task: Task, db: Database):
    await db.one("goals", id=f"eq.{task.goal_id}")
    return await db.change("tasks", "PATCH", id=f"eq.{task_id}", data=task.model_dump(mode="json"))


@tasks.delete("/{task_id}", status_code=204)
async def delete_task(task_id: UUID, db: Database):
    await db.change("tasks", "DELETE", id=f"eq.{task_id}")
    return Response(status_code=204)


for router in (profile_router, goals, tasks, voice_router, agent_router, insights_router, focus_router, buddy_router, celebrations_router):
    app.include_router(router)
