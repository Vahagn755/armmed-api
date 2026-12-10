from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")

    total_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cases_solved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    streak_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_active_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Գաղտնիություն. true դեպքում օգտատերը չի երևում ընդհանուր աղյուսակում
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    solved: Mapped[list["SolvedCase"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    __table_args__ = (
        # արագացնում է Top-50-ը և rank հաշվարկը
        Index("ix_users_leaderboard", "is_hidden", "total_score", "cases_solved"),
    )


class SolvedCase(Base):
    """Յուրաքանչյուր քեյսի համար միավոր տրվում է միայն մեկ անգամ (կանխում է «ֆարմինգը»)։"""

    __tablename__ = "solved_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    solved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    user: Mapped[User] = relationship(back_populates="solved")

    __table_args__ = (UniqueConstraint("user_id", "case_id", name="uq_user_case"),)


class Purchase(Base):
    """Plus-ի գնում Telegram Stars-ով։ Plus ունի նա, ում telegram_id-ով առնվազն մեկ գրառում կա։"""

    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    charge_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)  # Telegram-ի վճարման id (կրկնությունից պաշտպանություն)
    stars: Mapped[int] = mapped_column(Integer, nullable=False)
    plan: Mapped[str | None] = mapped_column(String(16), nullable=True)  # 1m / 3m / 12m; NULL՝ հին «ընդմիշտ» գնում
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # NULL՝ առանց ժամկետի
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Gift(Base):
    """Նվիրված Plus. գնորդը վճարում է, ստանում է code, իսկ ընկերը այն ակտիվացնում է բոտի /start gift_<code> հղումով։"""

    __tablename__ = "gifts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    plan: Mapped[str] = mapped_column(String(16), nullable=False)  # 1m / 3m / 12m
    buyer_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    charge_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    stars: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    redeemed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Duel(Base):
    """Դուել ընկերոջ հետ. նույն 5 քեյսը, հաղթում է ավելի շատ ճիշտ պատասխանողը (հավասարության դեպքում՝ ավելի արագը)։"""

    __tablename__ = "duels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    case_ids: Mapped[str] = mapped_column(String(512), nullable=False)  # ստորակետերով բաժանված
    creator_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    creator_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    opp_id: Mapped[int | None] = mapped_column(BigInteger, index=True, nullable=True)
    opp_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    c_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    c_time: Mapped[int | None] = mapped_column(Integer, nullable=True)
    o_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    o_time: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    c_started: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # երբ ստեղծողը սկսեց լուծել (սերվերի ժամանակ)
    o_started: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Progress(Base):
    """Օգտատիրոջ առաջընթացը (XP, լուծված քեյսեր, մեդալներ, շարք)՝ որպեսզի նույնը լինի բոլոր սարքերում։"""

    __tablename__ = "progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    data: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class LicPurchase(Base):
    """Լիցենզիայի քննության մեկ ուղղության մեկանգամյա գնում (Telegram Stars)։ spec՝ օր. 'family', 'trauma'։"""

    __tablename__ = "lic_purchases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    spec: Mapped[str] = mapped_column(String(32), nullable=False)
    charge_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    stars: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("telegram_id", "spec", name="uq_lic_user_spec"),)


class CaseAttempt(Base):
    """Քեյսի առաջին փորձը։ Միավորը տրվում է միայն եթե առաջին փորձն է ճիշտ (կանխում է 4 տարբերակները հերթով փորձելով «ֆարմինգը»)։"""

    __tablename__ = "case_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    __table_args__ = (UniqueConstraint("user_id", "case_id", name="uq_attempt_user_case"),)


class Reminder(Base):
    """Օրական հիշեցման համաձայնություն (opt-in)։"""

    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sent: Mapped[date | None] = mapped_column(Date, nullable=True)


class WebLogin(Base):
    """Կայք-հավելվածի (PWA) մուտք Telegram-ով. հավելվածը ստեղծում է code, օգտատերը հաստատում է բոտում, հավելվածը ստանում է նիստի token։"""

    __tablename__ = "web_logins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # լրացվում է բոտում հաստատելուց հետո
    consumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WebSession(Base):
    __tablename__ = "web_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)  # պահվում է միայն sha256-ը
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ChannelPost(Base):
    """Ալիքում օրական հրապարակված քվիզ-հարցումներ (կրկնություն չլինի, մեկ ժամի համար՝ մեկ գրառում)։"""

    __tablename__ = "channel_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slot_date: Mapped[date] = mapped_column(Date, nullable=False)
    slot_hour: Mapped[int] = mapped_column(Integer, nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    __table_args__ = (UniqueConstraint("slot_date", "slot_hour", name="uq_channel_slot"),)


class Referral(Base):
    """Ընկերոջ հրավեր. 1 հրավիրող՝ առավելագույնը 1 պարգևատրվող հրավեր, 1 հրավիրված՝ առավելագույնը 1 անգամ։
    status՝ pending (սպասում է 10 պատասխանի) / rewarded / void (կանոնները չբավարարեցին)։"""

    __tablename__ = "referrals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    referrer_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)   # Telegram ID
    invited_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    rewarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Report(Base):
    """Օգտատիրոջ նշումը՝ «այս քեյսի պատասխանը/հարցը սխալ է կամ կասկածելի է»։ Մեկ մարդ՝ մեկ քեյսի համար մեկ նշում։"""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("telegram_id", "case_id", name="uq_report_user_case"),)


class DiagMiss(Base):
    """«Ախտորոշում» խաղում գրված, բայց չճանաչված պատասխանները՝ որպեսզի ավելացնենք պակաս անունները։"""

    __tablename__ = "diag_misses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    dx: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    text: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class UsageDay(Base):
    """Օրական՝ ով որ բաժինն է բացել (հաշվիչ՝ օգտատեր+բաժին+օր)։"""

    __tablename__ = "usage_days"
    __table_args__ = (UniqueConstraint("telegram_id", "act", "day", name="uq_usage_user_act_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    act: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    n: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class PharmRoom(Base):
    """Դեղատան մրցույթ՝ մեկ հղում, շատ մասնակից, 1 րոպե, նույն դեղերը (seed)։"""

    __tablename__ = "pharm_rooms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    creator_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    creator_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PharmRoomEntry(Base):
    __tablename__ = "pharm_room_entries"
    __table_args__ = (UniqueConstraint("room_id", "telegram_id", name="uq_room_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    room_id: Mapped[int] = mapped_column(Integer, ForeignKey("pharm_rooms.id", ondelete="CASCADE"), index=True, nullable=False)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wrong: Mapped[int | None] = mapped_column(Integer, nullable=True)
