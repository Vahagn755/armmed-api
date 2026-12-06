import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .cases import load_answer_key
from .config import get_settings
from .database import Base, engine
from .routers import admin, avatar, bot, report, channel, duels, leaderboard, league, plus, progress, referral, remind, score, webauth


def _tick_once() -> None:
    """Ալիքի օրական քվիզ և հիշեցումներ. սերվերն ինքն է ստուգում, երբ արթուն է (GitHub cron-ը անվստահելի է)։"""
    from .database import SessionLocal
    for fn in (channel.cron_channel, channel.cron_weekly, remind.cron_remind):
        db = SessionLocal()
        try:
            fn(db=db)
        except Exception as e:
            logging.getLogger("ticker").warning("%s failed: %s", fn.__name__, e)
        finally:
            db.close()


async def _ticker() -> None:
    await asyncio.sleep(60)
    while True:
        await asyncio.to_thread(_tick_once)
        await asyncio.sleep(300)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    Base.metadata.create_all(bind=engine)  # արտադրության մեջ՝ Alembic միգրացիաներ
    if engine.dialect.name == "postgresql":  # Stars-ի charge_id-ն 128 նիշից երկար է լինում + նոր սյուներ
        for stmt in (
            "ALTER TABLE purchases ALTER COLUMN charge_id TYPE VARCHAR(255)",
            "ALTER TABLE purchases ADD COLUMN IF NOT EXISTS plan VARCHAR(16)",
            "ALTER TABLE purchases ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ",
            "ALTER TABLE duels ADD COLUMN IF NOT EXISTS c_started TIMESTAMPTZ",
            "ALTER TABLE duels ADD COLUMN IF NOT EXISTS o_started TIMESTAMPTZ",
        ):
            try:
                with engine.begin() as conn:
                    conn.exec_driver_sql(stmt)
            except Exception:
                pass
    app.state.answer_key = load_answer_key(settings.cases_dir)
    bot.register_webhook()
    task = asyncio.create_task(_ticker()) if engine.dialect.name == "postgresql" else None
    yield
    if task:
        task.cancel()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="ARMMEDQUIZBOT Leaderboard", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(leaderboard.router)
    app.include_router(score.router)
    app.include_router(plus.router)
    app.include_router(referral.router)
    app.include_router(report.router)
    app.include_router(admin.router)
    app.include_router(duels.router)
    app.include_router(league.router)
    app.include_router(progress.router)
    app.include_router(remind.router)
    app.include_router(channel.router)
    app.include_router(avatar.router)
    app.include_router(webauth.router)
    app.include_router(bot.router)

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/health/db")
    def health_db():
        """Ստուգում է նաև բազան (օգտագործվում է մոնիտորինգի համար. եթե ընկնի՝ 503)։"""
        from fastapi import HTTPException
        from sqlalchemy import text
        try:
            with engine.connect() as c:
                c.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(503, "db_down")
        return {"ok": True, "db": True}

    return app


app = create_app()
