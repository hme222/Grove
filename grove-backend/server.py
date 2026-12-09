from fastapi import FastAPI, APIRouter, HTTPException, Depends, UploadFile, File, Form, Query, Response, Request, BackgroundTasks
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import hmac
from starlette.concurrency import run_in_threadpool
import logging
import re
import uuid
from datetime import datetime, timezone, timedelta, date
from typing import List, Optional, Dict, Literal
from pydantic import BaseModel, Field, EmailStr, field_validator, model_validator
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from auth import (
    hash_password, verify_password, create_access_token, create_refresh_token,
    decode_access_token, decode_refresh_token, get_current_user, get_optional_user,
    create_file_token, decode_file_token
)
import rate_limit
import security_log
from env_mode import is_production
from common_passwords import is_common as is_common_password
import auth as auth_module

logging.getLogger("uvicorn.access").addFilter(security_log.RedactFileToken())

_header_user = get_current_user  # reads and checks the token; the wrappers below also check the account


SUSPENDED_MESSAGE = "This account has been suspended. Write to support@floragrove.app if you think that is a mistake."


async def get_current_user(request: Request) -> dict:
    """The signed-in user. Beyond the token itself, the account must still exist and its token_version must match,
    so a password reset, signing out everywhere or an email change ends access tokens as well as refresh tokens."""
    payload = await _header_user(request)
    user = await db.users.find_one({"id": payload.get("user_id")}, {"_id": 0, "token_version": 1, "id": 1, "suspended": 1})
    if not user or payload.get("tv", 0) != user.get("token_version", 0):
        raise HTTPException(status_code=401, detail="Session ended. Please sign in again.")
    if user.get("suspended"):
        raise HTTPException(status_code=403, detail=SUSPENDED_MESSAGE)
    return payload


async def get_optional_user(request: Request) -> Optional[dict]:
    try:
        return await get_current_user(request)
    except HTTPException:
        return None

from storage import init_storage, put_object, get_object, generate_storage_path, owns_path
import storage as storage_mod
import account_deletion
import moderation
import content_filter
from room_light import light_fit, normalize_light
from species_lookup import lookup as species_lookup_value, name_index as species_name_index, search_query as species_search_query
from ai_service import (
    suggest_watering_schedule, generate_plant_biography, generate_plant_personality,
    call_claude, call_claude_vision, parse_json_response,
    summarize_species_performance,
)
import ai_service
from hardiness_zones import (
    lookup_zone, hemisphere_for_zip, USDA_DESCRIPTIONS, RHS_DESCRIPTIONS,
    US_ZIP_PREFIX_TO_ZONE, UK_POSTCODE_AREA_TO_RHS,
)
from seed import apply_sourced_safety, seed_database
from curated_species import CURATED_SPECIES
from species_safety import scrub_species, shown_safety_text, shown_toxicity
import missions as missions_mod
import soil_check as soil_check_mod
import schedule_tuning
import check_ins as check_ins_mod
import notification_policy
import tracks as tracks_mod
import auth_flow
import input_limits as limits
import sso as sso_mod
import nook as nook_mod
import nook_service
import light as light_mod
import light_service
import secrets
import base64

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ.get('DB_NAME', 'grove_db')]

def docs_settings(env=os.environ) -> dict:
    """The interactive API docs map every route, so a deployed server doesn't serve them."""
    return {"docs_url": None, "redoc_url": None, "openapi_url": None} if is_production(env) else {}


app = FastAPI(title="Grove API", **docs_settings())


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    # Echo what was wrong, but never the submitted value: it can be raw upload bytes that cannot be JSON-encoded.
    errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
api_router = APIRouter(prefix="/api")

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ============ HELPERS ============

def serialize_doc(doc):
    if doc is None:
        return None
    if '_id' in doc:
        del doc['_id']
    for key, value in doc.items():
        if isinstance(value, datetime):
            doc[key] = value.isoformat()
        elif isinstance(value, date):
            doc[key] = value.isoformat()
    return doc

CARE_ACTION_MINUTES = {
    'water': 2, 'mist': 1, 'feed': 3, 'repot': 20, 'prune': 10,
    'propagate': 15, 'photo': 1, 'note': 1, 'top_up': 1,
    'change_water': 3, 'flush': 5, 'add_nutrients': 3
}

def watered_recently(plant: dict, now: datetime, hours: int = 12) -> bool:
    last_raw = plant.get('last_watered_at')
    if not (isinstance(last_raw, str) and last_raw):
        return False
    try:
        last = datetime.fromisoformat(last_raw)
    except ValueError:
        return False
    if not last.tzinfo:
        last = last.replace(tzinfo=timezone.utc)
    return timedelta(0) <= now - last < timedelta(hours=hours)


def calculate_plant_status(plant: dict) -> str:
    if plant.get('grow_medium') in ('propagation_jar', 'water'):
        return 'propagating'
    next_due = plant.get('next_water_due')
    if not next_due:
        return 'healthy'
    if isinstance(next_due, str):
        try:
            next_due = datetime.fromisoformat(next_due)
        except (ValueError, TypeError):
            return 'healthy'
    now = datetime.now(timezone.utc)
    if not next_due.tzinfo:
        next_due = next_due.replace(tzinfo=timezone.utc)
    days_until = (next_due - now).total_seconds() / 86400
    # A plant watered in the last 12 hours is not asking for water again, even on a one-day schedule
    # (otherwise it stays on Today after the tap and can be logged again and again).
    if days_until >= -1 and watered_recently(plant, now):
        return 'healthy'
    if days_until < -1:
        return 'urgent'
    elif days_until < 1:
        return 'needs_water'
    return 'healthy'


def compute_status_reason(plant: dict, status: str) -> str:
    """Phase 14 Part 4.4 — every urgent/needs_water status carries a human reason."""
    if status == 'propagating':
        return 'In water — soil-moisture rules do not apply.'
    nd_raw = plant.get('next_water_due')
    lw_raw = plant.get('last_watered_at')
    freq = plant.get('watering_frequency_days') or 7
    try:
        now = datetime.now(timezone.utc)
        if isinstance(nd_raw, str) and nd_raw:
            nd = datetime.fromisoformat(nd_raw)
            if not nd.tzinfo:
                nd = nd.replace(tzinfo=timezone.utc)
            overdue_days = int((now - nd).total_seconds() / 86400)
        else:
            overdue_days = 0
        last_days = None
        if isinstance(lw_raw, str) and lw_raw:
            lw = datetime.fromisoformat(lw_raw)
            if not lw.tzinfo:
                lw = lw.replace(tzinfo=timezone.utc)
            last_days = int((now - lw).total_seconds() / 86400)
    except Exception:
        overdue_days, last_days = 0, None

    if status == 'urgent':
        # Gentle check-in wording (2026 survey). The card already shows days since watering.
        if last_days is not None and last_days >= 1:
            return f"It's on a {freq}-day schedule, so the soil may be dry by now."
        return f"About {max(1, overdue_days)} days past its {freq}-day schedule. The soil may be dry."
    if status == 'needs_water':
        return f"Soil-dry estimate based on your {freq}-day watering pattern."
    return ""

async def record_check_in(user_id: str, kind: str):
    """Count today as a weekly check-in (lesson, photo). Care logs are read directly."""
    await check_ins_mod.record_check_in(db, user_id, kind)


def compute_health_breakdown(plant: dict, recent_logs: list) -> dict:
    """6-factor explainable plant health breakdown. Each factor 0-100.
    Final score = weighted average. Returns factors, tips, and total."""
    now = datetime.now(timezone.utc)
    factors = []
    tips = []

    # 1. Watering recency — how close to / past due
    freq = plant.get('watering_frequency_days') or 7
    last = plant.get('last_watered_at')
    try:
        last_dt = datetime.fromisoformat(last) if isinstance(last, str) else None
    except Exception:
        last_dt = None
    if last_dt:
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        days_since = (now - last_dt).total_seconds() / 86400.0
        ratio = days_since / max(freq, 1)
        if ratio <= 1.0:
            recency_score = 100
        elif ratio <= 1.3:
            recency_score = 80
        elif ratio <= 1.7:
            recency_score = 55
        elif ratio <= 2.2:
            recency_score = 30
        else:
            recency_score = 10
    else:
        recency_score = 50
        tips.append("Log a recent watering to anchor this plant's rhythm.")
    factors.append({
        "key": "watering_recency",
        "label": "Watering recency",
        "score": int(recency_score),
        "weight": 25,
    })
    if recency_score < 70:
        tips.append("Water when this plant comes due to lift the recency factor.")

    # 2. Schedule consistency — recent care cadence
    water_logs = [l for l in recent_logs if l.get('action') == 'water']
    if len(water_logs) >= 3:
        consistency = 95
    elif len(water_logs) == 2:
        consistency = 75
    elif len(water_logs) == 1:
        consistency = 55
    else:
        consistency = 35
        tips.append("Build a cadence — 2-3 logged waterings strengthens consistency.")
    factors.append({
        "key": "schedule_consistency",
        "label": "Schedule consistency",
        "score": consistency,
        "weight": 20,
    })

    # 3. Care variety — different action types
    action_types = {l.get('action') for l in recent_logs if l.get('action')}
    variety_score = min(100, 40 + len(action_types) * 15)
    factors.append({
        "key": "care_variety",
        "label": "Care variety",
        "score": variety_score,
        "weight": 10,
    })
    if variety_score < 80:
        tips.append("Mix in fertilizing, pruning, or misting logs for well-rounded care.")

    # 4. Grow medium match
    medium_score = 85 if plant.get('grow_medium') else 60
    factors.append({
        "key": "grow_medium",
        "label": "Grow medium",
        "score": medium_score,
        "weight": 10,
    })
    if not plant.get('grow_medium'):
        tips.append("Set a grow medium so care suggestions can align with it.")

    # 5. Notes & observations — user engagement with the plant
    notes_present = 1 if (plant.get('notes') or '').strip() else 0
    note_logs = len([l for l in recent_logs if (l.get('notes') or '').strip()])
    engagement = min(100, 40 + notes_present * 25 + note_logs * 10)
    factors.append({
        "key": "observations",
        "label": "Observations & notes",
        "score": engagement,
        "weight": 15,
    })
    if engagement < 80:
        tips.append("Add notes when you log care — short observations compound.")

    # 6. Archive/vitality — if archived, cap at 40
    vitality = 100 if not plant.get('is_archived') else 40
    factors.append({
        "key": "vitality",
        "label": "Vitality",
        "score": vitality,
        "weight": 20,
    })

    total_weight = sum(f['weight'] for f in factors)
    total_score = int(round(sum(f['score'] * f['weight'] for f in factors) / max(total_weight, 1)))

    return {
        "total_score": total_score,
        "factors": factors,
        "tips": tips[:4],  # keep it short
    }


async def check_and_award_badges(user_id: str):
    """Award any badges the account has now earned. A badge is a bonus, so it never turns an action that already
    saved into an error: a failure is logged and the caller carries on."""
    try:
        await _award_badges(user_id)
    except Exception:
        logger.exception("Awarding badges failed for user %s", user_id)


async def _award_badges(user_id: str):
    """Phase 14C.3.b — Earning logic for the top 60 highest-signal badges.

    All other badges in the 170-catalog ship as schema-only and are awarded
    via the admin grant endpoint. Idempotent: existing user_badges entries
    are not duplicated.
    """
    # Snapshot user state once.
    user = await db.users.find_one({"id": user_id}) or {}
    check_in_summary = await check_ins_mod.get_summary(db, user_id)

    # Care-log action counts (single aggregate query)
    pipeline = [
        {"$match": {"user_id": user_id}},
        {"$group": {"_id": "$action", "count": {"$sum": 1}}},
    ]
    action_counts = {row["_id"]: row["count"] async for row in db.care_logs.aggregate(pipeline)}

    plants_count = await db.plants.count_documents({"user_id": user_id, "is_archived": {"$ne": True}})
    bouquets_count = await db.bouquets.count_documents({"user_id": user_id})
    distinct_species = await db.plants.distinct("species_id", {"user_id": user_id, "species_id": {"$ne": None}})
    species_count = len([s for s in distinct_species if s])
    posts_count = await db.posts.count_documents({"user_id": user_id})
    kudos_given = await db.kudos.count_documents({"user_id": user_id})
    # Kudos received: count rows where post_id belongs to one of user's posts.
    user_post_ids = [p["id"] async for p in db.posts.find({"user_id": user_id}, {"id": 1})]
    kudos_received = 0
    if user_post_ids:
        kudos_received = await db.kudos.count_documents({"post_id": {"$in": user_post_ids}})
    grove_memberships = await db.grove_members.count_documents({"user_id": user_id})
    # Phase 14C.3.c — chat message count (excludes soft-deleted)
    chat_messages_sent = await db.grove_messages.count_documents({
        "user_id": user_id, "is_deleted": {"$ne": True}
    })
    swaps_completed = 0
    try:
        # Future-proofing: when a `swaps` collection ships in the swap-matching
        # epic, this will start awarding swap_first automatically.
        swaps_completed = await db.swaps.count_documents({
            "$or": [{"user_id": user_id}, {"requester_id": user_id}, {"recipient_id": user_id}],
            "status": "completed",
        })
    except Exception:
        swaps_completed = 0

    # Plant counts at health 100
    plants_at_100 = await db.plants.count_documents({
        "user_id": user_id, "is_archived": {"$ne": True}, "health_score": {"$gte": 100}
    })
    # Plant rescue: any plant where was_unhealthy AND now health >= 80
    rescued_plants = await db.plants.count_documents({
        "user_id": user_id, "is_archived": {"$ne": True},
        "was_unhealthy": True, "health_score": {"$gte": 80},
    })

    # Account age (UTC)
    age_days = 0
    try:
        created = datetime.fromisoformat((user.get("created_at") or "").replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - created).total_seconds() / 86400
    except Exception:
        age_days = 0

    # Tutorials seen — for light_reader and similar
    tutorials_seen = set(user.get("tutorials_seen") or [])

    # Existing badges set
    existing = await db.user_badges.find({"user_id": user_id}).to_list(500)
    existing_slugs = {b.get("badge_slug") for b in existing}

    to_award: list = []

    def maybe(slug: str, condition: bool):
        if condition and slug not in existing_slugs:
            to_award.append(slug)

    # --- Weekly check-ins (3). Reward checking, never watering volume. ---
    maybe("checkin_first", check_in_summary["total_check_ins"] >= 1)
    maybe("checkin_weeks_4", check_in_summary["weeks_goal_met"] >= 4)
    maybe("checkin_weeks_12", check_in_summary["weeks_goal_met"] >= 12)

    # --- Watering family (6) ---
    water_count = action_counts.get("water", 0)
    maybe("watering_first", water_count >= 1)
    maybe("watering_10",    water_count >= 10)
    maybe("watering_50",    water_count >= 50)
    maybe("watering_100",   water_count >= 100)
    maybe("watering_500",   water_count >= 500)
    maybe("watering_1000",  water_count >= 1000)

    # --- Fertilizing family (4) ---
    fert_count = action_counts.get("fertilize", 0)
    maybe("fert_first", fert_count >= 1)
    maybe("fert_25",    fert_count >= 25)
    maybe("fert_100",   fert_count >= 100)
    maybe("fert_500",   fert_count >= 500)

    # --- Repotting family (4) ---
    repot_count = action_counts.get("repot", 0)
    maybe("repot_first", repot_count >= 1)
    maybe("repot_5",     repot_count >= 5)
    maybe("repot_25",    repot_count >= 25)
    maybe("repot_50",    repot_count >= 50)

    # --- Pruning family (3) ---
    prune_count = action_counts.get("prune", 0)
    maybe("prune_first", prune_count >= 1)
    maybe("prune_25",    prune_count >= 25)
    maybe("prune_100",   prune_count >= 100)

    # --- Propagation family (5) ---
    prop_count = action_counts.get("propagate", 0)
    maybe("prop_first", prop_count >= 1)
    maybe("prop_5",     prop_count >= 5)
    maybe("prop_25",    prop_count >= 25)
    maybe("prop_50",    prop_count >= 50)
    maybe("prop_100",   prop_count >= 100)

    # --- Health (1) + plant rescue (1) ---
    maybe("health_hero",  plants_at_100 >= 5)
    maybe("plant_rescue", rescued_plants >= 1)

    # --- Plant counts (7) ---
    maybe("plant_first",                  plants_count >= 1)
    maybe("plant_5",                      plants_count >= 5)
    maybe("plant_collector_bronze",       plants_count >= 10)
    maybe("plant_collector_silver",       plants_count >= 25)
    maybe("plant_collector_gold",         plants_count >= 50)
    maybe("plant_collector_platinum",     plants_count >= 100)
    maybe("plant_collector_legendary",    plants_count >= 200)

    # --- Bouquet counts (6) ---
    maybe("bouquet_first",                  bouquets_count >= 1)
    maybe("bouquet_5",                      bouquets_count >= 5)
    maybe("bouquet_collector_bronze",       bouquets_count >= 10)
    maybe("bouquet_collector_silver",       bouquets_count >= 25)
    maybe("bouquet_collector_gold",         bouquets_count >= 50)
    maybe("bouquet_collector_platinum",     bouquets_count >= 100)

    # --- Species variety (4) ---
    maybe("species_5",  species_count >= 5)
    maybe("species_10", species_count >= 10)
    maybe("species_25", species_count >= 25)
    maybe("species_50", species_count >= 50)

    # --- Community (5) ---
    maybe("post_first",            posts_count >= 1)
    maybe("post_10",               posts_count >= 10)
    maybe("kudos_given_first",     kudos_given >= 1)
    maybe("kudos_received_first",  kudos_received >= 1)
    maybe("grove_joined_first",    grove_memberships >= 1)
    # Phase 14C.3.c — chat firsts
    maybe("grove_chat_first",      chat_messages_sent >= 1)
    maybe("grove_chat_50",         chat_messages_sent >= 50)

    # --- Swaps (1) ---
    maybe("swap_first", swaps_completed >= 1)

    # --- Tutorial (1) ---
    maybe("light_reader", light_reader_earned(tutorials_seen))

    # --- Time milestones (3) ---
    maybe("grove_1_month",  age_days >= 30)
    maybe("grove_6_months", age_days >= 180)
    maybe("grove_1_year",   age_days >= 365)

    # NOTE: verified_user is awarded directly by the verification flow
    # (Phase 14C.3.a) and not auto-awarded here.

    # --- Persist ---
    if not to_award:
        return
    for slug in to_award:
        badge = await db.badges.find_one({"slug": slug})
        if not badge:
            continue
        await db.user_badges.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "badge_id": badge["id"],
            "badge_slug": slug,
            "earned_at": datetime.now(timezone.utc).isoformat(),
        })

async def get_user_stats(user_id: str) -> dict:
    total_plants = await db.plants.count_documents({"user_id": user_id, "is_archived": {"$ne": True}})
    active_plants = await db.plants.count_documents({"user_id": user_id, "is_archived": {"$ne": True}})
    past_plants_count = await db.plants.count_documents({"user_id": user_id, "is_archived": True})
    total_care_logs = await db.care_logs.count_documents({"user_id": user_id})
    propagation_count = await db.care_logs.count_documents({"user_id": user_id, "action": "propagate"})
    care_logs = await db.care_logs.find({"user_id": user_id}).to_list(10000)
    estimated_minutes = sum(CARE_ACTION_MINUTES.get(log.get('action', ''), 1) for log in care_logs)
    check_in_summary = await check_ins_mod.get_summary(db, user_id)
    # Tier + plant-count gate for advanced analytics (Pro tier + 10+ plants)
    user_doc = await db.users.find_one({"id": user_id})
    tier = (user_doc or {}).get('tier', 'free')
    show_advanced_analytics = tier in ['pro', 'florist_pro'] and total_plants >= 10
    # Thriving rate: positive phrasing instead of "survival rate"
    total_ever = total_plants + past_plants_count
    thriving_rate = int(round((total_plants / total_ever) * 100)) if total_ever > 0 else 100
    active_docs = await db.plants.find({"user_id": user_id, "is_archived": {"$ne": True}}, {"_id": 0}).to_list(500)
    # Same rule the Today list uses, so Progress and Today can never disagree.
    needing_water = sum(1 for p in active_docs if calculate_plant_status(p) in ('urgent', 'needs_water'))
    return {
        "plants_needing_water": needing_water,
        "plants_on_schedule": max(0, len(active_docs) - needing_water),
        "total_plants": total_plants, "active_plants": active_plants,
        "past_plants_count": past_plants_count,
        "total_care_logs": total_care_logs,
        "estimated_care_hours": round(estimated_minutes / 60, 1),
        "propagation_count": propagation_count,
        "thriving_rate": thriving_rate,
        "swap_count": 0, "bouquet_count": 0,
        "check_ins": check_in_summary,
        "show_advanced_analytics": show_advanced_analytics,
        "tier": tier,
    }

# ============ AUTH ROUTES ============

def _password_within_72_bytes(v: str) -> str:
    if len(v.encode('utf-8')) > limits.MAX_PASSWORD_BYTES:
        raise ValueError(f'Use a password of at most {limits.MAX_PASSWORD_BYTES} bytes (about {limits.MAX_PASSWORD_BYTES} letters; accented letters and emoji take more).')
    if is_common_password(v):
        raise ValueError('That password is too common. Try a few unrelated words, or a longer one.')
    return v


class RegisterInput(BaseModel):
    username: Optional[str] = Field(None, max_length=limits.MAX_USERNAME)  # left out by the sign-up flow: made from the email
    email: str
    password: str = Field(min_length=8, max_length=limits.MAX_PASSWORD)
    display_name: Optional[str] = Field(None, max_length=60)

    @field_validator('password')
    @classmethod
    def _password_fits(cls, v: str) -> str:
        return _password_within_72_bytes(v)

    @field_validator('email')
    @classmethod
    def _email_shape(cls, v: str) -> str:
        v = v.strip()
        if not limits.looks_like_email(v):
            raise ValueError('That email doesn’t look right.')
        return v

class LoginInput(BaseModel):
    email: str = Field(max_length=limits.MAX_EMAIL)
    password: str = Field(max_length=limits.MAX_PASSWORD)

class RefreshInput(BaseModel):
    refresh_token: str

@api_router.post("/auth/register", dependencies=[Depends(rate_limit.by_ip("register", rate_limit.REGISTER_IP))])
async def register(input: RegisterInput):
    content_filter.check(input.display_name, "profile_display_name", "new account")
    return await _register_account(input)


async def _unused_username(email: str) -> str:
    attempt = 0
    name = auth_flow.username_from_email(email, attempt)
    while await db.users.find_one({"username": name}):
        attempt += 1
        name = auth_flow.username_from_email(email, attempt)
    return name


def _normalize_email(value) -> str:
    """Addresses are compared without regard to case or stray spaces, and stored in lowercase."""
    return str(value).strip().lower()


async def _find_user_by_email(typed) -> Optional[dict]:
    """The account for an address typed in any case. New accounts are stored in lowercase, so that is tried first.
    An older account stored with capitals is found by a case-insensitive match, which is why signup and email
    change use this too: otherwise 'maya@x.com' could be registered beside an existing 'Maya@x.com'."""
    lower = str(typed).strip().lower()
    user = await db.users.find_one({"email": lower})
    if not user:
        user = await db.users.find_one({"email": {"$regex": f"^{re.escape(lower)}$", "$options": "i"}})
    return user


# A password check against this takes as long as a real one, so an unknown email can't be told apart by speed.
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-password")


def _own_account(user: dict) -> dict:
    """The account as its owner is shown it: no password hash, no provider ids, and which providers it signs in with."""
    out = {k: v for k, v in user.items()
           if k not in ('password_hash', '_id') and not (k.startswith('sso_') and k.endswith('_sub'))}
    out['sign_in_providers'] = [p for p in ('google', 'apple') if user.get(f'sso_{p}_sub')]
    return out


async def _register_account(input: RegisterInput, sso_provider: Optional[str] = None):
    input.email = _normalize_email(input.email)
    if not input.username:
        input.username = await _unused_username(input.email)
    if await _find_user_by_email(input.email):
        raise HTTPException(status_code=400, detail="Email already registered")
    if await db.users.find_one({"username": input.username}):
        raise HTTPException(status_code=400, detail="Username already taken")
    user_id = str(uuid.uuid4())
    user = {
        "id": user_id, "username": input.username, "email": input.email,
        "password_hash": hash_password(input.password),
        "display_name": (input.display_name or "").strip(),  # what they asked to be called, never guessed from the email
        "bio": "", "avatar_url": "", "location": "",
        "profile_public": False, "care_public": False,
        "collection_public": True, "streak_public": True,
        "tier": "free", "onboarding_complete": False,
        "is_florist": False, "studio_name": "", "studio_location": "", "portfolio_public": False,
        "first_care_celebrated": False,
        "first_session_banner_dismissed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    # Only with the flag on does the account carry a confirmed flag; with it off the
    # document is exactly what it was before. A provider that vouches for the email counts as confirmed.
    if sso_provider:
        user["email_confirmed"] = True
        user["email_confirmed_at"] = datetime.now(timezone.utc).isoformat()
    elif auth_flow.email_verification_enabled():
        user["email_confirmed"] = False
        user["email_first_change_open"] = True  # one password-free "use a different email" try, see change_email
    await db.users.insert_one(user)
    await db.streaks.insert_one({
        "id": str(uuid.uuid4()), "user_id": user_id,
        "current_streak": 0, "longest_streak": 0,
        "last_log_date": None, "paused": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    })
    await db.user_unlocks.insert_one({
        "user_id": user_id, "swipe_unlocked": False,
        "social_feed_unlocked": False, "collection_showcase_unlocked": False,
        "swap_unlocked": False, "updated_at": datetime.now(timezone.utc).isoformat()
    })
    access_token = create_access_token(user_id, input.email)
    refresh_token = create_refresh_token(user_id)
    if not sso_provider and auth_flow.email_verification_enabled():
        # A sender that is down must not block sign-up: the screen offers "send again".
        try:
            await _send_confirmation(user)
        except Exception:
            logger.exception("Could not send the confirmation email at sign-up")
    user_safe = _own_account(user)
    return {"user": user_safe, "access_token": access_token, "refresh_token": refresh_token}

@api_router.post("/auth/login", dependencies=[Depends(rate_limit.by_ip("login", rate_limit.LOGIN_IP))])
async def login(input: LoginInput, request: Request):
    # Counted per email as well as per address, so one account can't be guessed at from many addresses. Only failed
    # tries count, so nobody can lock someone out of their own account by signing in to it, only by guessing at it.
    email_key = f"login:email:{input.email.strip().lower()}"
    rate_limit.check_failures(email_key, rate_limit.LOGIN_EMAIL)
    user = await _find_user_by_email(input.email)
    has_password = bool(user and user.get('password_hash'))
    password_ok = verify_password(input.password, user['password_hash'] if has_password else _DUMMY_PASSWORD_HASH)
    if not has_password or not password_ok:
        rate_limit.record_failure(email_key, rate_limit.LOGIN_EMAIL)
        security_log.event("auth.login.failure", logging.WARNING, email=security_log.mask_email(input.email), ip=rate_limit.client_ip(request))
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.get('suspended'):
        raise HTTPException(status_code=403, detail=SUSPENDED_MESSAGE)
    lowercase = user['email'].lower()
    if user['email'] != lowercase and not await db.users.find_one({"email": lowercase}):
        # An older account stored with capitals is tidied the first time it signs in.
        await db.users.update_one({"id": user['id']}, {"$set": {"email": lowercase}})
        user['email'] = lowercase
    access_token = create_access_token(user['id'], user['email'], user.get('token_version', 0))
    refresh_token = create_refresh_token(user['id'], user.get('token_version', 0))
    security_log.event("auth.login.success", user_id=user['id'], ip=rate_limit.client_ip(request))
    user_safe = serialize_doc(_own_account(user))
    return {"user": user_safe, "access_token": access_token, "refresh_token": refresh_token}

@api_router.post("/auth/refresh", dependencies=[Depends(rate_limit.by_ip("refresh", rate_limit.REFRESH_IP))])
async def refresh_token(input: RefreshInput):
    payload = decode_refresh_token(input.refresh_token)
    user = await db.users.find_one({"id": payload['user_id']})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if user.get('suspended'):
        raise HTTPException(status_code=403, detail=SUSPENDED_MESSAGE)
    # A password reset raises token_version, so a session that was open before it can't be refreshed.
    if payload.get('tv', 0) != user.get('token_version', 0):
        security_log.event("auth.refresh.rejected", logging.WARNING, user_id=user['id'], reason="session_ended")
        raise HTTPException(status_code=401, detail="Session ended. Please sign in again.")
    access_token = create_access_token(user['id'], user['email'], user.get('token_version', 0))
    new_refresh = create_refresh_token(user['id'], user.get('token_version', 0))
    return {"access_token": access_token, "refresh_token": new_refresh}

# Testing bypass endpoint
@api_router.post("/auth/test-login")
async def test_login():
    """Bypass login for local testing - creates/gets a test user.

    Off unless ENABLE_TEST_LOGIN=1 is set in the server's environment (never set it on a deployed server):
    without the flag the route does not exist, so nobody can get a session without credentials."""
    if os.environ.get("ENABLE_TEST_LOGIN", "").strip() != "1" or is_production():
        # Even with the flag set by mistake, a production server never offers a sign-in without credentials.
        raise HTTPException(status_code=404, detail="Not found")
    test_email = "test@grove.app"
    user = await db.users.find_one({"email": test_email})
    if not user:
        user_id = str(uuid.uuid4())
        user = {
            "id": user_id, "username": "testuser", "email": test_email,
            "password_hash": hash_password(secrets.token_urlsafe(24)),
            "display_name": "Test Grower", "bio": "Testing Grove",
            "avatar_url": "", "location": "Portland, OR",
            "profile_public": True, "care_public": True,
            "collection_public": True, "streak_public": True,
            "tier": "pro", "onboarding_complete": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        await db.users.insert_one(user)
        await db.streaks.insert_one({
            "id": str(uuid.uuid4()), "user_id": user_id,
            "current_streak": 5, "longest_streak": 15,
            "last_log_date": datetime.now(timezone.utc).date().isoformat(),
            "paused": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat()
        })
        await db.user_unlocks.insert_one({
            "user_id": user_id, "swipe_unlocked": False,
            "social_feed_unlocked": True, "collection_showcase_unlocked": False,
            "swap_unlocked": False, "updated_at": datetime.now(timezone.utc).isoformat()
        })
    access_token = create_access_token(user['id'], user['email'], user.get('token_version', 0))
    refresh_token = create_refresh_token(user['id'], user.get('token_version', 0))
    user_safe = serialize_doc(_own_account(user))
    return {"user": user_safe, "access_token": access_token, "refresh_token": refresh_token}


# ============ EMAIL CONFIRMATION + SSO (off unless the flags in auth_flow.py are on) ============

@api_router.get("/auth/config")
async def auth_config():
    """Which optional sign-up pieces are on. The screens draw nothing for a piece that is off."""
    return auth_flow.public_config()


async def _send_confirmation(user: dict) -> str:
    """Make a fresh single-use link for this user's current email and send it."""
    raw, hashed = auth_flow.new_token()
    now = datetime.now(timezone.utc).isoformat()
    await db.email_tokens.insert_one({
        "token_hash": hashed, "user_id": user["id"], "email": user["email"],
        "expires_at": auth_flow.expiry(), "used_at": None, "created_at": now,
    })
    await db.users.update_one({"id": user["id"]}, {"$set": {"email_confirmation_sent_at": now}})
    return auth_flow.send_confirmation_email(user["email"], auth_flow.confirmation_link(raw))


def _require_verification_on():
    if not auth_flow.email_verification_enabled():
        raise HTTPException(status_code=404, detail="Not found")


@api_router.post("/auth/email/send")
async def resend_confirmation(current_user: dict = Depends(get_current_user)):
    _require_verification_on()
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.get("email_confirmed"):
        return {"sent": False, "already_confirmed": True}
    wait = auth_flow.seconds_until_resend(user.get("email_confirmation_sent_at"))
    if wait:
        raise HTTPException(status_code=429, detail=f"We just sent one. You can ask again in {wait} seconds.")
    try:
        await _send_confirmation(user)
    except Exception:
        logger.exception("Could not send the confirmation email")
        raise HTTPException(status_code=502, detail="We couldn't send that email. Try again in a minute.")
    return {"sent": True}


class ForgotPasswordBody(BaseModel):
    email: str = Field(max_length=limits.MAX_EMAIL)


class ResetPasswordBody(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=limits.MAX_PASSWORD)

    @field_validator('password')
    @classmethod
    def _password_fits(cls, v: str) -> str:
        return _password_within_72_bytes(v)


@api_router.post("/auth/password/forgot", dependencies=[Depends(rate_limit.by_ip("forgot", rate_limit.FORGOT_IP))])
async def forgot_password(body: ForgotPasswordBody):
    """Ask for a reset link. The answer is the same whether or not the address has an account, so this can't
    be used to find out who has one. A repeat within a minute is quietly skipped."""
    answer = {"sent": True}
    email = _normalize_email(body.email)
    user = await _find_user_by_email(email) if limits.looks_like_email(email) else None
    if not user or not user.get("password_hash"):
        return answer
    if auth_flow.seconds_until_resend(user.get("password_reset_sent_at")):
        return answer
    raw, hashed = auth_flow.new_token()
    now = datetime.now(timezone.utc).isoformat()
    await db.password_reset_tokens.insert_one({
        "token_hash": hashed, "user_id": user["id"],
        "expires_at": auth_flow.reset_expiry(), "used_at": None, "created_at": now,
    })
    await db.users.update_one({"id": user["id"]}, {"$set": {"password_reset_sent_at": now}})
    try:
        auth_flow.send_password_reset_email(user["email"], auth_flow.reset_link(raw))
    except Exception:
        logger.exception("Could not send the password reset email")
    return answer


@api_router.post("/auth/password/reset", dependencies=[Depends(rate_limit.by_ip("reset", rate_limit.RESET_IP))])
async def reset_password(body: ResetPasswordBody):
    """Open from the link in the email. Needs no sign-in. A link works once."""
    invalid = HTTPException(status_code=400, detail="This link has expired or was already used. Ask for a new one.")
    record = await db.password_reset_tokens.find_one({"token_hash": auth_flow.hash_token(body.token)})
    if not record or record.get("used_at") or auth_flow.is_expired(record.get("expires_at")):
        raise invalid
    user = await db.users.find_one({"id": record["user_id"]})
    if not user:
        raise invalid
    now = datetime.now(timezone.utc).isoformat()
    # Use the link up in one step that only one request can win, so two at once can't both reset the password.
    won = await db.password_reset_tokens.update_one({"token_hash": record["token_hash"], "used_at": None}, {"$set": {"used_at": now}})
    if getattr(won, "matched_count", 1) == 0:
        raise invalid
    await db.password_reset_tokens.update_many({"user_id": user["id"], "used_at": None}, {"$set": {"used_at": now}})
    # Raising token_version ends every session that was open before the reset. $inc, so two resets can't overwrite
    # each other's count.
    await db.users.update_one({"id": user["id"]}, {
        "$set": {"password_hash": hash_password(body.password), "updated_at": now},
        "$inc": {"token_version": 1},
    })
    security_log.event("auth.password_reset.completed", user_id=user["id"])
    return {"reset": True}


class EmailConfirmBody(BaseModel):
    token: str


@api_router.post("/auth/email/confirm")
async def confirm_email(body: EmailConfirmBody):
    """Open from the link in the email. Needs no sign-in, so it works from the phone's mail app."""
    _require_verification_on()
    invalid = HTTPException(status_code=400, detail="This link has expired or was already used. Ask for a new one.")
    record = await db.email_tokens.find_one({"token_hash": auth_flow.hash_token(body.token or "")})
    if not record or record.get("used_at") or auth_flow.is_expired(record.get("expires_at")):
        raise invalid
    user = await db.users.find_one({"id": record["user_id"]})
    # A link for an address the person has since changed must not confirm the new one.
    if not user or user.get("email") != record.get("email"):
        raise invalid
    now = datetime.now(timezone.utc).isoformat()
    won = await db.email_tokens.update_one({"token_hash": record["token_hash"], "used_at": None}, {"$set": {"used_at": now}})
    if getattr(won, "matched_count", 1) == 0:
        raise invalid  # another request used this link first
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"email_confirmed": True, "email_confirmed_at": now, "email_first_change_open": False, "updated_at": now}},
    )
    return {"confirmed": True, "email": user["email"], "display_name": user.get("display_name")}


class EmailChangeBody(BaseModel):
    email: EmailStr
    current_password: Optional[str] = None


@api_router.post("/auth/email/change")
async def change_email(body: EmailChangeBody, current_user: dict = Depends(get_current_user)):
    """"Use a different email": swap the address and send a new link."""
    _require_verification_on()
    email = _normalize_email(body.email)
    current = await db.users.find_one({"id": current_user['user_id']})
    # Moving an address is how an account gets taken over, so it takes the password. The one exception is the
    # first-run "use a different email" step, while the address is still waiting for its first confirmation
    # (email_confirmed is explicitly False) and only once: the flag is set at sign-up and spent by the first change
    # or by confirming. A change leaves the address unconfirmed, so without the flag a second change would be free too.
    # An older account with no flag counts as confirmed.
    pending_first_confirmation = (
        bool(current) and current.get("email_confirmed") is False and current.get("email_first_change_open") is True
    )
    if current:
        # Every try is counted per account, free or not: a guess when a password is needed, a mail sent when not.
        rate_limit.check(f"emailchange:user:{current_user['user_id']}", rate_limit.EMAIL_CHANGE_USER)
    if current and not pending_first_confirmation:
        if not current.get("password_hash"):
            raise HTTPException(status_code=403, detail="This account signs in with Apple or Google, so its email can't be changed here.")
        if not body.current_password or not verify_password(body.current_password, current["password_hash"]):
            raise HTTPException(status_code=403, detail="Enter your current password to change your email.")
    other = await _find_user_by_email(email)
    if other and other.get("id") != current_user['user_id']:
        raise HTTPException(status_code=400, detail="That email is already registered")
    now = datetime.now(timezone.utc).isoformat()
    security_log.event("account.email_changed", user_id=current_user['user_id'],
                       old=security_log.mask_email((current or {}).get("email")), new=security_log.mask_email(email))
    # Moving the address ends every other session; this one is handed a fresh token below.
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {"email": email, "email_confirmed": False, "email_confirmation_sent_at": None,
                  "email_first_change_open": False, "updated_at": now},
         "$inc": {"token_version": 1}},
    )
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        await _send_confirmation(user)
    except Exception:
        logger.exception("Could not send the confirmation email after an email change")
        raise HTTPException(status_code=502, detail="We couldn't send that email. Try again in a minute.")
    return {
        "sent": True, "email": email,
        "access_token": create_access_token(user['id'], user['email'], user.get('token_version', 0)),
        "refresh_token": create_refresh_token(user['id'], user.get('token_version', 0)),
    }


@api_router.post("/auth/logout-all")
async def logout_all(current_user: dict = Depends(get_current_user)):
    """Sign out of every device, this one included: every access and refresh token issued so far stops working."""
    await db.users.update_one({"id": current_user['user_id']}, {"$inc": {"token_version": 1}})
    security_log.event("auth.logout_all", user_id=current_user['user_id'])
    return {"message": "Signed out everywhere"}


class SSOBody(BaseModel):
    id_token: str
    name: Optional[str] = None  # Apple only shares the name on the first sign-in


@api_router.post("/auth/sso/{provider}")
async def sso_sign_in(provider: str, body: SSOBody):
    enabled = {"google": auth_flow.sso_google_enabled, "apple": auth_flow.sso_apple_enabled}.get(provider)
    if enabled is None or not enabled():
        raise HTTPException(status_code=404, detail="Not found")
    try:
        claims = sso_mod.verify_id_token(provider, body.id_token)
    except sso_mod.SSOError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    identity_key = f"sso_{provider}_sub"
    user = await db.users.find_one({identity_key: claims["sub"]})
    if not user and claims["email"] and claims["email_verified"]:
        user = await _find_user_by_email(claims["email"])
        if user and user.get("email_confirmed") is not True:
            # Someone may have signed up with this address and a password of their own without ever owning the inbox,
            # so the provider's word is not enough to hand over that account. Never link it, and don't make a second
            # account with the same address either.
            security_log.event("auth.sso.link_refused", logging.WARNING, provider=provider, user_id=user["id"])
            raise HTTPException(status_code=409, detail={
                "code": "sso_account_exists",
                "message": "That email already has a FloraGrove account. Sign in with your email and password instead.",
            })
        if user:
            # Same person, same verified address, and an address that was confirmed: sign them in to their account.
            await db.users.update_one({"id": user["id"]}, {"$set": {identity_key: claims["sub"]}})
    if user and user.get('suspended'):
        raise HTTPException(status_code=403, detail=SUSPENDED_MESSAGE)
    is_new = False
    if not user:
        if not claims["email"] or not claims["email_verified"]:
            raise HTTPException(status_code=400, detail="That account has no verified email we can use.")
        # No password: the stored hash is of a random value nobody holds.
        created = await _register_account(
            RegisterInput(email=claims["email"], password=secrets.token_urlsafe(24),
                          display_name=(body.name or claims.get("name") or None)),
            sso_provider=provider,
        )
        await db.users.update_one({"id": created["user"]["id"]}, {"$set": {identity_key: claims["sub"]}})
        user = await db.users.find_one({"id": created["user"]["id"]})
        is_new = True
    access_token = create_access_token(user['id'], user['email'], user.get('token_version', 0))
    refresh_token = create_refresh_token(user['id'], user.get('token_version', 0))
    user_safe = serialize_doc(_own_account(user))
    return {"user": user_safe, "access_token": access_token, "refresh_token": refresh_token, "is_new": is_new}

# ============ USER ROUTES ============

def _tell_them_it_was_deleted(email: str) -> None:
    """After the response, so a slow or broken mail server can never hold up or undo a deletion. Nothing about the
    address goes in the log."""
    try:
        auth_flow.send_account_deleted_email(email)
    except Exception:
        logger.warning("The account-deleted email could not be sent")


class DeleteAccountBody(BaseModel):
    current_password: Optional[str] = Field(None, max_length=limits.MAX_PASSWORD)
    provider: Optional[str] = Field(None, pattern="^(google|apple)$")
    id_token: Optional[str] = Field(None, max_length=4000)  # a fresh Google or Apple sign-in, for accounts with no password


async def delete_user_files(user_id: str):
    await run_in_threadpool(storage_mod.delete_user_files, user_id)


# ============ BLOCKING AND REPORTING ============

@api_router.post("/users/{user_id}/block")
async def block_user(user_id: str, current_user: dict = Depends(get_current_user)):
    """Hide a person, and be hidden from them. Quiet: nothing tells them. Any swap in progress with them is cancelled."""
    me = current_user['user_id']
    if user_id == me:
        raise HTTPException(status_code=400, detail="You can't block yourself.")
    if not await db.users.find_one({"id": user_id}, {"_id": 0, "id": 1}):
        raise HTTPException(status_code=404, detail="Person not found")
    if not await db.blocks.find_one({"user_id": me, "blocked_id": user_id}):
        await db.blocks.insert_one({"id": str(uuid.uuid4()), "user_id": me, "blocked_id": user_id,
                                    "created_at": datetime.now(timezone.utc).isoformat()})
    now = datetime.now(timezone.utc).isoformat()
    await db.swaps.update_many(
        {"$or": [{"user_a": me, "user_b": user_id}, {"user_a": user_id, "user_b": me}],
         "status": {"$in": ["matched", "messaging", "confirmed"]}},
        {"$set": {"status": "cancelled", "updated_at": now}},
    )
    await db.swap_interests.delete_many(
        {"$or": [{"user_id": me, "owner_id": user_id}, {"user_id": user_id, "owner_id": me}], "status": "pending"})
    security_log.event("user.blocked", user_id=me, blocked_id=user_id)
    return {"blocked": True, "user_id": user_id}


@api_router.delete("/users/{user_id}/block")
async def unblock_user(user_id: str, current_user: dict = Depends(get_current_user)):
    await db.blocks.delete_many({"user_id": current_user['user_id'], "blocked_id": user_id})
    return {"blocked": False, "user_id": user_id}


@api_router.get("/users/me/blocks")
async def my_blocks(current_user: dict = Depends(get_current_user)):
    me = current_user['user_id']
    out = []
    async for b in db.blocks.find({"user_id": me}):
        person = await db.users.find_one({"id": b["blocked_id"]})
        if person:
            out.append({"user_id": person["id"], "username": person.get("username", ""),
                        "display_name": _shown(person, 'display_name', me), "blocked_at": b.get("created_at")})
    return {"blocked": out}


def _tell_support_about_report(report: dict) -> None:
    """After the response, so a slow or broken mail server can never hold up or lose a report. Nothing the report
    says goes in the log."""
    try:
        auth_flow.send_report_notice_email(report)
    except Exception:
        logger.warning("The report notice could not be emailed to support")


class ReportBody(BaseModel):
    target_type: Literal["post", "comment", "grove_message", "swap_message", "user", "grove"]
    target_id: str = Field(min_length=1, max_length=100)
    reason: Literal["spam", "harassment", "inappropriate", "unsafe", "impersonation", "other"]
    details: Optional[str] = Field(None, max_length=500)


async def _report_target(body: ReportBody, me: str):
    """Who wrote it and what it said, for something the reporter can actually see. Anything else is 'not found'."""
    if body.target_type == "post":
        post = await _post_visible_or_404(body.target_id, me)
        return post['user_id'], (post.get('caption') or '')
    if body.target_type == "comment":
        comment = await db.comments.find_one({"id": body.target_id})
        if not comment:
            raise HTTPException(status_code=404, detail="Not found")
        await _post_visible_or_404(comment['post_id'], me)
        return comment['user_id'], (comment.get('body') or '')
    if body.target_type == "grove_message":
        message = await db.grove_messages.find_one({"id": body.target_id})
        if not message or message.get('is_deleted'):
            raise HTTPException(status_code=404, detail="Not found")
        await _require_grove_membership(message['grove_id'], me)
        return message['user_id'], (message.get('body') or '')
    if body.target_type == "swap_message":
        message = await db.swap_messages.find_one({"id": body.target_id})
        swap = message and await db.swaps.find_one({"id": message['swap_id'], "$or": [{"user_a": me}, {"user_b": me}]})
        if not message or not swap:
            raise HTTPException(status_code=404, detail="Not found")
        return message['sender_id'], (message.get('body') or '')
    if body.target_type == "grove":
        grove = await _grove_readable_or_404(body.target_id, me)
        return grove.get('created_by'), f"{grove.get('name', '')}\n{grove.get('description', '')}".strip()
    person = await db.users.find_one({"id": body.target_id}, {"_id": 0, "id": 1})
    if not person:
        raise HTTPException(status_code=404, detail="Not found")
    return person['id'], ''


@api_router.post("/reports")
async def create_report(body: ReportBody, background: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    """Tell us about a post, comment, message or person. It goes in a queue an admin works through. The answer carries the
    author's id so the screen can offer to block them."""
    me = current_user['user_id']
    rate_limit.check(f"report:user:{me}", rate_limit.REPORT_USER)
    author_id, snapshot = await _report_target(body, me)
    if author_id == me:
        raise HTTPException(status_code=400, detail="That one is yours, so there's nothing to report.")
    existing = await db.reports.find_one({"reporter_id": me, "target_type": body.target_type, "target_id": body.target_id, "status": "open"})
    if existing:
        return {"reported": True, "already_reported": True, "id": existing['id'], "user_id": author_id}
    report = {
        "id": str(uuid.uuid4()), "reporter_id": me, "target_type": body.target_type, "target_id": body.target_id,
        "target_user_id": author_id, "reason": body.reason, "details": (body.details or '').strip(),
        "snapshot": snapshot[:500],  # what it said when it was reported, kept even if it is edited or deleted
        "status": "open", "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.reports.insert_one(report)
    security_log.event("report.created", reporter_id=me, target_type=body.target_type, target_user_id=author_id, report_id=report['id'])
    background.add_task(_tell_support_about_report, dict(report))
    return {"reported": True, "already_reported": False, "id": report['id'], "user_id": author_id}


async def _require_admin(current_user: dict) -> dict:
    admin = await db.users.find_one({"id": current_user['user_id']})
    if not admin or not admin.get('is_admin'):
        _deny_admin(current_user)
    return admin


@api_router.get("/admin/reports")
async def admin_list_reports(status: Literal["open", "resolved"] = "open", current_user: dict = Depends(get_current_user)):
    await _require_admin(current_user)
    rows = await db.reports.find({"status": status}, {"_id": 0}).sort("created_at", 1).to_list(200)
    return {"reports": [serialize_doc(r) for r in rows]}


class ResolveReportBody(BaseModel):
    action: Literal["dismiss", "remove_content", "suspend_user"]
    note: Optional[str] = Field(None, max_length=500)


async def _remove_reported_content(report: dict):
    kind, target = report['target_type'], report['target_id']
    if kind == "post":
        for name in ("comments", "kudos", "reactions"):
            await getattr(db, name).delete_many({"post_id": target})
        await db.posts.delete_one({"id": target})
    elif kind == "comment":
        comment = await db.comments.find_one({"id": target})
        if comment:
            await db.comments.delete_one({"id": target})
            await db.posts.update_one({"id": comment['post_id']}, {"$inc": {"comment_count": -1}})
    elif kind == "grove_message":
        now = datetime.now(timezone.utc).isoformat()
        await db.grove_messages.update_one({"id": target}, {"$set": {"is_deleted": True, "deleted_by": "moderation", "deleted_at": now}})
    elif kind == "swap_message":
        await db.swap_messages.delete_one({"id": target})
    elif kind == "grove":
        # Hidden for everyone, not deleted: people's own posts and the evidence stay.
        await db.groves.update_one({"id": target}, {"$set": {"removed_by_moderation": True, "removed_at": datetime.now(timezone.utc).isoformat()}})


@api_router.post("/admin/reports/{report_id}/resolve")
async def admin_resolve_report(report_id: str, body: ResolveReportBody, current_user: dict = Depends(get_current_user)):
    admin = await _require_admin(current_user)
    report = await db.reports.find_one({"id": report_id})
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.get('status') != "open":
        raise HTTPException(status_code=409, detail="That report has already been dealt with.")
    now = datetime.now(timezone.utc).isoformat()
    target_user_id = report.get('target_user_id')
    if body.action == "remove_content":
        if report['target_type'] == "user":
            raise HTTPException(status_code=400, detail="A report about a person has no content to remove. Dismiss it or suspend the account.")
        await _remove_reported_content(report)
    elif body.action == "suspend_user":
        target = await db.users.find_one({"id": target_user_id})
        if not target:
            raise HTTPException(status_code=404, detail="Person not found")
        if target.get('is_admin') or target['id'] == admin['id']:
            raise HTTPException(status_code=400, detail="Admin accounts can't be suspended from here.")
        # Raising token_version ends every session they have; the flag stops a new sign-in.
        await db.users.update_one({"id": target['id']}, {"$set": {"suspended": True, "suspended_at": now}, "$inc": {"token_version": 1}})
    await db.reports.update_one({"id": report_id}, {"$set": {
        "status": "resolved", "action": body.action, "note": (body.note or '').strip(), "resolved_by": admin['id'], "resolved_at": now}})
    await db.admin_audit.insert_one({
        "id": str(uuid.uuid4()), "action": "resolve_report", "actor_id": admin['id'], "target_id": target_user_id,
        "before": {"status": "open"}, "after": {"action": body.action, "report_id": report_id, "target_type": report['target_type']}, "at": now,
    })
    security_log.event("admin.resolve_report", actor_id=admin['id'], report_id=report_id, action=body.action, target_user_id=target_user_id)
    return {"resolved": True, "action": body.action}


@api_router.get("/users/me/export")
async def export_my_plant_notes(current_user: dict = Depends(get_current_user)):
    """The person's own plants and care history in plain fields, to take with them. Nothing secret (no hash, tokens,
    provider ids, phone) and nothing of anyone else's. Photos are not included, only that care was logged."""
    user_id = current_user['user_id']
    rate_limit.check(f"export:user:{user_id}", rate_limit.EXPORT_USER)
    user = await db.users.find_one({"id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    plants = await db.plants.find({"user_id": user_id}, {"_id": 0}).to_list(2000)
    logs = await db.care_logs.find({"user_id": user_id}, {"_id": 0}).to_list(50000)
    by_plant: dict = {}
    for log in logs:
        by_plant.setdefault(log.get("plant_id"), []).append(log)
    out = []
    for plant in sorted(plants, key=lambda p: p.get("created_at") or ""):
        item = {
            "name": plant.get("nickname") or plant.get("common_name") or "",
            "species": plant.get("common_name") or "",
            "latin_name": plant.get("latin_name") or "",
            "room": plant.get("room") or "",
            "notes": plant.get("notes") or "",
            "added": plant.get("created_at") or "",
            "archived": bool(plant.get("is_archived")),
            "care": [
                {"action": l.get("action") or "", "date": l.get("logged_at") or l.get("created_at") or "", "notes": l.get("notes") or ""}
                for l in sorted(by_plant.get(plant.get("id"), []), key=lambda l: l.get("logged_at") or l.get("created_at") or "")
            ],
        }
        if plant.get("archive_reason"):
            item["archive_reason"] = plant["archive_reason"]
        out.append(item)
    security_log.event("account.exported", user_id=user_id, plants=len(out))
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {"username": user.get("username") or "", "display_name": user.get("display_name") or "",
                    "email": user.get("email") or "", "joined": user.get("created_at") or ""},
        "plants": out,
    }


@api_router.post("/users/me/delete")
async def delete_my_account(body: DeleteAccountBody, background: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    """Delete the signed-in person's account and their data, for good. It asks for the password again (or, for an account
    that signs in with Google or Apple, a fresh sign-in with it) so that a borrowed phone or a stolen token is not enough."""
    user_id = current_user['user_id']
    user = await db.users.find_one({"id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    rate_limit.check_failures(f"delete:user:{user_id}", rate_limit.DELETE_USER)
    refused = HTTPException(status_code=403, detail="We couldn't confirm it's you. Check your password and try again.")
    proven = bool(body.current_password) and bool(user.get("password_hash")) and verify_password(body.current_password, user["password_hash"])
    if not proven and body.provider and body.id_token:
        # An account made through Google or Apple holds a password nobody knows; a fresh sign-in with that provider counts.
        try:
            claims = sso_mod.verify_id_token(body.provider, body.id_token)
            known = user.get(f"sso_{body.provider}_sub")
            proven = bool(known) and hmac.compare_digest(str(known), str(claims.get("sub")))
        except sso_mod.SSOError:
            proven = False
    if not proven:
        rate_limit.record_failure(f"delete:user:{user_id}", rate_limit.DELETE_USER)
        security_log.event("account.delete_refused", logging.WARNING, user_id=user_id)
        raise refused
    try:
        await account_deletion.delete_account(db, user_id, user.get("email") or "", delete_user_files)
    except Exception:
        logger.exception("Account deletion did not finish; the account is still there so it can be tried again")
        raise HTTPException(status_code=502, detail="We couldn't finish deleting your account. Nothing else changed. Try again in a minute.")
    security_log.event("account.deleted", user_id=user_id)
    if user.get("email"):
        background.add_task(_tell_them_it_was_deleted, user["email"])
    return {"deleted": True}


@api_router.get("/users/me")
async def get_me(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # Someone who already has plants has plainly started: don't send them back through first-run on sign-in.
    if user.get('onboarding_complete') is not True and await db.plants.count_documents({"user_id": user['id'], "is_archived": {"$ne": True}}) > 0:
        await db.users.update_one({"id": user['id']}, {"$set": {"onboarding_complete": True}})
        user['onboarding_complete'] = True
    user_safe = serialize_doc(_own_account(user))
    return user_safe

class UserUpdate(BaseModel):
    display_name: Optional[str] = Field(None, max_length=60)
    bio: Optional[str] = Field(None, max_length=500)
    location: Optional[str] = Field(None, max_length=100)
    profile_public: Optional[bool] = None
    care_public: Optional[bool] = None
    collection_public: Optional[bool] = None
    share_location_for_swap: Optional[bool] = None  # off unless the person turns it on
    streak_public: Optional[bool] = None
    onboarding_complete: Optional[bool] = None
    is_florist: Optional[bool] = None
    studio_name: Optional[str] = None
    studio_location: Optional[str] = None
    portfolio_public: Optional[bool] = None
    # Phase 13 — Settings → Preferences toggle
    prefer_manual_plant_entry: Optional[bool] = None
    # Phase 14A.2 — global 30-day tooltip window + section tutorials
    tooltips_enabled: Optional[bool] = None
    tooltips_dismissed: Optional[List[str]] = None
    tutorials_seen: Optional[List[str]] = None
    # Pip is the app's guide for everyone and is on unless turned off. The peeks are only his "need help?" visits.
    pip_enabled: Optional[bool] = None
    pip_peeks_enabled: Optional[bool] = None
    # Set once Pip has said hello (the onboarding screen or the first-visit card). Nothing of Pip's shows before this.
    pip_introduced: Optional[bool] = None
    # Phase 14C — location, hardiness zone, subscription, verification
    location_country: Optional[str] = None  # "US" | "UK" | etc.
    location_postcode: Optional[str] = None  # raw user input
    hardiness_zone: Optional[str] = None  # auto-derived OR manual override
    hardiness_zone_source: Optional[str] = None  # "zip-prefix" | "postcode-area" | "manual"
    hardiness_zone_system: Optional[str] = None  # "USDA" | "RHS"
    # Phase 14C.3 — verification flow (identity step)
    verification_phone: Optional[str] = None  # optional contact phone (never displayed publicly)
    # survey-2026 — Care tips: "simple" (exact step) or "detailed" (step + why)
    care_text_detail: Optional[Literal["simple", "detailed"]] = None
    # Do pets share the home? Pet owners see pet safety on their plants.
    has_pets: Optional[bool] = None
    show_daily_trivia: Optional[bool] = None
    # Which half of the world the person grows in. Seasons are reversed, so seasonal tips need it.
    # An empty string clears it (Undo of a location save that set it).
    hemisphere: Optional[Literal["north", "south", ""]] = None

@api_router.patch("/users/me")
async def update_me(input: UserUpdate, current_user: dict = Depends(get_current_user)):
    updates = {k: v for k, v in input.model_dump().items() if v is not None}
    if "display_name" in updates:
        updates["display_name"] = updates["display_name"].strip()
    for field in ("display_name", "bio"):
        content_filter.check(updates.get(field), f"profile_{field}", current_user['user_id'])
    # Phase 14C — auto-resolve hardiness zone if location changed but zone wasn't
    # explicitly provided. Manual `hardiness_zone` value always wins.
    location_changed = ('location_postcode' in updates) or ('location_country' in updates)
    if location_changed and 'hardiness_zone' not in updates:
        existing = await db.users.find_one({"id": current_user['user_id']}) or {}
        country = updates.get('location_country', existing.get('location_country'))
        postcode = updates.get('location_postcode', existing.get('location_postcode'))
        zone, system, source = lookup_zone(country or '', postcode or '')
        if zone:
            updates['hardiness_zone'] = zone
            updates['hardiness_zone_system'] = system
            updates['hardiness_zone_source'] = source
    elif 'hardiness_zone' in updates and not updates['hardiness_zone']:
        # An empty zone clears it, along with where it came from.
        updates['hardiness_zone_source'] = ''
        updates['hardiness_zone_system'] = ''
    elif 'hardiness_zone' in updates:
        # Treat explicit zone changes as manual overrides.
        updates['hardiness_zone_source'] = 'manual'
        if not updates.get('hardiness_zone_system'):
            # Infer system from zone string ("H1"/"H2" etc are RHS, otherwise USDA)
            zone_val = (updates['hardiness_zone'] or '').upper()
            updates['hardiness_zone_system'] = 'RHS' if zone_val.startswith('H') else 'USDA'
    # A US zip we recognize is in the northern hemisphere. It only fills a hemisphere that is not set yet: a stored
    # one (the person's choice) and an explicit one in this update always win.
    if location_changed and 'hemisphere' not in updates:
        existing = await db.users.find_one({"id": current_user['user_id']}) or {}
        derived = None if existing.get('hemisphere') else hemisphere_for_zip(
            updates.get('location_country', existing.get('location_country')) or '',
            updates.get('location_postcode', existing.get('location_postcode')) or '',
        )
        if derived:
            updates['hemisphere'] = derived
    updates['updated_at'] = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"id": current_user['user_id']}, {"$set": updates})
    user = await db.users.find_one({"id": current_user['user_id']})
    return serialize_doc(_own_account(user))

# Phase 14C — Public zone lookup endpoint (used by the Profile UI to preview
# the zone before the user confirms saving).
@api_router.get("/zones/lookup")
async def public_zone_lookup(country: str = "US", postcode: str = ""):
    zone, system, source = lookup_zone(country, postcode)
    desc = None
    if zone:
        desc = (USDA_DESCRIPTIONS.get(zone) if system == 'USDA'
                else RHS_DESCRIPTIONS.get(zone))
    return {
        "country": country,
        "postcode": postcode,
        "zone": zone,
        "system": system,
        "source": source,
        "description": desc,
        "hemisphere": hemisphere_for_zip(country, postcode),
    }

# Phase 14C — Static zone directories for UI dropdowns / overrides.
@api_router.get("/zones/catalog")
async def zone_catalog():
    return {
        "usda": [{"zone": z, "description": d} for z, d in USDA_DESCRIPTIONS.items()],
        "rhs": [{"zone": z, "description": d} for z, d in RHS_DESCRIPTIONS.items()],
    }

# Phase 14A.2 — Tooltip + tutorial state helpers. The 30-day window logic lives
# on the client (it just compares user.created_at against now), but the server
# tracks individually-dismissed tooltips and seen section tutorials so the state
# persists across devices.

class TooltipDismissBody(BaseModel):
    tooltip_id: str

@api_router.post("/users/me/tooltips/dismiss")
async def dismiss_tooltip(body: TooltipDismissBody, current_user: dict = Depends(get_current_user)):
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$addToSet": {"tooltips_dismissed": body.tooltip_id},
         "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    user = await db.users.find_one({"id": current_user['user_id']})
    return {"tooltips_dismissed": user.get('tooltips_dismissed', [])}

@api_router.post("/users/me/tooltips/reset")
async def reset_tooltips(current_user: dict = Depends(get_current_user)):
    """Clears the dismissed list and (re-)enables tooltips. Used by the
    Settings > Tutorials and tips toggle to bring training wheels back."""
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {
            "tooltips_dismissed": [],
            "tooltips_enabled": True,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"reset": True}

class TutorialSeenBody(BaseModel):
    tutorial_id: str  # "collection" | "care" | "grove" | "greenhouse" | "lighting"

@api_router.post("/users/me/tutorials/seen")
async def mark_tutorial_seen(body: TutorialSeenBody, current_user: dict = Depends(get_current_user)):
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$addToSet": {"tutorials_seen": body.tutorial_id},
         "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    user = await db.users.find_one({"id": current_user['user_id']})
    # Phase 14C.3.b — light_reader and other tutorial badges
    await check_and_award_badges(current_user['user_id'])
    return {"tutorials_seen": user.get('tutorials_seen', [])}

@api_router.post("/users/me/tutorials/reset")
async def reset_tutorial(body: TutorialSeenBody, current_user: dict = Depends(get_current_user)):
    """Replay a single tutorial by removing it from the seen list."""
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$pull": {"tutorials_seen": body.tutorial_id},
         "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"replayed": body.tutorial_id}

# ============ LESSONS AND QUIZ ============

class QuizBody(BaseModel):
    answers: List[str] = []
    # The first-run plan quiz: {"q1": option id, ...}. A skipped question is left out.
    plan_answers: Optional[Dict[str, str]] = None


async def _user_has_plant(user_id: str) -> bool:
    count = await db.plants.count_documents({"user_id": user_id, "is_archived": {"$ne": True}})
    return count > 0


async def _lesson_queue_for(user_id: str) -> dict:
    user = await db.users.find_one({"id": user_id}) or {}
    track = user.get("primary_track") or tracks_mod.DEFAULT_TRACK
    done = tracks_mod.with_legacy_credit(tracks_mod.completed_lessons(user.get("tutorials_seen")))
    return {
        "primary_track": track,
        "queue": tracks_mod.build_lesson_queue(track, done),
        # Today keeps this one at the top until it is done. The reason is a q3 option id, or None.
        "first_lesson": tracks_mod.first_lesson(user.get("primary_track"), done),
        "first_lesson_reason": tracks_mod.first_lesson_reason(user.get("primary_track"), user.get("quiz_plan_answers")),
        "completed": done,
        "library": list(tracks_mod.LIBRARY_LESSON_IDS),
        "up_next": "window-map" if "light-basics" in done and "window-map" not in done else None,
        "progress": user.get("lesson_progress") or {},
        "has_plant": await _user_has_plant(user_id),
    }


@api_router.post("/users/me/quiz")
async def submit_quiz(body: QuizBody, current_user: dict = Depends(get_current_user)):
    """Save quiz answers and pick the primary lesson track.

    An empty list (the quiz was skipped) falls back to the default track.
    """
    now = datetime.now(timezone.utc).isoformat()
    if body.plan_answers is not None:
        plan = tracks_mod.resolve_plan(body.plan_answers)
        await db.users.update_one(
            {"id": current_user['user_id']},
            {"$set": {
                "quiz_plan_answers": plan["answers"],
                "primary_track": plan["primary_track"],
                "quiz_completed_at": now,
                "updated_at": now,
            }},
        )
        out = await _lesson_queue_for(current_user['user_id'])
        out["matched"] = plan["matched"]
        out["plan_answers"] = plan["answers"]
        return out
    track = tracks_mod.resolve_primary_track(body.answers)
    known = [a for a in body.answers if a in tracks_mod.QUIZ_OPTION_TRACK]
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {
            "quiz_answers": known,
            "primary_track": track,
            "quiz_completed_at": now,
            "updated_at": now,
        }},
    )
    return await _lesson_queue_for(current_user['user_id'])


@api_router.get("/lessons/queue")
async def get_lesson_queue(current_user: dict = Depends(get_current_user)):
    return await _lesson_queue_for(current_user['user_id'])


@api_router.post("/lessons/{lesson_id}/complete")
async def complete_lesson(lesson_id: str, current_user: dict = Depends(get_current_user)):
    """Mark a lesson complete. Safe to call twice."""
    if lesson_id not in tracks_mod.LIBRARY_LESSON_IDS:
        raise HTTPException(status_code=404, detail="Lesson not found")
    user_id = current_user['user_id']
    # The soil lesson ends in a real soil test, so it cannot finish without a plant.
    if lesson_id == tracks_mod.SOIL_LESSON and not await _user_has_plant(user_id):
        raise HTTPException(status_code=409, detail="Add a plant before finishing this lesson.")
    now_iso = datetime.now(timezone.utc).isoformat()
    user = await db.users.find_one({"id": user_id}) or {}
    updates = {"updated_at": now_iso}
    # Remember when a lesson was first finished. The nook counts growth by day.
    if lesson_id not in (user.get("lesson_completed_at") or {}):
        updates[f"lesson_completed_at.{lesson_id}"] = now_iso
    await db.users.update_one(
        {"id": user_id},
        {"$addToSet": {"tutorials_seen": tracks_mod.lesson_tutorial_id(lesson_id)},
         "$set": updates},
    )
    await record_check_in(user_id, check_ins_mod.KIND_LESSON)
    await check_and_award_badges(user_id)
    return await _lesson_queue_for(user_id)


# ============ PIP'S NOOK ============

class NookSettingsBody(BaseModel):
    enabled: Optional[bool] = None
    hero_plant_id: Optional[str] = None


class ReadinessBody(BaseModel):
    species_id: str


class LooksOffBody(BaseModel):
    looks_off: bool


async def _plant_health_scores(plant: dict) -> list:
    """The 0-100 score of each factor in Grove's existing plant health check."""
    logs = await db.care_logs.find({"plant_id": plant['id']}, {"_id": 0}).sort("logged_at", -1).limit(50).to_list(50)
    return [factor["score"] for factor in compute_health_breakdown(plant, logs)["factors"]]


async def _nook_state(user_id: str) -> dict:
    now = datetime.now(timezone.utc)
    state = await nook_service.build_state(db, user_id, now, calculate_plant_status, _plant_health_scores)
    # Level badges are only given to people who opted in.
    if state["enabled"]:
        await nook_service.award_level_badges(db, user_id, state["level"], now.isoformat())
    return state


def _raise_nook_error(error: "nook_service.NookError"):
    raise HTTPException(status_code=error.status, detail=error.detail)


@api_router.get("/nook/state")
async def get_nook_state(current_user: dict = Depends(get_current_user)):
    return await _nook_state(current_user['user_id'])


@api_router.post("/nook/seen")
async def mark_nook_seen(current_user: dict = Depends(get_current_user)):
    """Remember what the user has seen, so "your nook grew" shows once."""
    await nook_service.mark_seen(db, current_user['user_id'], datetime.now(timezone.utc).isoformat())
    return {"ok": True}


@api_router.post("/users/me/nook")
async def update_nook_settings(body: NookSettingsBody, current_user: dict = Depends(get_current_user)):
    """Turn the nook on or off, or choose the hero plant. The first call records the offer."""
    try:
        return await nook_service.update_settings(
            db, current_user['user_id'], body.enabled, body.hero_plant_id,
            datetime.now(timezone.utc).isoformat(),
        )
    except nook_service.NookError as error:
        _raise_nook_error(error)


@api_router.post("/nook/readiness")
async def start_nook_readiness(body: ReadinessBody, current_user: dict = Depends(get_current_user)):
    try:
        await nook_service.start_readiness(db, current_user['user_id'], body.species_id, datetime.now(timezone.utc).isoformat())
    except nook_service.NookError as error:
        _raise_nook_error(error)
    return await _nook_state(current_user['user_id'])


@api_router.post("/nook/readiness/steps/{step_id}")
async def complete_nook_readiness_step(step_id: str, current_user: dict = Depends(get_current_user)):
    try:
        await nook_service.complete_readiness_step(db, current_user['user_id'], step_id, datetime.now(timezone.utc).isoformat())
    except nook_service.NookError as error:
        _raise_nook_error(error)
    return await _nook_state(current_user['user_id'])


@api_router.post("/plants/{plant_id}/looks-off")
async def set_plant_looks_off(plant_id: str, body: LooksOffBody, current_user: dict = Depends(get_current_user)):
    """The user's own call that a plant looks off. It overrides the sprite to needs-attention."""
    try:
        await nook_service.set_looks_off(db, current_user['user_id'], plant_id, body.looks_off, datetime.now(timezone.utc).isoformat())
    except nook_service.NookError as error:
        _raise_nook_error(error)
    return {"looks_off": body.looks_off}


# ============ LIGHT LESSONS ============

class WindowBody(BaseModel):
    sun: Optional[str] = None
    direction: Optional[str] = None
    view: Optional[str] = None
    hemisphere: Optional[str] = None


class ReadingBody(BaseModel):
    reading: str


class ProgressBody(BaseModel):
    card: int


class LightPromptBody(BaseModel):
    action: str


def _raise_light_error(error: "light_service.LightError"):
    raise HTTPException(status_code=error.status, detail=error.detail)


@api_router.post("/users/me/window")
async def save_my_window(body: WindowBody, current_user: dict = Depends(get_current_user)):
    """Save the window for the person's first plant. Returns what the nook shows for it."""
    try:
        return await light_service.save_window(
            db, current_user['user_id'], body.sun, body.direction, body.view, body.hemisphere,
            datetime.now(timezone.utc).isoformat(),
        )
    except light_service.LightError as error:
        _raise_light_error(error)


@api_router.post("/users/me/light-reading")
async def save_my_light_reading(body: ReadingBody, current_user: dict = Depends(get_current_user)):
    try:
        return await light_service.save_reading(db, current_user['user_id'], body.reading, datetime.now(timezone.utc).isoformat())
    except light_service.LightError as error:
        _raise_light_error(error)


@api_router.post("/lessons/{lesson_id}/progress")
async def save_lesson_progress(lesson_id: str, body: ProgressBody, current_user: dict = Depends(get_current_user)):
    """Remember the card the person reached, so the lesson reopens there."""
    try:
        return await light_service.save_progress(db, current_user['user_id'], lesson_id, body.card, datetime.now(timezone.utc).isoformat())
    except light_service.LightError as error:
        _raise_light_error(error)


@api_router.post("/users/me/light-prompt")
async def update_light_prompt(body: LightPromptBody, current_user: dict = Depends(get_current_user)):
    try:
        return await light_service.set_prompt(db, current_user['user_id'], body.action, datetime.now(timezone.utc).isoformat())
    except light_service.LightError as error:
        _raise_light_error(error)


@api_router.get("/light/fits")
async def get_light_fits(current_user: dict = Depends(get_current_user)):
    return await light_service.fits_for(db, current_user['user_id'], datetime.now(timezone.utc).isoformat())


@api_router.get("/light/guide")
async def get_light_guide(hemisphere: str = "north", view: str = "open", current_user: dict = Depends(get_current_user)):
    if hemisphere not in light_mod.HEMISPHERES or view not in light_mod.VIEWS:
        raise HTTPException(status_code=422, detail="Unknown hemisphere or view.")
    return {"hemisphere": hemisphere, "view": view, "items": light_mod.guide(hemisphere, view)}


@api_router.get("/users/me/stats")
async def get_my_stats(current_user: dict = Depends(get_current_user)):
    return await get_user_stats(current_user['user_id'])

@api_router.get("/users/me/check-ins")
async def get_my_check_ins(current_user: dict = Depends(get_current_user)):
    """Weekly rhythm: check-ins this week, the weekly goal, and weeks the goal was met."""
    return await check_ins_mod.get_summary(db, current_user['user_id'])

@api_router.get("/users/me/badges")
async def get_my_badges(current_user: dict = Depends(get_current_user)):
    # Phase 14C.3.b — opportunistic award sweep so time-milestone badges
    # (grove_1_month, grove_6_months, grove_1_year) and any deferred awards
    # show up the moment the user opens the badge surface.
    try:
        await check_and_award_badges(current_user['user_id'])
    except Exception:
        pass
    user_badges = await db.user_badges.find({"user_id": current_user['user_id']}).to_list(500)
    # Sort newest-first
    user_badges.sort(key=lambda x: x.get('earned_at', ''), reverse=True)
    result = []
    for ub in user_badges:
        # Prefer slug-based hydration for re-seeded badges (slug stable, id changes)
        slug = ub.get('badge_slug')
        badge = None
        if slug:
            badge = await db.badges.find_one({"slug": slug})
        if not badge and ub.get('badge_id'):
            badge = await db.badges.find_one({"id": ub['badge_id']})
        if badge:
            result.append({"badge": serialize_doc(badge), "earned_at": ub.get('earned_at')})
    return result


# Phase 14C.3.b — Full 170-badge gallery with earned/locked state for the
# current user. Used by /badges page.
@api_router.get("/users/me/badges/catalog")
async def get_my_badge_catalog(current_user: dict = Depends(get_current_user)):
    # Trigger an opportunistic award sweep so the gallery is current.
    try:
        await check_and_award_badges(current_user['user_id'])
    except Exception:
        pass
    user = await db.users.find_one({"id": current_user['user_id']}) or {}
    user_badges = await db.user_badges.find({"user_id": current_user['user_id']}).to_list(500)
    earned_map = {ub.get('badge_slug'): ub for ub in user_badges if ub.get('badge_slug')}

    # Pull all 170 from db.badges, group by category.
    all_badges = await db.badges.find({}).to_list(500)
    # The nook's level badges stay out of the gallery until the user opts in, unless already earned.
    all_badges = nook_mod.visible_badges(all_badges, bool(user.get("nook_enabled")), earned_map.keys())
    # Sort by family_order within subcategory, then by slug
    def _sort_key(b):
        return (
            b.get("category") or "",
            b.get("subcategory") or "",
            b.get("family") or "",
            b.get("family_order", 0),
            b.get("slug") or "",
        )
    all_badges.sort(key=_sort_key)

    # Compute "highest tier earned in family" per family.
    highest_in_family: dict = {}
    for slug, ub in earned_map.items():
        b = await db.badges.find_one({"slug": slug})
        if not b or not b.get("family"):
            continue
        order = b.get("family_order", 0)
        cur = highest_in_family.get(b["family"])
        if cur is None or order > cur[1]:
            highest_in_family[b["family"]] = (slug, order)

    displayed = set(user.get("displayed_badges") or [])

    items = []
    for b in all_badges:
        slug = b.get("slug")
        ub = earned_map.get(slug)
        family = b.get("family")
        is_earned = ub is not None
        is_displayable = is_earned
        # Tier-replacement: a lower tier in a family is not displayable when a
        # higher tier in that same family has been earned. Highest-tier-earned
        # is always displayable.
        if is_earned and family:
            highest = highest_in_family.get(family)
            if highest and highest[0] != slug:
                is_displayable = False

        items.append({
            "slug": slug,
            "name": b.get("name"),
            "description": b.get("description"),
            "category": b.get("category"),
            "subcategory": b.get("subcategory"),
            "icon": b.get("icon"),
            "tier": b.get("tier"),
            "earnable": bool(b.get("earnable")),
            "pinnable": can_be_pinned_as_goal(slug),
            "family": family,
            "family_order": b.get("family_order", 0),
            "earned": is_earned,
            "earned_at": ub.get("earned_at") if ub else None,
            "displayable": is_displayable,
            "displayed": slug in displayed,
        })

    earned_count = sum(1 for it in items if it["earned"])
    return {
        "total": len(items),
        "earned_count": earned_count,
        "displayed": [s for s in (user.get("displayed_badges") or []) if s in earned_map],
        "max_displayed": 3,
        "items": items,
    }


class DisplayBadgesBody(BaseModel):
    badge_slugs: List[str]


@api_router.put("/users/me/badges/displayed")
async def set_displayed_badges(
    body: DisplayBadgesBody,
    current_user: dict = Depends(get_current_user),
):
    """3-badge display picker per Phase 14 v2 § 7.13.

    Validates: max 3, must own each, and (per § B.7) only the highest-tier
    member of any family may be selected.
    """
    slugs = list(dict.fromkeys(body.badge_slugs or []))  # de-dupe, preserve order
    if len(slugs) > 3:
        raise HTTPException(status_code=400, detail="You can display at most 3 badges.")

    # Ownership check
    owned = await db.user_badges.find(
        {"user_id": current_user['user_id'], "badge_slug": {"$in": slugs}}
    ).to_list(500)
    owned_slugs = {ub.get('badge_slug') for ub in owned}
    missing = [s for s in slugs if s not in owned_slugs]
    if missing:
        raise HTTPException(
            status_code=400,
            detail={"error": "not_owned", "missing": missing},
        )

    # Tier replacement enforcement: cannot select a lower tier in a family
    # when you've also earned a higher tier in that family.
    # Build family -> highest-earned-order from full ownership set.
    all_owned = await db.user_badges.find(
        {"user_id": current_user['user_id']}
    ).to_list(500)
    highest_order: dict = {}
    for ub in all_owned:
        b = await db.badges.find_one({"slug": ub.get('badge_slug')})
        if not b or not b.get('family'):
            continue
        fam = b['family']
        order = b.get('family_order', 0)
        if fam not in highest_order or order > highest_order[fam]:
            highest_order[fam] = order

    blocked: list = []
    for s in slugs:
        b = await db.badges.find_one({"slug": s})
        if not b or not b.get('family'):
            continue
        if b.get('family_order', 0) < highest_order.get(b['family'], 0):
            blocked.append(s)
    if blocked:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "tier_superseded",
                "message": "A higher tier in this family is already earned.",
                "blocked": blocked,
            },
        )

    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {
            "displayed_badges": slugs,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"displayed_badges": slugs}


# ============ PHASE 14C.4 — GOAL/BADGE UNIFICATION ============
#
# Per the spec change: a "goal" is just a locked badge the user is actively
# pursuing. Users pin up to 5 goals from the badge catalog; pinned goals
# show progress on the Care/Today tab and auto-unpin when earned.
#
# Constraints:
#   - Max 5 pinned at once
#   - Must be a badge the user has NOT yet earned
#   - Must be in BADGE_PROGRESS_RULES (i.e., have a progress signal)
#   - Pin/unpin via dedicated endpoints; not via PATCH /users/me

from badge_progress import (
    light_reader_earned,
    BADGE_PROGRESS_RULES, can_be_pinned_as_goal,
    collect_user_snapshot, progress_for,
)
from trivia_seed import TRIVIA_CARDS, TRIVIA_SEED_VERSION

MAX_PINNED_GOALS = 5


async def _user_owns_badge(user_id: str, slug: str) -> bool:
    return bool(await db.user_badges.find_one({"user_id": user_id, "badge_slug": slug}))


@api_router.get("/users/me/goals")
async def get_my_goals(current_user: dict = Depends(get_current_user)):
    """Hydrated pinned goals with live progress + badge metadata.

    Pinned goals that have since been earned are auto-removed (they appear
    in the celebration toast on the next badge-award sweep). The endpoint
    is the canonical source for the "Working toward" Care tab section.
    """
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    pinned: list = list(user.get("pinned_goals") or [])
    if not pinned:
        return {"items": [], "max": MAX_PINNED_GOALS}

    # Auto-unpin anything that's now earned.
    earned_set = set()
    if pinned:
        cur = db.user_badges.find(
            {"user_id": current_user["user_id"], "badge_slug": {"$in": pinned}}
        )
        async for ub in cur:
            earned_set.add(ub.get("badge_slug"))
    auto_remove = [s for s in pinned if s in earned_set]
    if auto_remove:
        pinned = [s for s in pinned if s not in auto_remove]
        await db.users.update_one(
            {"id": current_user["user_id"]},
            {"$set": {
                "pinned_goals": pinned,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }},
        )

    if not pinned:
        return {"items": [], "max": MAX_PINNED_GOALS, "auto_unpinned": auto_remove}

    snapshot = await collect_user_snapshot(db, current_user["user_id"])
    items = []
    for slug in pinned:
        badge = await db.badges.find_one({"slug": slug})
        if not badge:
            continue
        progress = progress_for(slug, snapshot)
        items.append({
            "slug": slug,
            "name": badge.get("name"),
            "description": badge.get("description"),
            "category": badge.get("category"),
            "subcategory": badge.get("subcategory"),
            "icon": badge.get("icon"),
            "tier": badge.get("tier"),
            "family": badge.get("family"),
            "progress": progress,
        })
    out: dict = {"items": items, "max": MAX_PINNED_GOALS}
    if auto_remove:
        out["auto_unpinned"] = auto_remove
    return out


@api_router.post("/users/me/goals/{slug}")
async def pin_goal(slug: str, current_user: dict = Depends(get_current_user)):
    """Pin a locked, earnable badge as an active goal.

    Validation:
      - Badge must exist
      - Must have a defined progress rule (BADGE_PROGRESS_RULES)
      - User must NOT already own it (can't pin an already-earned badge)
      - Max 5 pinned at once
      - Idempotent (re-pinning the same slug returns the current state)
    """
    badge = await db.badges.find_one({"slug": slug})
    if not badge:
        raise HTTPException(status_code=404, detail="Badge not found")
    if not can_be_pinned_as_goal(slug):
        raise HTTPException(
            status_code=400,
            detail="This badge has no automated progress signal — it can't be pinned as a goal. (Admin-grantable badges show in the gallery only.)",
        )
    if await _user_owns_badge(current_user["user_id"], slug):
        raise HTTPException(
            status_code=400,
            detail={"error": "already_earned", "message": "You've already earned this badge."},
        )
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    pinned: list = list(user.get("pinned_goals") or [])
    if slug in pinned:
        return {"pinned": True, "already": True, "pinned_goals": pinned}
    if len(pinned) >= MAX_PINNED_GOALS:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "max_pinned",
                "message": f"You can pin at most {MAX_PINNED_GOALS} goals at once. Unpin one first.",
                "max": MAX_PINNED_GOALS,
            },
        )
    pinned.append(slug)
    await db.users.update_one(
        {"id": current_user["user_id"]},
        {"$set": {
            "pinned_goals": pinned,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"pinned": True, "pinned_goals": pinned}


@api_router.delete("/users/me/goals/{slug}")
async def unpin_goal(slug: str, current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    pinned: list = list(user.get("pinned_goals") or [])
    if slug not in pinned:
        return {"unpinned": False, "already": True, "pinned_goals": pinned}
    pinned = [s for s in pinned if s != slug]
    await db.users.update_one(
        {"id": current_user["user_id"]},
        {"$set": {
            "pinned_goals": pinned,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"unpinned": True, "pinned_goals": pinned}


# ============ PHASE 14C.4 — DAILY PLANT TRIVIA (Supplement v1 Part D.7) ============
#
# 33 curated trivia cards seeded on startup (versioned). One card surfaces
# per (calendar_day, all-users) — community shares the same daily fact.
# Users can dismiss the card for the day (`trivia_dismissed_for: 'YYYY-MM-DD'`)
# and tomorrow's trivia replaces it automatically at local midnight.

async def seed_trivia(db_handle):
    """Seed the trivia collection. Versioned reseed via app_meta key."""
    meta = await db_handle.app_meta.find_one({"key": "trivia_seed_version"})
    if (meta or {}).get("value") == TRIVIA_SEED_VERSION:
        return
    print(f"Reseeding trivia: {(meta or {}).get('value')} -> {TRIVIA_SEED_VERSION}")
    await db_handle.trivia.delete_many({})
    docs = []
    for i, card in enumerate(TRIVIA_CARDS):
        docs.append({
            "id": str(uuid.uuid4()),
            "order": i,
            "active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **card,
        })
    if docs:
        await db_handle.trivia.insert_many(docs)
    await db_handle.app_meta.update_one(
        {"key": "trivia_seed_version"},
        {"$set": {"key": "trivia_seed_version", "value": TRIVIA_SEED_VERSION}},
        upsert=True,
    )
    print(f"Seeded {len(docs)} trivia cards")


def _local_today(tz_offset_minutes: int) -> str:
    """Local YYYY-MM-DD given a tz offset in minutes from UTC."""
    now_utc = datetime.now(timezone.utc)
    local = now_utc + timedelta(minutes=tz_offset_minutes)
    return local.strftime("%Y-%m-%d")


def _trivia_index_for_day(day_str: str, deck_size: int, user_id: Optional[str] = None) -> int:
    """Deterministic per-user-per-day deck rotation.

    Pre-testing audit fix: the testing script requires *different* trivia
    for Maya / James / Clare on the same day so the rotation feels
    personal and so dismissing on one account doesn't telegraph the card
    on another. We hash (day_str + user_id) into the deck index. Without
    a user_id we fall back to the legacy day-only rotation so non-auth'd
    contexts (admin debug etc.) still produce a stable card.
    """
    if deck_size <= 0:
        return 0
    try:
        d = datetime.strptime(day_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        days_since_epoch = int(d.timestamp() // 86400)
        if user_id:
            import hashlib
            h = hashlib.sha256(f"{days_since_epoch}:{user_id}".encode("utf-8")).digest()
            # First 8 bytes → unsigned int → modulo deck size
            n = int.from_bytes(h[:8], "big")
            return n % deck_size
        return days_since_epoch % deck_size
    except Exception:
        return 0


@api_router.get("/trivia/today")
async def get_today_trivia(
    tz_offset: Optional[int] = 0,  # minutes from UTC; pass new Date().getTimezoneOffset() * -1
    current_user: dict = Depends(get_current_user),
):
    """Today's trivia card for the requesting user.

    The card is shared across the community for a given local calendar day
    (deterministic deck rotation by days-since-epoch). The endpoint also
    returns whether the current user has dismissed today's card.
    """
    day_str = _local_today(tz_offset or 0)
    cards = await db.trivia.find({"active": True}).sort("order", 1).to_list(500)
    if not cards:
        return {"date": day_str, "card": None, "dismissed": False}
    idx = _trivia_index_for_day(day_str, len(cards), current_user["user_id"])
    card = cards[idx]

    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    dismissed = user.get("trivia_dismissed_for") == day_str

    # Hydrate linked species (if any) so the frontend can deep link.
    linked_species: Optional[dict] = None
    if card.get("linked_species_slug"):
        sp = await db.species.find_one({"slug": card["linked_species_slug"]})
        if sp:
            linked_species = {
                "id": sp.get("id"),
                "slug": sp.get("slug"),
                "common_name": sp.get("common_name"),
            }

    return {
        "date": day_str,
        "dismissed": dismissed,
        "card": {
            "id": card.get("id"),
            "headline": card.get("headline"),
            "body": card.get("body"),
            "category": card.get("category"),
            "linked_species": linked_species,
        },
    }


@api_router.post("/trivia/today/dismiss")
async def dismiss_today_trivia(
    tz_offset: Optional[int] = 0,
    current_user: dict = Depends(get_current_user),
):
    day_str = _local_today(tz_offset or 0)
    await db.users.update_one(
        {"id": current_user["user_id"]},
        {"$set": {
            "trivia_dismissed_for": day_str,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"dismissed": True, "date": day_str}




# Phase 14C.3.b — Admin grant/revoke any badge (covers the 110 schema-only
# entries that don't have automated earning logic yet).
@api_router.post("/admin/users/{user_id}/badges/{slug}/grant")
async def admin_grant_badge(
    user_id: str, slug: str,
    current_user: dict = Depends(get_current_user),
):
    admin = await db.users.find_one({"id": current_user['user_id']})
    if not admin or not admin.get('is_admin'):
        _deny_admin(current_user)
    target = await db.users.find_one({"id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    badge = await db.badges.find_one({"slug": slug})
    if not badge:
        raise HTTPException(status_code=404, detail="Badge not found")
    existing = await db.user_badges.find_one({"user_id": user_id, "badge_slug": slug})
    if existing:
        return {"granted": False, "already": True, "badge_slug": slug}
    await db.user_badges.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "badge_id": badge['id'],
        "badge_slug": slug,
        "earned_at": datetime.now(timezone.utc).isoformat(),
        "granted_by_admin": True,
    })
    return {"granted": True, "badge_slug": slug}


@api_router.delete("/admin/users/{user_id}/badges/{slug}")
async def admin_revoke_badge(
    user_id: str, slug: str,
    current_user: dict = Depends(get_current_user),
):
    admin = await db.users.find_one({"id": current_user['user_id']})
    if not admin or not admin.get('is_admin'):
        _deny_admin(current_user)
    result = await db.user_badges.delete_one({"user_id": user_id, "badge_slug": slug})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Badge not held by user")
    # If the user had this slug in their display picker, drop it.
    await db.users.update_one(
        {"id": user_id, "displayed_badges": slug},
        {"$pull": {"displayed_badges": slug}},
    )
    return {"revoked": True, "badge_slug": slug}

@api_router.get("/users/me/unlocks")
async def get_my_unlocks(current_user: dict = Depends(get_current_user)):
    """Community is open to read for everyone, so the feed and the swap deck are
    never locked. Posting and swapping need a first plant or care log (see
    `can_post`). The collection showcase still follows the plant count."""
    plants_count = await db.plants.count_documents({"user_id": current_user['user_id'], "is_archived": {"$ne": True}})
    stored = await db.user_unlocks.find_one({"user_id": current_user['user_id']}) or {}
    can_post = await _user_can_take_part(current_user['user_id'])
    computed = {
        "social_feed_unlocked": True,
        "swap_unlocked": True,
        "swipe_unlocked": True,
        "can_post": can_post,
        "collection_showcase_unlocked": plants_count >= 10,
    }
    merged = {**stored, **computed}
    return serialize_doc({k: v for k, v in merged.items() if k != '_id'})

async def _user_can_take_part(user_id: str) -> bool:
    """Posting, commenting, reacting and swapping need a first plant or a first care log."""
    if await db.plants.count_documents({"user_id": user_id}) > 0:
        return True
    return (await db.care_logs.count_documents({"user_id": user_id})) > 0

async def require_can_take_part(user_id: str):
    if not await _user_can_take_part(user_id):
        raise HTTPException(
            status_code=403,
            detail="Add a plant or log your first care to post, react or swap. Browsing is open to everyone.",
        )

@api_router.get("/swap/deck")
async def get_swap_deck(current_user: dict = Depends(get_current_user), limit: int = 20):
    """Return a pre-populated swap deck. Browsing is open to everyone; only
    expressing interest needs a plant or care log (and the swap eligibility checks)."""
    # Exclude plants the user already swiped on
    passed_ids = [p['plant_id'] async for p in db.swap_passes.find({"user_id": current_user['user_id']}, {"plant_id": 1})]
    interested_ids = [i['plant_id'] async for i in db.swap_interests.find({"user_id": current_user['user_id']}, {"plant_id": 1})]
    exclude_ids = set(passed_ids + interested_ids)
    # Only plants their owner listed for swap. Nothing is on the deck by default.
    hidden = await moderation.hidden_user_ids(db, current_user['user_id'])
    query = {"user_id": {"$ne": current_user['user_id'], "$nin": list(hidden)}, "is_archived": {"$ne": True}, "offered_for_swap": True}
    if exclude_ids:
        query["id"] = {"$nin": list(exclude_ids)}
    cursor = db.plants.find(query, {"_id": 0}).sort("created_at", -1).limit(limit)
    raw = await cursor.to_list(limit)
    cards = []
    for p in raw:
        owner = await db.users.find_one({"id": p['user_id']}, {"_id": 0})
        if (owner or {}).get('collection_public') is False:
            continue  # their collection is private: listed plants aren't shown while that is off
        cards.append({
            "plant_id": p.get('id'),
            "common_name": p.get('common_name', ''),
            "latin_name": p.get('latin_name', ''),
            "nickname": p.get('nickname', ''),
            "photo_url": p.get('photo_url', ''),
            "owner_id": p['user_id'],  # so a card can be reported or its owner blocked
            "owner_username": (owner or {}).get('username', ''),
            "owner_display_name": _shown(owner, 'display_name', current_user['user_id']),
            # Location shows only when the owner chose to share it for swaps (off by default).
            "owner_location": (owner or {}).get('location', '') if (owner or {}).get('share_location_for_swap') is True else '',
            # Pre-testing diagnostic: surface verified flags so the swap
            # deck card can render the Verified Pro checkmark next to the
            # plant owner's username.
            "owner_verified_user": bool((owner or {}).get('verified_user')),
            "owner_verified_by_admin": bool((owner or {}).get('verified_by_admin')),
        })
    return {
        "unlocked": True,
        "cards": cards,
    }

@api_router.post("/users/me/generate-personality")
async def gen_personality(current_user: dict = Depends(get_current_user)):
    await _ai_guard(current_user)
    stats = await get_user_stats(current_user['user_id'])
    top_species_pipeline = [
        {"$match": {"user_id": current_user['user_id'], "is_archived": {"$ne": True}}},
        {"$group": {"_id": "$common_name", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}}, {"$limit": 3}
    ]
    top_species = await db.plants.aggregate(top_species_pipeline).to_list(3)
    stats['top_species'] = ', '.join([s['_id'] for s in top_species]) if top_species else 'various'
    stats['watering_consistency'] = 75
    result = await generate_plant_personality(stats)
    await entitlements.record_call(db, current_user['user_id'], "personality")
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {"personality_title": result.get('title', ''),
                  "personality_body": result.get('body', ''),
                  "personality_generated_at": datetime.now(timezone.utc).isoformat()}}
    )
    return result

# ============ SPECIES ROUTES ============

@api_router.get("/species/search")
async def search_species(q: str = ""):
    if not q or len(q) < 2:
        species = await db.species.find({}, {"_id": 0}).sort("common_name", 1).limit(50).to_list(50)
        return [serialize_doc(scrub_species(s)) for s in species]
    regex = {"$regex": re.escape(q[:limits.MAX_SEARCH_QUERY]), "$options": "i"}
    species = await db.species.find(
        {"$or": [{"common_name": regex}, {"latin_name": regex}]}, {"_id": 0}
    ).limit(20).to_list(20)
    return [serialize_doc(scrub_species(s)) for s in species]

async def find_library_species(species_id: Optional[str] = None, latin_name: Optional[str] = None, common_name: Optional[str] = None) -> Optional[dict]:
    """Grove's own species record, by id, then exact (case-insensitive) Latin name, then common name. None if no match."""
    try:
        if species_id:
            found = await db.species.find_one({"id": species_id}, {"_id": 0})
            if found:
                return scrub_species(found)
        for field, value in (("latin_name", latin_name), ("common_name", common_name)):
            name = (value or '').strip()
            if name:
                found = await db.species.find_one(
                    {field: {"$regex": f"^{re.escape(name)}$", "$options": "i"}}, {"_id": 0}
                )
                if found:
                    return scrub_species(found)
    except Exception:
        logger.exception("species library lookup failed")
    return None


def library_match_summary(species: Optional[dict]) -> Optional[dict]:
    """The facts the plant-ID screen may show about a library match. Nothing invented."""
    if not species:
        return None
    citations = species.get('citations') or []
    source = next((c.get('label') for c in citations if isinstance(c, dict) and c.get('label')), None)
    return {
        "speciesId": species.get('id'),
        "commonName": species.get('common_name'),
        "latinName": species.get('latin_name'),
        "family": species.get('family'),
        "source": source,
    }


@api_router.get("/species/{species_id}")
async def get_species(species_id: str):
    species = await db.species.find_one({"id": species_id})
    if not species:
        raise HTTPException(status_code=404, detail="Species not found")
    return serialize_doc(scrub_species(species))

# ============ PLANT ROUTES ============

class PlantCreate(BaseModel):
    common_name: str = Field(min_length=1, max_length=120)
    latin_name: Optional[str] = Field(None, max_length=120)
    species_id: Optional[str] = None
    nickname: Optional[str] = Field(None, max_length=60)
    room: Optional[str] = Field(None, max_length=60)
    grow_medium: str = Field("soil", pattern=limits.GROW_MEDIUM_PATTERN)
    notes: Optional[str] = Field(None, max_length=2000)
    acquired_date: Optional[str] = None
    acquired_from: Optional[str] = Field(None, max_length=120)
    watering_frequency_days: Optional[int] = Field(None, ge=1, le=limits.MAX_WATERING_DAYS)
    photo_url: Optional[str] = None
    # If True, user is creating without a photo now (e.g. bulk import). A
    # "needs photo" state will be stored and surfaced later. Default: False.
    photo_deferred: Optional[bool] = False
    # Phase 13 — AI identification metadata (optional)
    ai_identified: Optional[bool] = False
    ai_confidence: Optional[float] = Field(None, ge=0, le=1)
    ai_health_score: Optional[int] = Field(None, ge=0, le=100)
    ai_health_summary: Optional[str] = Field(None, max_length=1000)
    ai_health_flags: Optional[List[dict]] = Field(None, max_length=10)
    ai_species_confirmed: Optional[bool] = False

    @field_validator('ai_health_flags')
    @classmethod
    def _flags_keep_the_shown_fields(cls, v):
        # What the app shows of a flag: the issue, how serious, and a suggestion. Nothing else is stored.
        if v is None:
            return v
        return [{"issue": str(f.get('issue') or '')[:200], "severity": str(f.get('severity') or 'low')[:20],
                 "suggestion": str(f.get('suggestion') or '')[:240]} for f in v]

class PlantUpdate(BaseModel):
    common_name: Optional[str] = Field(None, min_length=1, max_length=120)
    latin_name: Optional[str] = Field(None, max_length=120)
    nickname: Optional[str] = Field(None, max_length=60)
    room: Optional[str] = Field(None, max_length=60)
    grow_medium: Optional[str] = Field(None, pattern=limits.GROW_MEDIUM_PATTERN)
    notes: Optional[str] = Field(None, max_length=2000)
    watering_frequency_days: Optional[int] = Field(None, ge=1, le=limits.MAX_WATERING_DAYS)
    is_archived: Optional[bool] = None
    offered_for_swap: Optional[bool] = None  # on the swap deck only when the owner lists it
    # Phase 13 — when user manually edits species name, set ai_species_confirmed=True
    ai_species_confirmed: Optional[bool] = None

from care_steps import care_step_for


def watering_sentence(care_summary):
    """The sentence of a species' care summary that is about water, or None."""
    for sentence in re.split(r'(?<=[.!?])\s+', care_summary or ''):
        if re.search(r'\bwater|\bsoil\b|\bdry\b|\bmoist', sentence, re.I):
            return sentence.strip()
    return None


async def attach_species_toxicity(plants):
    """Add `species_toxicity` and `care_tip` to each plant from the guide.

    None means unknown, never safe; care_tip is None when the plant is not in the guide, so the
    app falls back to a generic line instead of inventing one.
    """
    docs = await db.species.find({}, {"_id": 0, "slug": 1, "latin_name": 1, "common_name": 1, "toxicity": 1, "citations": 1, "care_summary": 1}).to_list(500)
    for d in docs:
        d["toxicity"] = shown_toxicity(d)
        d["care_step"] = care_step_for(d.get("slug")) or watering_sentence(d.get("care_summary"))
    index = species_name_index(docs, "toxicity")
    tips = species_name_index(docs, "care_step")
    for p in plants:
        p['species_toxicity'] = species_lookup_value(p, index)
        p['care_tip'] = species_lookup_value(p, tips)


@api_router.get("/plants")
async def get_plants(
    current_user: dict = Depends(get_current_user),
    room: Optional[str] = None, status: Optional[str] = None,
    medium: Optional[str] = None, page: int = 1, limit: int = 50
):
    query = {"user_id": current_user['user_id'], "is_archived": {"$ne": True}}
    if room:
        query["room"] = room
    if status:
        query["status"] = status
    if medium:
        query["grow_medium"] = medium
    skip = (page - 1) * limit
    plants = await db.plants.find(query, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    total = await db.plants.count_documents(query)
    # Recalculate status for each plant
    for p in plants:
        p['status'] = calculate_plant_status(p)
        p['status_reason'] = compute_status_reason(p, p['status'])
    await attach_species_toxicity(plants)
    return {"plants": [serialize_doc(p) for p in plants], "total": total, "page": page, "limit": limit}

@api_router.get("/plants/water-round")
async def get_water_round(current_user: dict = Depends(get_current_user)):
    plants = await db.plants.find({
        "user_id": current_user['user_id'], "is_archived": {"$ne": True}
    }, {"_id": 0}).to_list(200)
    included = []
    excluded = []
    for p in plants:
        p['status'] = calculate_plant_status(p)
        if p.get('grow_medium') == 'propagation_jar':
            excluded.append({**serialize_doc(p), "reason": "Propagating - skip regular watering"})
        elif p['status'] in ['urgent', 'needs_water']:
            included.append(serialize_doc(p))
        elif p['status'] == 'healthy':
            excluded.append({**serialize_doc(p), "reason": "Not due yet"})
        else:
            excluded.append({**serialize_doc(p), "reason": f"Status: {p['status']}"})
    return {"included": included, "excluded": excluded}

# Undo window for a water round. The UI offers Undo for about 8 seconds, but
# the snackbar pauses while it has focus or hover, so the server allows longer.
WATER_ROUND_UNDO_MINUTES = 15
_ROUND_RESTORE_FIELDS = ("last_watered_at", "last_care_at", "next_water_due", "status")


class WaterRoundInput(BaseModel):
    # When given, only these plants are watered (a filtered list, or one plant). Omitted = every due plant.
    plant_ids: Optional[List[str]] = None


@api_router.post("/plants/water-round/log")
async def log_water_round(input: Optional[WaterRoundInput] = None, current_user: dict = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    query = {"user_id": current_user['user_id'], "is_archived": {"$ne": True}}
    if input and input.plant_ids is not None:
        query["id"] = {"$in": input.plant_ids}
    plants = await db.plants.find(query).to_list(200)
    round_id = str(uuid.uuid4())
    entries = []
    for p in plants:
        status = calculate_plant_status(p)
        if status in ['urgent', 'needs_water'] and p.get('grow_medium') != 'propagation_jar':
            freq = p.get('watering_frequency_days', 7)
            log_id = str(uuid.uuid4())
            previous = {k: p.get(k) for k in _ROUND_RESTORE_FIELDS}  # snapshot before the update
            await db.care_logs.insert_one({
                "id": log_id, "plant_id": p['id'],
                "user_id": current_user['user_id'], "action": "water",
                "notes": "Water round", "photo_url": "",
                "round_id": round_id,
                "logged_at": now.isoformat(), "created_at": now.isoformat()
            })
            await db.plants.update_one(
                {"id": p['id']},
                {"$set": {
                    "last_watered_at": now.isoformat(),
                    "last_care_at": now.isoformat(),
                    "next_water_due": (now + timedelta(days=freq)).isoformat(),
                    "status": "healthy", "updated_at": now.isoformat()
                }}
            )
            entries.append({
                "plant_id": p['id'],
                "log_id": log_id,
                "previous": previous,
            })
    count = len(entries)
    if count > 0:
        # Kept so the round can be undone: which logs to remove, what to restore.
        await db.water_rounds.insert_one({
            "id": round_id, "user_id": current_user['user_id'],
            "logged_at": now.isoformat(), "entries": entries, "undone": False,
        })
    # A water round is not a check-in and does not complete the daily mission:
    # watering volume earns nothing.
    user_doc = await db.users.find_one({"id": current_user['user_id']})
    first_care_pending = (count > 0) and not bool((user_doc or {}).get('first_care_celebrated'))
    return {"watered": count, "first_care_pending": first_care_pending, "round_id": round_id if count else None}


@api_router.post("/plants/water-round/{round_id}/undo")
async def undo_water_round(round_id: str, current_user: dict = Depends(get_current_user)):
    """Remove a water round's logs and put each plant's schedule back.

    A plant that has been logged again since the round keeps its newer
    schedule; only the round's own log is removed. Mission progress from
    the round is not rolled back.
    """
    rnd = await db.water_rounds.find_one({"id": round_id, "user_id": current_user['user_id']})
    if not rnd:
        raise HTTPException(status_code=404, detail="That water round wasn't found.")
    if rnd.get('undone'):
        raise HTTPException(status_code=409, detail="That water round was already undone.")
    logged_at = datetime.fromisoformat(rnd['logged_at'])
    if datetime.now(timezone.utc) - logged_at > timedelta(minutes=WATER_ROUND_UNDO_MINUTES):
        raise HTTPException(status_code=410, detail="Too late to undo that round. Edit each plant's log instead.")
    restored = 0
    for entry in rnd.get('entries', []):
        await db.care_logs.delete_one({"id": entry['log_id'], "user_id": current_user['user_id']})
        plant = await db.plants.find_one({"id": entry['plant_id'], "user_id": current_user['user_id']})
        if plant and plant.get('last_watered_at') == rnd['logged_at']:
            await db.plants.update_one(
                {"id": entry['plant_id']},
                {"$set": {**entry.get('previous', {}), "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
        restored += 1
    await db.water_rounds.update_one({"id": round_id}, {"$set": {"undone": True}})
    return {"undone": restored}

FREE_PLANT_LIMIT = 15
FREE_ACTIVE_BOUQUET_LIMIT = 2


async def _require_plant_room(user_id: str, adding: int = 1):
    """The free plan holds 15 plants. Every way a plant becomes active again or new counts, not only creating one.
    Pro by a paid tier or by a `pro_until` grant has no limit (entitlements.is_pro decides who is Pro)."""
    user = await db.users.find_one({"id": user_id})
    if user and entitlements.is_pro(user):
        return
    existing = await db.plants.count_documents({"user_id": user_id, "is_archived": {"$ne": True}})
    if existing + adding > FREE_PLANT_LIMIT:
        if adding == 1:
            raise HTTPException(status_code=403, detail=f"Free tier limited to {FREE_PLANT_LIMIT} plants. Upgrade to Pro for unlimited.")
        raise HTTPException(
            status_code=403,
            detail=f"Free tier limited to {FREE_PLANT_LIMIT} plants. You have {existing} and tried to add {adding}."
        )


async def _require_bouquet_room(user_id: str):
    user = await db.users.find_one({"id": user_id})
    if user and entitlements.is_pro(user):
        return
    active = await db.bouquets.count_documents({"user_id": user_id, "is_active": True})
    if active >= FREE_ACTIVE_BOUQUET_LIMIT:
        raise HTTPException(
            status_code=403,
            detail=f"You've reached the free tier limit of {FREE_ACTIVE_BOUQUET_LIMIT} active bouquets. Archive one to add another, or upgrade to track unlimited arrangements."
        )


@api_router.post("/plants")
async def create_plant(input: PlantCreate, current_user: dict = Depends(get_current_user)):
    input.photo_url = _own_photo(input.photo_url, current_user['user_id']) or None
    await _require_plant_room(current_user['user_id'])
    now = datetime.now(timezone.utc)
    watering_days = input.watering_frequency_days
    watering_source = 'user' if watering_days else 'ai'
    
    # If no watering frequency, look up species default
    if not watering_days and input.species_id:
        species = await db.species.find_one({"id": input.species_id})
        if species:
            watering_days = species.get('default_watering_days', 7)
            watering_source = 'ai'
    if not watering_days:
        watering_days = 7
    
    next_water = (now + timedelta(days=watering_days)).isoformat()
    
    # Photo requirement: enforce unless explicitly deferred (bulk/import grace mode)
    if not input.photo_url and not input.photo_deferred:
        raise HTTPException(
            status_code=400,
            detail="A photo is required to add a plant. Take or upload a photo to continue."
        )

    # Phase 14 Part 4.3 — auto-classify as propagation if grown in water
    grow_medium = input.grow_medium
    if grow_medium == 'water':
        grow_medium = 'propagation_jar'

    plant = {
        "id": str(uuid.uuid4()), "user_id": current_user['user_id'],
        "common_name": input.common_name, "latin_name": input.latin_name or "",
        "species_id": input.species_id, "nickname": input.nickname or "",
        "room": input.room or "", "grow_medium": grow_medium,
        "photo_url": input.photo_url or "", "notes": input.notes or "",
        "offered_for_swap": False,  # a plant is never on the swap deck until its owner lists it
        # Phase 14A.2 — initialize photo gallery (cap 10). Seeded with the
        # creation photo if provided so the growth timeline has a day-0 anchor.
        "photos": (
            [{
                "id": str(uuid.uuid4()),
                "path": input.photo_url,
                "taken_at": now.isoformat(),
                "uploaded_at": now.isoformat(),
                "caption": "",
                "is_cover": True,
            }] if input.photo_url else []
        ),
        "photo_required_since": now.isoformat() if not input.photo_url else None,
        "acquired_date": input.acquired_date or now.date().isoformat(),
        "acquired_from": input.acquired_from or "",
        "propagated_from_plant_id": None, "propagated_from_user_id": None,
        "watering_frequency_days": watering_days,
        "watering_frequency_source": watering_source,
        "last_watered_at": now.isoformat(),
        "next_water_due": next_water,
        "health_score": (input.ai_health_score if input.ai_identified and input.ai_health_score is not None else 80),
        "status": "healthy",
        "is_archived": False,
        # Phase 13 — AI identification metadata
        "ai_identified": bool(input.ai_identified),
        "ai_confidence": input.ai_confidence,
        "ai_health_summary": input.ai_health_summary or "",
        "ai_health_flags": input.ai_health_flags or [],
        "ai_species_confirmed": bool(input.ai_species_confirmed),
        "created_at": now.isoformat(), "updated_at": now.isoformat()
    }
    await db.plants.insert_one(plant)
    await check_and_award_badges(current_user['user_id'])
    await missions_mod.on_plant_added(db, current_user['user_id'])
    return serialize_doc({k: v for k, v in plant.items() if k != '_id'})

@api_router.get("/plants/{plant_id}")
async def get_plant(plant_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    plant['status'] = calculate_plant_status(plant)
    # Attach explainable 6-factor health breakdown
    recent_logs = await db.care_logs.find(
        {"plant_id": plant_id}, {"_id": 0}
    ).sort("logged_at", -1).limit(20).to_list(20)
    breakdown = compute_health_breakdown(plant, recent_logs)
    # Phase 13: preserve AI initial reading until the user has 7+ care logs.
    # The 6-factor breakdown is most reliable once real-care signal exists.
    if plant.get('ai_identified') and len(recent_logs) < 7 and plant.get('health_score') is not None:
        # keep AI score as the headline; expose computed breakdown as supporting view
        pass
    else:
        plant['health_score'] = breakdown['total_score']
    plant['health_breakdown'] = breakdown
    # Phase 14C.3.b — record unhealthy state for the plant_rescue badge.
    # Once a plant has dipped below 50, persist `was_unhealthy=True` so we
    # can detect the recovery later (now health >= 80 + flag set).
    try:
        if plant.get('health_score', 100) < 50 and not plant.get('was_unhealthy'):
            await db.plants.update_one({"id": plant_id}, {"$set": {"was_unhealthy": True}})
            plant['was_unhealthy'] = True
    except Exception:
        pass
    # Phase 14 Part 4.4 — surface status reason
    plant['status'] = calculate_plant_status(plant)
    plant['status_reason'] = compute_status_reason(plant, plant['status'])
    # Pet safety comes from Grove's species library, never from the AI.
    # None means "unknown", and the UI must not read it as pet-safe.
    match = await find_library_species(plant.get('species_id'), plant.get('latin_name'), plant.get('common_name'))
    plant['species_toxicity'] = (match or {}).get('toxicity')
    return serialize_doc(plant)

@api_router.patch("/plants/{plant_id}")
async def update_plant(plant_id: str, input: PlantUpdate, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    updates = {k: v for k, v in input.model_dump().items() if v is not None}
    if updates.get('is_archived') is False and plant.get('is_archived') is True:
        await _require_plant_room(current_user['user_id'])  # bringing one back takes a place, same as adding one
    if 'watering_frequency_days' in updates:
        now = datetime.now(timezone.utc)
        last_watered = plant.get('last_watered_at', now.isoformat())
        if isinstance(last_watered, str):
            last_watered = datetime.fromisoformat(last_watered)
        updates['next_water_due'] = (last_watered + timedelta(days=updates['watering_frequency_days'])).isoformat()
        updates['watering_frequency_source'] = 'user'
        updates['watering_frequency_set_at'] = now.isoformat()
        updates['schedule_suggestion_dismissed_days'] = None
    updates['updated_at'] = datetime.now(timezone.utc).isoformat()
    await db.plants.update_one({"id": plant_id}, {"$set": updates})
    updated = await db.plants.find_one({"id": plant_id})
    updated['status'] = calculate_plant_status(updated)
    return serialize_doc(updated)

@api_router.delete("/plants/{plant_id}")
async def delete_plant(
    plant_id: str,
    reason: Optional[str] = Query(None, pattern=limits.ARCHIVE_REASON_PATTERN),
    current_user: dict = Depends(get_current_user),
):
    """Archive a plant. `reason` is optional (died, gave_away, moved, not_for_me, other): asked gently so the goodbye can
    be kind, kept with the plant, and forgotten if the plant is restored."""
    now = datetime.now(timezone.utc).isoformat()
    changes = {"is_archived": True, "updated_at": now}
    if reason:
        changes.update({"archive_reason": reason, "archived_at": now})
    result = await db.plants.update_one(
        {"id": plant_id, "user_id": current_user['user_id']},
        {"$set": changes}
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Plant not found")
    return {"message": "Plant archived"}

@api_router.post("/plants/{plant_id}/restore")
async def restore_plant(plant_id: str, current_user: dict = Depends(get_current_user)):
    """Undo an archive. Care history was never removed, so the plant comes back whole."""
    if await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id'], "is_archived": True}):
        await _require_plant_room(current_user['user_id'])
    result = await db.plants.update_one(
        {"id": plant_id, "user_id": current_user['user_id'], "is_archived": True},
        {"$set": {"is_archived": False, "updated_at": datetime.now(timezone.utc).isoformat()},
         "$unset": {"archive_reason": "", "archived_at": ""}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Plant not found")
    return {"message": "Plant restored"}

@api_router.post("/plants/{plant_id}/ai-schedule")
async def ai_schedule(plant_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    await _ai_guard(current_user)
    user = await db.users.find_one({"id": current_user['user_id']})
    location = user.get('location', 'Unknown') if user else 'Unknown'
    try:
        # Anchor the answer on the guide's default interval, and say whether it is a houseplant or a garden plant.
        guide = None
        if plant.get('latin_name'):
            guide = await db.species.find_one({"latin_name": plant['latin_name']}, {"_id": 0, "default_watering_days": 1, "flags": 1})
        flags = (guide or {}).get('flags') or {}
        indoors = None if guide is None else not (flags.get('native_to_na') or flags.get('cut_flower'))
        result = await suggest_watering_schedule(
            plant.get('common_name', ''), plant.get('latin_name', ''),
            plant.get('grow_medium', 'soil'), location, (user or {}).get('hemisphere'),
            default_days=(guide or {}).get('default_watering_days'), indoors=indoors,
        )
        await entitlements.record_call(db, current_user['user_id'], "ai_schedule")
        await db.plants.update_one(
            {"id": plant_id},
            {"$set": {
                "watering_frequency_days": result['days'],
                "watering_frequency_source": "ai",
                "watering_frequency_set_at": datetime.now(timezone.utc).isoformat(),
                "schedule_review_acknowledged_at": None,
                "next_water_due": (datetime.now(timezone.utc) + timedelta(days=result['days'])).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat()
            }}
        )
        return result
    except Exception as e:
        logger.error(f"AI schedule error: {e}")
        raise HTTPException(status_code=500, detail="We couldn't make a schedule just now. Please try again.")

@api_router.get("/plants/{plant_id}/timeline")
async def get_plant_timeline(plant_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    logs = await db.care_logs.find({"plant_id": plant_id}, {"_id": 0}).sort("logged_at", -1).limit(50).to_list(50)
    return [serialize_doc(l) for l in logs]

@api_router.get("/plants/{plant_id}/biography")
async def get_plant_biography(plant_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    if plant.get('biography'):
        return {"biography": plant['biography'], "cached": True}
    return {"biography": None, "cached": False}

@api_router.post("/plants/{plant_id}/generate-biography")
async def gen_biography(plant_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    await _ai_guard(current_user)
    care_count = await db.care_logs.count_documents({"plant_id": plant_id})
    plant_data = {
        "common_name": plant.get('common_name'), "nickname": plant.get('nickname'),
        "care_summary": f"{care_count} care actions logged",
        "propagated_from": plant.get('propagated_from_user_id')
    }
    try:
        biography = await generate_plant_biography(plant_data)
        await entitlements.record_call(db, current_user['user_id'], "biography")
        await db.plants.update_one({"id": plant_id}, {"$set": {"biography": biography}})
        return {"biography": biography, "cached": False}
    except Exception as e:
        logger.error(f"Plant biography failed: {e}")
        raise HTTPException(status_code=500, detail="We couldn't write that just now. Please try again.")

# ============ CARE LOG ROUTES ============

class CareLogCreate(BaseModel):
    # Phase 14A.2: support either a single `action` (legacy) OR `actions[]` for
    # multi-action logging in one sweep (e.g. water + mist + rotate).
    action: Optional[str] = Field(None, max_length=40)
    actions: Optional[List[str]] = Field(None, max_length=20)
    notes: Optional[str] = Field(None, max_length=2000)
    root_length_cm: Optional[float] = Field(None, ge=0, le=1000)
    water_level_pct: Optional[int] = Field(None, ge=0, le=100)
    # Soil test (action "soil_check"): what the user felt and what they chose.
    soil_outcome: Optional[str] = None
    soil_decision: Optional[str] = None

class BulkCareLogCreate(BaseModel):
    plant_ids: List[str] = Field(max_length=limits.MAX_BULK_PLANTS)
    # Phase 14A.2: support either a single `action` (legacy) OR `actions[]`.
    action: Optional[str] = Field(None, max_length=40)
    actions: Optional[List[str]] = Field(None, max_length=20)
    notes: Optional[str] = Field(None, max_length=2000)

# Phase 14A.2 — recognized care actions (validation + UI hints)
VALID_CARE_ACTIONS = {
    'water', 'mist', 'fertilize', 'rotate', 'prune', 'check',
    'change_water', 'flush', 'repot', 'propagate', 'photo',
    'clean', 'stake', 'inspect', 'health_check', 'soil_check', 'new_leaf'
}

def _normalize_actions(single: Optional[str], many: Optional[List[str]]) -> List[str]:
    """Return deduped list of action strings, preserving order, rejecting empties."""
    seen = set()
    out: List[str] = []
    candidates: List[str] = []
    if many:
        candidates.extend([a for a in many if a])
    if single:
        candidates.append(single)
    for a in candidates:
        a = (a or '').strip()
        if not a or a in seen:
            continue
        if a not in limits.CARE_ACTIONS:
            raise HTTPException(status_code=400, detail=f"Unknown care action: {a[:40]}")
        seen.add(a)
        out.append(a)
    return out

@api_router.get("/plants/{plant_id}/care-logs")
async def get_care_logs(plant_id: str, current_user: dict = Depends(get_current_user)):
    logs = await db.care_logs.find(
        {"plant_id": plant_id, "user_id": current_user['user_id']}, {"_id": 0}
    ).sort("logged_at", -1).limit(100).to_list(100)
    return [serialize_doc(l) for l in logs]

@api_router.post("/plants/{plant_id}/care-logs")
async def create_care_log(plant_id: str, input: CareLogCreate, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    now = datetime.now(timezone.utc)
    actions = _normalize_actions(input.action, input.actions)
    if not actions:
        raise HTTPException(status_code=400, detail="At least one action is required")
    # Validate a soil test up front so a bad request writes no logs at all.
    if soil_check_mod.SOIL_ACTION in actions:
        try:
            soil_check_mod.soil_fields(soil_check_mod.SOIL_ACTION, input.soil_outcome, input.soil_decision)
        except soil_check_mod.SoilCheckError as e:
            raise HTTPException(status_code=400, detail=str(e))
    # Phase 14A.2: share a group_id across multi-action logs created together so
    # the timeline and care log views can collapse them into a single "care sweep".
    group_id = str(uuid.uuid4()) if len(actions) > 1 else None
    logs_out: List[dict] = []
    watering_applied = False
    for act in actions:
        log = {
            "id": str(uuid.uuid4()), "plant_id": plant_id,
            "user_id": current_user['user_id'], "action": act,
            "notes": input.notes or "", "photo_url": "",
            "root_length_cm": input.root_length_cm if act in ('propagate', 'check') else None,
            "water_level_pct": input.water_level_pct if act in ('water', 'change_water', 'flush') else None,
            "logged_at": now.isoformat(), "created_at": now.isoformat(),
            "group_id": group_id,
        }
        log.update(soil_check_mod.soil_fields(act, input.soil_outcome, input.soil_decision))
        await db.care_logs.insert_one(log)
        logs_out.append(log)
        if act in ['water', 'mist', 'change_water', 'flush'] and not watering_applied:
            freq = plant.get('watering_frequency_days', 7)
            await db.plants.update_one(
                {"id": plant_id},
                {"$set": {
                    "last_watered_at": now.isoformat(),
                    "last_care_at": now.isoformat(),
                    "next_water_due": (now + timedelta(days=freq)).isoformat(),
                    "status": "healthy", "updated_at": now.isoformat()
                }}
            )
            watering_applied = True
    if not watering_applied:
        # Any care counts as a check (a soil test, a look, a note), so the plant stops reading "No checks yet".
        await db.plants.update_one({"id": plant_id}, {"$set": {"last_care_at": now.isoformat(), "updated_at": now.isoformat()}})
    # Soil checks, looks and photos count as weekly check-ins; they are read straight from these logs.
    await check_and_award_badges(current_user['user_id'])
    # Phase 11C — mission hook + first-care celebration signal
    user_doc = await db.users.find_one({"id": current_user['user_id']})
    first_care_pending = not bool((user_doc or {}).get('first_care_celebrated'))
    mission_completed = await missions_mod.on_care_log(db, current_user['user_id'], logs_out)
    # Legacy shape: return the primary (first) log for backward compatibility,
    # plus the full list under `_meta.logs` for the new multi-action UI.
    primary = serialize_doc({k: v for k, v in logs_out[0].items() if k != '_id'})
    primary['_meta'] = {
        'first_care_pending': first_care_pending,
        'mission_just_completed': bool(mission_completed),
        'mission': mission_completed,
        'actions': actions,
        'group_id': group_id,
        'logs': [serialize_doc({k: v for k, v in l.items() if k != '_id'}) for l in logs_out],
    }
    if soil_check_mod.SOIL_ACTION in actions:
        primary['_meta']['soil_coaching'] = soil_check_mod.soil_coaching(input.soil_outcome, input.soil_decision)
    return primary

@api_router.post("/care-logs/bulk")
async def bulk_care_log(input: BulkCareLogCreate, current_user: dict = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    actions = _normalize_actions(input.action, input.actions)
    if not actions:
        raise HTTPException(status_code=400, detail="At least one action is required")
    if soil_check_mod.SOIL_ACTION in actions:
        raise HTTPException(status_code=400, detail="A soil test is logged one plant at a time.")
    if not input.plant_ids:
        raise HTTPException(status_code=400, detail="Select at least one plant")
    group_id = str(uuid.uuid4())
    logs: List[dict] = []
    plants_affected = 0
    for plant_id in input.plant_ids:
        plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
        if not plant:
            continue
        plants_affected += 1
        watering_applied = False
        for act in actions:
            log = {
                "id": str(uuid.uuid4()), "plant_id": plant_id,
                "user_id": current_user['user_id'], "action": act,
                "notes": input.notes or "", "photo_url": "",
                "logged_at": now.isoformat(), "created_at": now.isoformat(),
                "group_id": group_id,
            }
            await db.care_logs.insert_one(log)
            logs.append(log)
            if act in ['water', 'mist', 'change_water', 'flush'] and not watering_applied:
                freq = plant.get('watering_frequency_days', 7)
                await db.plants.update_one(
                    {"id": plant_id},
                    {"$set": {
                        "last_watered_at": now.isoformat(),
                        "next_water_due": (now + timedelta(days=freq)).isoformat(),
                        "status": "healthy", "updated_at": now.isoformat()
                    }}
                )
                watering_applied = True
    # Soil checks, looks and photos count as weekly check-ins; they are read straight from these logs.
    await check_and_award_badges(current_user['user_id'])
    # Phase 11C — mission hook (any log)
    if logs:
        await missions_mod.on_care_log(db, current_user['user_id'], logs)
    return {
        "logged": len(logs),
        "plants_affected": plants_affected,
        "actions": actions,
        "group_id": group_id,
    }

@api_router.get("/care-logs/due-today")
async def get_due_today(current_user: dict = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).isoformat()
    plants = await db.plants.find({
        "user_id": current_user['user_id'],
        "is_archived": {"$ne": True},
        "next_water_due": {"$lte": tomorrow}
    }, {"_id": 0}).sort("next_water_due", 1).to_list(100)
    # Someone who has just been watered is done for now; the list is what is still waiting for care.
    plants = [p for p in plants if not watered_recently(p, now)]
    for p in plants:
        p['status'] = calculate_plant_status(p)
        p['status_reason'] = compute_status_reason(p, p['status'])
    await attach_species_toxicity(plants)
    return [serialize_doc(p) for p in plants]

# ============ FILE UPLOAD ============

ALLOWED_IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'gif'}


MAX_STORED_FILES_PER_USER = 1000  # photos kept per account; deleted ones don't count


async def _upload_guard(user_id: str):
    """Before a photo is read: a rate limit per account, and a ceiling on how many files one account can keep."""
    rate_limit.check(f"upload:user:{user_id}", rate_limit.UPLOAD_USER)
    kept = await db.files.count_documents({"user_id": user_id, "is_deleted": False})
    if kept >= MAX_STORED_FILES_PER_USER:
        raise HTTPException(status_code=403, detail="You've reached the photo storage limit. Delete some photos to add more.")


async def _read_validated_image(file: UploadFile, user_id: str):
    """Read an uploaded photo and refuse anything that isn't one: a file type that isn't an image, an empty file,
    one over the size limit, or bytes that aren't really a JPEG, PNG, WebP or GIF. Returns (data, extension, the type
    found in the bytes). The client's own file name and content type are never trusted."""
    await _upload_guard(user_id)
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "png"
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"File type .{ext} not allowed")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="That file is empty")
    if len(data) > limits.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File too large (max 10MB)")
    sniffed = limits.sniff_image_type(data)
    if not sniffed:
        raise HTTPException(status_code=400, detail="That file isn't a supported image (JPEG, PNG, WebP or GIF)")
    return data, ext, sniffed


@api_router.post("/upload")
async def upload_file(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    data, ext, sniffed = await _read_validated_image(file, current_user['user_id'])
    path = generate_storage_path(current_user['user_id'], ext)
    try:
        result = put_object(path, data, sniffed)
        file_doc = {
            "id": str(uuid.uuid4()), "storage_path": result["path"],
            "original_filename": file.filename,
            "content_type": sniffed, "size": result["size"],
            "user_id": current_user['user_id'], "is_deleted": False,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.files.insert_one(file_doc)
        return {"path": result["path"], "id": file_doc["id"], "size": result["size"]}
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(status_code=500, detail="Upload failed. Please try again.")

SERVED_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}


@api_router.get("/auth/file-token")
async def file_token(current_user: dict = Depends(get_current_user)):
    """A short-lived token for photo links (?ft=), which can read files and nothing else."""
    return {"token": create_file_token(current_user['user_id']), "expires_in": auth_module.FILE_TOKEN_EXPIRE_MINUTES * 60}


async def _can_see_post(post: dict, viewer_id: str) -> bool:
    """A post is for its author and for people who share a grove with the author, which is the same rule the feed uses."""
    if post['user_id'] == viewer_id:
        return True
    mine = await db.grove_members.find({"user_id": viewer_id}).to_list(200)
    grove_ids = [m['grove_id'] for m in mine]
    return bool(grove_ids) and bool(await db.grove_members.find_one(
        {"user_id": post['user_id'], "grove_id": {"$in": grove_ids}}
    ))


async def _may_read_file(path: str, viewer_id: str) -> bool:
    """Whether this signed-in person may read the file: their own, or one the app already shows them."""
    if owns_path(path, viewer_id):
        return True
    if await db.bouquets.find_one({"photo_url": path}):  # the shared bouquet page is public
        return True
    # The cover photo of a plant its owner listed for swap, which is what the swap deck shows.
    listed = await db.plants.find_one({"photo_url": path, "offered_for_swap": True, "is_archived": {"$ne": True}})
    if listed:
        owner = await db.users.find_one({"id": listed.get('user_id')}) or {}
        if owner.get('collection_public') is not False:
            return True
    post = await db.posts.find_one({"photo_url": path})
    if post and await _can_see_post(post, viewer_id):
        return True
    comment = await db.comments.find_one({"photo_url": path})
    if comment:
        parent = await db.posts.find_one({"id": comment.get('post_id')})
        if parent and await _can_see_post(parent, viewer_id):
            return True
    message = await db.grove_messages.find_one({"photo_path": path, "is_deleted": False})
    if message and await db.grove_members.find_one({"grove_id": message['grove_id'], "user_id": viewer_id}):
        return True
    return False


@api_router.get("/files/{path:path}")
async def download_file(path: str, ft: Optional[str] = None, current_user: dict = Depends(get_optional_user)):
    # A file is private to its owner. Other people can read it only where the app already shows it to them (see
    # _may_read_file). The caller is known by the Authorization header or by a file token in the link (an <img>
    # can't send a header). The one open case is a bouquet photo, because the shared bouquet page (/bouquet/:slug)
    # shows it to visitors who have no account.
    viewer_id = current_user['user_id'] if current_user else None
    if not viewer_id and ft:
        try:
            holder = decode_file_token(ft)
            if await db.users.find_one({"id": holder['user_id']}):
                viewer_id = holder['user_id']
        except HTTPException:
            viewer_id = None
    if not viewer_id:
        if not await db.bouquets.find_one({"photo_url": path}):
            raise HTTPException(status_code=401, detail="Not authenticated")
    elif not await _may_read_file(path, viewer_id):
        raise HTTPException(status_code=404, detail="File not found")  # same answer as a file that isn't there
    try:
        data, content_type = get_object(path)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")
    # Only real image types are served as themselves; anything else downloads as plain bytes, never as a page.
    if content_type not in SERVED_IMAGE_TYPES:
        content_type = 'application/octet-stream'
    return Response(content=data, media_type=content_type, headers={"X-Content-Type-Options": "nosniff"})

class ValidatePhotoInput(BaseModel):
    path: str  # storage path returned by /api/upload


PHOTO_VALIDATION_SYSTEM = (
    "You are a careful visual reviewer for FloraGrove, a plant care app. "
    "Evaluate a user-submitted plant photo for basic quality so they get gentle, "
    "encouraging guidance before it becomes their plant's profile photo. "
    "Return ONLY a JSON object — no prose, no code fences."
)

PHOTO_VALIDATION_PROMPT = (
    "Look at this plant photo and check:\n"
    "1. Is there clearly a plant visible?\n"
    "2. Is the plant the main subject?\n"
    "3. Is the image extremely blurry?\n"
    "4. Is the image extremely dark?\n\n"
    "Return JSON with EXACTLY these fields:\n"
    "{\n"
    '  "hasPlant": boolean,\n'
    '  "isMainSubject": boolean,\n'
    '  "isBlurry": boolean,\n'
    '  "isDark": boolean,\n'
    '  "accepted": boolean,\n'
    '  "feedback": string\n'
    "}\n"
    "Rules: accepted = hasPlant AND isMainSubject AND NOT isBlurry AND NOT isDark. "
    "If accepted, set feedback to an empty string. "
    "If not accepted, feedback is ONE short warm sentence in American English naming "
    "the single biggest issue and suggesting a gentle fix."
)


@api_router.post("/plants/validate-photo")
async def validate_plant_photo(input: ValidatePhotoInput, current_user: dict = Depends(get_current_user)):
    """Run a Claude-vision quality check on a plant photo. Caches result per
    (user_id + photo hash) so the same photo is never validated twice."""
    import hashlib
    if not owns_path(input.path, current_user['user_id']):
        raise HTTPException(status_code=403, detail="That photo isn't yours")
    # Fetch the uploaded photo from storage
    try:
        data, content_type = get_object(input.path)
    except Exception:
        raise HTTPException(status_code=404, detail="Photo not found at that path")

    photo_hash = hashlib.sha256(data).hexdigest()

    # Cache
    cached = await db.photo_validations.find_one({
        "user_id": current_user['user_id'],
        "photo_hash": photo_hash,
    })
    if cached:
        return {
            "cached": True,
            "checked": True,
            "hasPlant": cached.get('hasPlant', True),
            "isMainSubject": cached.get('isMainSubject', True),
            "isBlurry": cached.get('isBlurry', False),
            "isDark": cached.get('isDark', False),
            "accepted": cached.get('accepted', True),
            "feedback": cached.get('feedback', ''),
        }

    # Call Claude vision
    await _ai_guard(current_user)
    import base64 as _b64
    img_b64 = _b64.b64encode(data).decode('utf-8')
    try:
        response = await call_claude_vision(PHOTO_VALIDATION_SYSTEM, PHOTO_VALIDATION_PROMPT, img_b64)
        await entitlements.record_call(db, current_user['user_id'], "validate_photo")
        parsed = parse_json_response(response)
        if not isinstance(parsed, dict):
            raise ValueError("the reply was not an object")
    except Exception as e:
        logger.exception("Photo validation error")
        # The check could not run. Say so rather than reporting a pass: "accepted" is None, so nothing can mistake
        # an unchecked photo for a good one. The person is not blocked, and nothing is cached.
        return {
            "cached": False,
            "checked": False,
            "accepted": None,
            "feedback": "",
            "error": "validation_unavailable",
        }

    # Normalize
    has_plant = bool(parsed.get('hasPlant', True))
    is_main = bool(parsed.get('isMainSubject', True))
    is_blurry = bool(parsed.get('isBlurry', False))
    is_dark = bool(parsed.get('isDark', False))
    accepted = has_plant and is_main and not is_blurry and not is_dark
    feedback = str(parsed.get('feedback') or '').strip()
    if accepted:
        feedback = ''

    # Persist cache
    await db.photo_validations.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user['user_id'],
        "photo_hash": photo_hash,
        "path": input.path,
        "hasPlant": has_plant,
        "isMainSubject": is_main,
        "isBlurry": is_blurry,
        "isDark": is_dark,
        "accepted": accepted,
        "feedback": feedback,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    return {
        "cached": False,
        "checked": True,
        "hasPlant": has_plant,
        "isMainSubject": is_main,
        "isBlurry": is_blurry,
        "isDark": is_dark,
        "accepted": accepted,
        "feedback": feedback,
    }


# ============ Phase 13 — AI plant identification (single + room scan + batch) ============

class IdentifyPlantInput(BaseModel):
    path: Optional[str] = None
    image_base64: Optional[str] = None


def _strip_b64_prefix(s: str) -> str:
    if not s:
        return ""
    if s.startswith("data:"):
        # data:image/jpeg;base64,XXXXX
        try:
            return s.split(",", 1)[1]
        except Exception:
            return s
    return s


async def _resolve_image_b64(payload: IdentifyPlantInput, user_id: str) -> str:
    """Return base64 (no prefix) for the photo. Prefers stored path, which must be the caller's own file.
    A pasted base64 photo has to be a real image under the upload size limit, like any other upload."""
    import base64 as _b64
    import binascii
    if payload.path:
        if not owns_path(payload.path, user_id):
            raise HTTPException(status_code=403, detail="That photo isn't yours")
        try:
            data, _ = get_object(payload.path)
        except Exception:
            raise HTTPException(status_code=404, detail="Photo not found at that path")
        return _b64.b64encode(data).decode('utf-8')
    if payload.image_base64:
        stripped = _strip_b64_prefix(payload.image_base64)
        # Check the length before decoding so a huge string is never turned into bytes.
        if len(stripped) > (limits.MAX_UPLOAD_BYTES * 4) // 3 + 8:
            raise HTTPException(status_code=400, detail="File too large (max 10MB)")
        try:
            data = _b64.b64decode(stripped, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=400, detail="That photo couldn't be read")
        if len(data) > limits.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="File too large (max 10MB)")
        if not limits.sniff_image_type(data):
            raise HTTPException(status_code=400, detail="That file isn't a supported image (JPEG, PNG, WebP or GIF)")
        return stripped
    raise HTTPException(status_code=400, detail="Provide either `path` or `image_base64`.")


# ---------- Help my plant: the help_diagnosis experiment ----------

import experiments  # noqa: E402
import photo_diagnosis  # noqa: E402
import entitlements  # noqa: E402


async def _ai_guard(current_user: dict, *, uses_free_id: bool = False, needs_pro: bool = False) -> bool:
    """Refuse before any model call is made. Returns whether the account is Pro.

    402 means the plan doesn't include it (Pro only, or the free photo IDs are used up); 429 means a cost cap was hit.
    Both carry a code and words that say what the person can still do. See entitlements.py.
    """
    uid = current_user["user_id"]
    user = await db.users.find_one({"id": uid}) or {}
    pro = entitlements.is_pro(user)
    cap = await entitlements.over_cap(db, uid)
    # From here nothing waits: the checks and the reservation happen in one step, so parallel requests can't all
    # pass before any of them is counted. over_cap already counts the calls that are on their way.
    if needs_pro and not pro:
        raise HTTPException(status_code=402, detail=entitlements.pro_required_detail())
    free = uses_free_id and not pro
    if free and entitlements.free_ids_left(user) - entitlements.pending(uid, free=True) <= 0:
        raise HTTPException(status_code=402, detail=entitlements.free_limit_detail())
    if cap:
        raise HTTPException(status_code=429, detail=entitlements.cap_detail(cap))
    entitlements.reserve(uid, free=free)
    return pro


@api_router.get("/entitlements/me")
async def my_entitlements(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    return entitlements.summary(user)


class ExperimentEventInput(BaseModel):
    experiment: str
    event: str
    props: Dict[str, str] = Field(default_factory=dict)


class DiagnosePhotoInput(IdentifyPlantInput):
    soil_answer: Literal["dry", "damp", "wet", "not_checked"]


async def _log_experiment_event(user_id: str, experiment: str, event: str, props: dict = None):
    await db.experiment_events.insert_one({
        "user_id": user_id, "experiment": experiment, "arm": experiments.assign(user_id, experiment),
        "event": event, "props": props or {}, "at": datetime.now(timezone.utc).isoformat(),
    })


@api_router.get("/experiments/help-diagnosis")
async def get_help_diagnosis_arm(current_user: dict = Depends(get_current_user)):
    return {"arm": experiments.assign(current_user["user_id"])}


@api_router.post("/experiments/events")
async def post_experiment_event(body: ExperimentEventInput, current_user: dict = Depends(get_current_user)):
    if not experiments.valid_event(body.experiment, body.event):
        raise HTTPException(status_code=422, detail="Unknown experiment event")
    # Keys are plain names (letters, digits, underscore): no '$' or '.', which have meaning inside a database document.
    props = {str(k): str(v)[:80] for k, v in body.props.items() if re.fullmatch(r'[A-Za-z0-9_]{1,40}', str(k))}
    props = dict(list(props.items())[:5])
    await _log_experiment_event(current_user["user_id"], body.experiment, body.event, props)
    return {"ok": True}


@api_router.post("/plants/diagnose-photo")
async def diagnose_photo(body: DiagnosePhotoInput, current_user: dict = Depends(get_current_user)):
    """The photo check. Only people in the photo_check arm can use it, and only after a soil answer."""
    if experiments.assign(current_user["user_id"]) != "photo_check":
        raise HTTPException(status_code=403, detail="The photo check isn't available")
    await _ai_guard(current_user, needs_pro=entitlements.diagnosis_requires_pro())
    if body.soil_answer == "not_checked":
        return {"needsSoilCheck": True, "message": "Check the soil first: push a finger in two knuckles deep, then tell us how it feels."}
    img_b64 = await _resolve_image_b64(body, current_user['user_id'])
    try:
        response = await call_claude_vision(
            photo_diagnosis.DIAGNOSIS_SYSTEM, photo_diagnosis.build_prompt(body.soil_answer), img_b64)
        await entitlements.record_call(db, current_user["user_id"], "diagnosis")  # the model answered: counted
        result = photo_diagnosis.finish(parse_json_response(response))
    except Exception:
        logger.exception("diagnose_photo Claude error")
        await _log_experiment_event(current_user["user_id"], experiments.HELP_DIAGNOSIS, "photo_check_failed")
        return {"error": "diagnosis_unavailable", "message": "The photo check isn't available right now. The symptom list still works."}
    await _log_experiment_event(
        current_user["user_id"], experiments.HELP_DIAGNOSIS, "photo_check_result",
        {"confidence": result["confidence"], "soil": body.soil_answer})
    return result


IDENTIFY_SYSTEM = (
    "You are a botanist and plant health expert analyzing a plant photograph "
    "for the FloraGrove app. Always answer in warm American English, never punitive. "
    "Return ONLY a single valid JSON object — no prose, no markdown, no code fences."
)

IDENTIFY_PROMPT = (
    "Identify the plant in this image and assess its visible health. "
    "Return ONLY a JSON object with EXACTLY these fields:\n"
    "{\n"
    '  "commonName": "string",\n'
    '  "latinName": "string",\n'
    '  "confidence": number (0.0-1.0),\n'
    '  "nicknameSuggestion": "string — one warm, personality-based nickname, 2-3 syllables max",\n'
    '  "wateringFrequencyDays": number,\n'
    '  "wateringReason": "string — one short sentence",\n'
    '  "healthScore": number (0-100),\n'
    '  "healthSummary": "string — one warm sentence about visible health",\n'
    '  "healthFlags": [\n'
    '    {"issue": "string", "severity": "low|medium|high", "suggestion": "string"}\n'
    '  ],\n'
    '  "growMedium": "soil|leca|water|unknown",\n'
    '  "isConfident": boolean\n'
    "}\n"
    "If the image is unclear, set isConfident=false but still give your best guess "
    "with a lower confidence score."
)


IDENTIFY_SAFETY_MIN_CONFIDENCE = 0.7


@api_router.post("/plants/identify")
async def identify_plant(input: IdentifyPlantInput, current_user: dict = Depends(get_current_user)):
    pro = await _ai_guard(current_user, uses_free_id=True)
    img_b64 = await _resolve_image_b64(input, current_user['user_id'])
    # Default response shape — used both for AI-fail and low-confidence paths
    fallback = {
        "identified": False,
        "isConfident": False,
        "commonName": "",
        "latinName": "",
        "confidence": 0.0,
        "nicknameSuggestion": "",
        "wateringFrequencyDays": 7,
        "wateringReason": "",
        "healthScore": 80,
        "healthSummary": "",
        "healthFlags": [],
        "growMedium": "unknown",
    }
    try:
        response = await call_claude_vision(IDENTIFY_SYSTEM, IDENTIFY_PROMPT, img_b64)
    except Exception:
        logger.exception("identify_plant Claude error")
        entitlements.release(current_user["user_id"], free=not pro)  # the model never answered, so nothing was spent
        return {
            **fallback,
            "error": "identification_failed",
            "message": "Identification unavailable — you can enter details manually.",
        }
    # The model answered, so the call is counted even if the answer can't be read.
    await entitlements.record_call(db, current_user["user_id"], "identify")
    try:
        parsed = parse_json_response(response)
        if not isinstance(parsed, dict):
            raise ValueError("the reply was not an object")
    except Exception:
        logger.exception("identify_plant could not read the reply")
        return {
            **fallback,
            "error": "identification_failed",
            "message": "Identification unavailable — you can enter details manually.",
        }
    # Normalize fields with defaults
    common = (parsed.get('commonName') or '').strip()
    latin = (parsed.get('latinName') or '').strip()
    confidence = float(parsed.get('confidence') or 0.0)
    confidence = max(0.0, min(1.0, confidence))
    is_confident = bool(parsed.get('isConfident', confidence >= 0.7))
    health_score = int(parsed.get('healthScore') or 80)
    health_score = max(0, min(100, health_score))
    flags_raw = parsed.get('healthFlags') or []
    flags: List[dict] = []
    for f in flags_raw if isinstance(flags_raw, list) else []:
        if isinstance(f, dict):
            flags.append({
                "issue": str(f.get('issue') or '')[:200],
                "severity": str(f.get('severity') or 'low'),
                "suggestion": str(f.get('suggestion') or '')[:240],
            })
    out = {
        "identified": is_confident and bool(common),
        "isConfident": is_confident,
        "commonName": common or "Unknown plant",
        "latinName": latin,
        "confidence": confidence,
        "nicknameSuggestion": (parsed.get('nicknameSuggestion') or '').strip()[:32],
        "wateringFrequencyDays": int(parsed.get('wateringFrequencyDays') or 7),
        "wateringReason": (parsed.get('wateringReason') or '').strip(),
        "healthScore": health_score,
        "healthSummary": (parsed.get('healthSummary') or '').strip(),
        "healthFlags": flags,
        "growMedium": parsed.get('growMedium') if parsed.get('growMedium') in ['soil', 'leca', 'water', 'unknown'] else 'unknown',
    }
    if not is_confident:
        out["message"] = "We're not fully sure on this one — try a closer photo in better light, or enter the name yourself."
    # Toxicity and the "why" facts come from Grove's species library, not the model.
    # TODO(api): the vision prompt returns no reason or runner-up guesses. To show
    # matched traits and top guesses, add e.g. "matchedTraits": [str] and
    # "alternatives": [{"commonName", "latinName", "confidence"}] to IDENTIFY_PROMPT.
    match = await find_library_species(latin_name=latin) if latin else None
    # Pet safety is sent only for a confident identification (the same 0.7 bar the app uses for its
    # "we think this might be" screen). A shaky guess reads as unknown, never as non-toxic.
    confident_id = out["identified"] and confidence >= IDENTIFY_SAFETY_MIN_CONFIDENCE
    out["toxicity"] = (match or {}).get('toxicity') if confident_id else None
    out["libraryMatch"] = library_match_summary(match)
    # A free ID is used only by a confident identification, so a blurry photo never costs one of the three.
    if out["identified"] and not pro:
        await entitlements.use_free_id(db, current_user["user_id"])
        out["freeIdsLeft"] = max(0, entitlements.free_ids_left(await db.users.find_one({"id": current_user["user_id"]}) or {}))
    return out


ROOM_SCAN_SYSTEM = (
    "You are a botanist analyzing a room photo for the FloraGrove app. "
    "Identify EVERY plant visible. Always answer in warm American English. "
    "Return ONLY a single valid JSON object — no prose, no markdown."
)

ROOM_SCAN_PROMPT = (
    "Find every plant in this image. For each, provide a bounding box as percentages "
    "of the full image (xPercent and yPercent are the top-left corner). "
    "Return ONLY JSON with EXACTLY these fields:\n"
    "{\n"
    '  "plantsFound": number,\n'
    '  "roomDescription": "string",\n'
    '  "plants": [\n'
    "    {\n"
    '      "id": "plant_1",\n'
    '      "commonName": "string",\n'
    '      "latinName": "string",\n'
    '      "confidence": number (0.0-1.0),\n'
    '      "nicknameSuggestion": "string",\n'
    '      "wateringFrequencyDays": number,\n'
    '      "healthScore": number (0-100),\n'
    '      "healthSummary": "string",\n'
    '      "growMedium": "soil|leca|water|unknown",\n'
    '      "boundingBox": {"xPercent": number, "yPercent": number, "widthPercent": number, "heightPercent": number},\n'
    '      "notes": "string"\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "Include every visible plant, even partial ones. If unsure, lower the confidence rather than skipping. "
    "Return an empty plants array if no plants are visible."
)


def _safe_box(box: dict) -> Optional[dict]:
    """Clip to image bounds and reject implausibly small boxes (< 5% area)."""
    if not isinstance(box, dict):
        return None
    try:
        x = max(0.0, min(100.0, float(box.get('xPercent', 0))))
        y = max(0.0, min(100.0, float(box.get('yPercent', 0))))
        w = max(0.0, min(100.0 - x, float(box.get('widthPercent', 0))))
        h = max(0.0, min(100.0 - y, float(box.get('heightPercent', 0))))
    except Exception:
        return None
    area = w * h
    if area < 25.0:  # less than 5% × 5% of image — too small / implausible
        return None
    return {"xPercent": x, "yPercent": y, "widthPercent": w, "heightPercent": h}


@api_router.post("/plants/scan-room")
async def scan_room(input: IdentifyPlantInput, current_user: dict = Depends(get_current_user)):
    """Scan a room photo and identify every visible plant using Claude vision."""
    await _ai_guard(current_user)
    img_b64 = await _resolve_image_b64(input, current_user['user_id'])
    fallback = {"plantsFound": 0, "roomDescription": "", "plants": []}
    try:
        response = await call_claude_vision(ROOM_SCAN_SYSTEM, ROOM_SCAN_PROMPT, img_b64)
        await entitlements.record_call(db, current_user["user_id"], "scan_room")  # the model answered: counted
        parsed = parse_json_response(response)
        if not isinstance(parsed, dict):
            raise ValueError("the reply was not an object")
    except Exception:
        logger.exception("scan_room Claude error")
        return {**fallback, "error": "scan_failed", "message": "Room scan unavailable — try adding plants individually."}

    plants_raw = parsed.get('plants') or []
    plants_out = []
    for p in plants_raw:
        if not isinstance(p, dict):
            continue
        confidence = max(0.0, min(1.0, float(p.get('confidence') or 0.0)))
        health_score = max(0, min(100, int(p.get('healthScore') or 80)))
        box = _safe_box(p.get('boundingBox'))
        plants_out.append({
            "id": p.get('id', f"plant_{len(plants_out) + 1}"),
            "commonName": (p.get('commonName') or 'Unknown plant').strip(),
            "latinName": (p.get('latinName') or '').strip(),
            "confidence": confidence,
            "nicknameSuggestion": (p.get('nicknameSuggestion') or '').strip()[:32],
            "wateringFrequencyDays": int(p.get('wateringFrequencyDays') or 7),
            "healthScore": health_score,
            "healthSummary": (p.get('healthSummary') or '').strip(),
            "growMedium": p.get('growMedium') if p.get('growMedium') in ['soil', 'leca', 'water', 'unknown'] else 'unknown',
            "boundingBox": box,
            "notes": (p.get('notes') or '').strip()[:200],
        })

    return {
        "plantsFound": len(plants_out),
        "roomDescription": (parsed.get('roomDescription') or '').strip(),
        "plants": plants_out,
    }


class BatchPlantItem(BaseModel):
    common_name: str = Field(min_length=1, max_length=120)
    latin_name: Optional[str] = Field(None, max_length=120)
    nickname: Optional[str] = Field(None, max_length=60)
    grow_medium: str = Field("soil", pattern=limits.GROW_MEDIUM_PATTERN)
    watering_frequency_days: Optional[int] = Field(None, ge=1, le=limits.MAX_WATERING_DAYS)
    photo_url: str  # already-uploaded storage path
    ai_identified: bool = True
    ai_confidence: Optional[float] = None
    ai_health_score: Optional[int] = None
    ai_health_summary: Optional[str] = None


class BatchPlantsInput(BaseModel):
    plants: List[BatchPlantItem] = Field(max_length=50)
    room: Optional[str] = None


@api_router.post("/plants/batch")
async def batch_create_plants(input: BatchPlantsInput, current_user: dict = Depends(get_current_user)):
    if not input.plants:
        raise HTTPException(status_code=400, detail="No plants supplied")
    for item in input.plants:
        item.photo_url = _own_photo(item.photo_url, current_user['user_id'])

    await _require_plant_room(current_user['user_id'], adding=len(input.plants))

    now = datetime.now(timezone.utc)
    created: List[dict] = []
    failed: List[dict] = []
    for item in input.plants:
        try:
            if not item.photo_url:
                failed.append({"common_name": item.common_name, "error": "missing_photo_url"})
                continue
            wd = int(item.watering_frequency_days or 7)
            wd = max(1, min(365, wd))
            ai_conf = item.ai_confidence
            if ai_conf is not None:
                try:
                    ai_conf = max(0.0, min(1.0, float(ai_conf)))
                except Exception:
                    ai_conf = None
            ai_health = None
            if item.ai_health_score is not None:
                try:
                    ai_health = max(0, min(100, int(item.ai_health_score)))
                except Exception:
                    ai_health = None
            plant = {
                "id": str(uuid.uuid4()),
                "user_id": current_user['user_id'],
                "common_name": item.common_name,
                "latin_name": item.latin_name or "",
                "species_id": None,
                "nickname": item.nickname or "",
                "room": input.room or "",
                "grow_medium": item.grow_medium or "soil",
                "photo_url": item.photo_url,
                "notes": "",
                "photo_required_since": None,
                "acquired_date": now.date().isoformat(),
                "acquired_from": "",
                "propagated_from_plant_id": None,
                "propagated_from_user_id": None,
                "watering_frequency_days": wd,
                "watering_frequency_source": "ai",
                "last_watered_at": now.isoformat(),
                "next_water_due": (now + timedelta(days=wd)).isoformat(),
                "health_score": ai_health if ai_health is not None else 80,
                "status": "healthy",
                "is_archived": False,
                "ai_identified": bool(item.ai_identified),
                "ai_confidence": ai_conf,
                "ai_health_summary": (item.ai_health_summary or "")[:500],
                "ai_health_flags": [],
                "ai_species_confirmed": False,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
            await db.plants.insert_one(plant)
            created.append(serialize_doc({k: v for k, v in plant.items() if k != '_id'}))
        except Exception as e:
            logger.exception("batch_create_plants per-item failure")
            failed.append({"common_name": item.common_name, "error": "Couldn't add this plant."})

    if created:
        await check_and_award_badges(current_user['user_id'])

    return {"created": len(created), "failed": len(failed), "plants": created, "failures": failed}


@api_router.post("/plants/{plant_id}/photo")
async def upload_plant_photo(plant_id: str, file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    data, ext, sniffed = await _read_validated_image(file, current_user['user_id'])
    path = generate_storage_path(current_user['user_id'], ext)
    try:
        result = put_object(path, data, sniffed)
        now_iso = datetime.now(timezone.utc).isoformat()
        # Phase 14A.2 — also append to the plant's photo gallery (cap 10). The
        # gallery is the source of truth for the photo-driven growth timeline
        # coming in Phase 14B.
        photo_entry = {
            "id": str(uuid.uuid4()),
            "path": result["path"],
            "taken_at": now_iso,
            "uploaded_at": now_iso,
            "caption": "",
            "is_cover": True,
        }
        # Demote any existing cover so there's exactly one cover.
        existing = list(plant.get('photos') or [])
        for p in existing:
            p['is_cover'] = False
        existing.insert(0, photo_entry)
        # Enforce 10-photo cap — prefer to keep the newest 10.
        if len(existing) > 10:
            existing = existing[:10]
        await db.plants.update_one(
            {"id": plant_id},
            {"$set": {
                "photo_url": result["path"],
                "photos": existing,
                "photo_required_since": None,
                "updated_at": now_iso,
            }}
        )
        file_doc = {
            "id": str(uuid.uuid4()), "storage_path": result["path"],
            "original_filename": file.filename, "content_type": file.content_type,
            "size": result["size"], "user_id": current_user['user_id'],
            "plant_id": plant_id, "is_deleted": False,
            "created_at": now_iso,
        }
        await db.files.insert_one(file_doc)
        await record_check_in(current_user['user_id'], check_ins_mod.KIND_PHOTO)
        await missions_mod.on_photo_upload(db, current_user['user_id'])
        await check_and_award_badges(current_user['user_id'])
        return {"path": result["path"], "size": result["size"], "photo_id": photo_entry["id"]}
    except Exception as e:
        logger.error(f"Plant cover photo upload failed: {e}")
        raise HTTPException(status_code=500, detail="Upload failed. Please try again.")

# Phase 14A.2 — Multi-photo gallery endpoints. Up to 10 photos per plant, each
# with a `taken_at` timestamp that feeds the photo-driven growth timeline.

PLANT_PHOTO_CAP = 10

class PlantPhotoPatch(BaseModel):
    caption: Optional[str] = None
    taken_at: Optional[str] = None
    is_cover: Optional[bool] = None

@api_router.get("/plants/{plant_id}/photos")
async def list_plant_photos(plant_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    photos = list(plant.get('photos') or [])
    # Sort by taken_at desc, fallback to uploaded_at
    def _sort_key(p):
        return p.get('taken_at') or p.get('uploaded_at') or ''
    photos.sort(key=_sort_key, reverse=True)
    return {"photos": photos, "cap": PLANT_PHOTO_CAP, "count": len(photos)}

@api_router.post("/plants/{plant_id}/photos")
async def add_plant_photo(
    plant_id: str,
    file: UploadFile = File(...),
    taken_at: Optional[str] = Form(None),
    caption: Optional[str] = Form(None),
    current_user: dict = Depends(get_current_user),
):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    existing = list(plant.get('photos') or [])
    if len(existing) >= PLANT_PHOTO_CAP:
        raise HTTPException(
            status_code=400,
            detail=f"Photo limit reached ({PLANT_PHOTO_CAP}). Delete a photo to add a new one.",
        )
    data, ext, sniffed = await _read_validated_image(file, current_user['user_id'])
    path = generate_storage_path(current_user['user_id'], ext)
    try:
        result = put_object(path, data, sniffed)
    except Exception as e:
        logger.error(f"Plant photo upload failed: {e}")
        raise HTTPException(status_code=500, detail="Upload failed. Please try again.")
    now_iso = datetime.now(timezone.utc).isoformat()
    # Validate taken_at (ISO8601). If invalid or missing, default to now.
    taken_iso = now_iso
    if taken_at:
        try:
            # Accept both naive date and full ISO; coerce to ISO-8601 UTC
            dt = datetime.fromisoformat(taken_at.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            taken_iso = dt.astimezone(timezone.utc).isoformat()
        except (ValueError, TypeError):
            taken_iso = now_iso
    is_first = len(existing) == 0
    photo_entry = {
        "id": str(uuid.uuid4()),
        "path": result["path"],
        "taken_at": taken_iso,
        "uploaded_at": now_iso,
        "caption": (caption or '').strip(),
        "is_cover": is_first,  # first photo auto-becomes cover
    }
    existing.append(photo_entry)
    update = {"photos": existing, "updated_at": now_iso}
    if is_first:
        update["photo_url"] = result["path"]
        update["photo_required_since"] = None
    await db.plants.update_one({"id": plant_id}, {"$set": update})
    await db.files.insert_one({
        "id": str(uuid.uuid4()), "storage_path": result["path"],
        "original_filename": file.filename, "content_type": sniffed,
        "size": result["size"], "user_id": current_user['user_id'],
        "plant_id": plant_id, "is_deleted": False,
        "created_at": now_iso,
    })
    await record_check_in(current_user['user_id'], check_ins_mod.KIND_PHOTO)
    await missions_mod.on_photo_upload(db, current_user['user_id'])
    await check_and_award_badges(current_user['user_id'])
    return {"photo": photo_entry, "count": len(existing), "cap": PLANT_PHOTO_CAP}

@api_router.patch("/plants/{plant_id}/photos/{photo_id}")
async def update_plant_photo(
    plant_id: str, photo_id: str, input: PlantPhotoPatch,
    current_user: dict = Depends(get_current_user),
):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    photos = list(plant.get('photos') or [])
    idx = next((i for i, p in enumerate(photos) if p.get('id') == photo_id), -1)
    if idx < 0:
        raise HTTPException(status_code=404, detail="Photo not found")
    target = photos[idx]
    if input.caption is not None:
        target['caption'] = input.caption.strip()
    if input.taken_at is not None:
        try:
            dt = datetime.fromisoformat(input.taken_at.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            target['taken_at'] = dt.astimezone(timezone.utc).isoformat()
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid taken_at timestamp")
    update = {"photos": photos, "updated_at": datetime.now(timezone.utc).isoformat()}
    if input.is_cover is True:
        for p in photos:
            p['is_cover'] = (p.get('id') == photo_id)
        update["photo_url"] = target.get('path', plant.get('photo_url', ''))
    await db.plants.update_one({"id": plant_id}, {"$set": update})
    return {"photo": target}

@api_router.delete("/plants/{plant_id}/photos/{photo_id}")
async def delete_plant_photo(plant_id: str, photo_id: str, current_user: dict = Depends(get_current_user)):
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    photos = list(plant.get('photos') or [])
    target = next((p for p in photos if p.get('id') == photo_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Photo not found")
    was_cover = bool(target.get('is_cover'))
    photos = [p for p in photos if p.get('id') != photo_id]
    update = {"photos": photos, "updated_at": datetime.now(timezone.utc).isoformat()}
    if was_cover:
        # Promote the newest remaining photo (by taken_at) as the new cover.
        if photos:
            newest = max(
                photos,
                key=lambda p: p.get('taken_at') or p.get('uploaded_at') or '',
            )
            for p in photos:
                p['is_cover'] = (p.get('id') == newest.get('id'))
            update["photos"] = photos
            update["photo_url"] = newest.get('path', '')
        else:
            update["photo_url"] = ''
    # Also soft-delete the file record for auditing
    try:
        await db.files.update_many(
            {"plant_id": plant_id, "storage_path": target.get('path')},
            {"$set": {"is_deleted": True}},
        )
    except Exception:
        pass
    await db.plants.update_one({"id": plant_id}, {"$set": update})
    return {"deleted": photo_id, "remaining": len(photos)}

# ============ ROOMS ============

@api_router.get("/rooms")
async def get_rooms(current_user: dict = Depends(get_current_user)):
    pipeline = [
        {"$match": {"user_id": current_user['user_id'], "is_archived": {"$ne": True}, "room": {"$ne": ""}}},
        {"$group": {"_id": "$room", "count": {"$sum": 1}, "plants": {"$push": {"id": "$id", "common_name": "$common_name", "latin_name": "$latin_name", "nickname": "$nickname", "photo_url": "$photo_url", "status": "$status"}}}},
        {"$sort": {"_id": 1}}
    ]
    rooms = await db.plants.aggregate(pipeline).to_list(50)

    # Each room's light, and each plant's light need from its species (matched by name).
    light_by_room = {d['name']: d.get('light') async for d in db.rooms.find({"user_id": current_user['user_id']})}
    light_docs = await db.species.find({}, {"_id": 0, "common_name": 1, "latin_name": 1, "default_light_level": 1, "light_min": 1, "light_ideal": 1, "sun_sensitive": 1}).to_list(500)
    for d in light_docs:
        d["light_band"] = {k: d.get(k) for k in ("light_min", "light_ideal", "sun_sensitive", "default_light_level")}
        d["need"] = d.get("light_ideal") or d.get("default_light_level")
    band_by_name = species_name_index(light_docs, "light_band")
    need_by_name = species_name_index(light_docs, "need")

    result = []
    for r in rooms:
        light = light_by_room.get(r['_id'])
        fits = []
        for p in r['plants']:
            need = species_lookup_value(p, need_by_name)
            fit = light_fit(light, species_lookup_value(p, band_by_name))
            if need:
                fits.append({"id": p['id'], "name": p.get('nickname') or p.get('common_name'), "need": need, "fit": fit})
        plants_preview = [{k: v for k, v in p.items() if k not in ('latin_name', 'nickname')} for p in r['plants'][:4]]
        result.append({
            "room": r['_id'], "count": r['count'],
            "plants": plants_preview, "overflow": max(0, r['count'] - 4),
            "light": light, "fits": fits,
        })
    return result


class RoomLightInput(BaseModel):
    room: str
    light: Optional[str] = None


@api_router.put("/rooms/light")
async def set_room_light(data: RoomLightInput, current_user: dict = Depends(get_current_user)):
    """Set how much light a room gets. A missing or unknown level clears it."""
    name = data.room.strip()
    if not name or len(name) > 80:
        raise HTTPException(status_code=422, detail="Room name is required")
    light = normalize_light(data.light)
    await db.rooms.update_one(
        {"user_id": current_user['user_id'], "name": name},
        {"$set": {"light": light, "updated_at": datetime.now(timezone.utc).isoformat()},
         "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    return {"room": name, "light": light}

# ============ STATS ============

@api_router.get("/stats/me")
async def get_full_stats(current_user: dict = Depends(get_current_user)):
    return await get_user_stats(current_user['user_id'])

@api_router.get("/stats/me/care-hours")
async def get_care_hours(current_user: dict = Depends(get_current_user)):
    pipeline = [
        {"$match": {"user_id": current_user['user_id']}},
        {"$group": {"_id": "$action", "count": {"$sum": 1}}}
    ]
    breakdown = await db.care_logs.aggregate(pipeline).to_list(20)
    result = {}
    total_minutes = 0
    for item in breakdown:
        action = item['_id']
        count = item['count']
        minutes = CARE_ACTION_MINUTES.get(action, 1) * count
        total_minutes += minutes
        result[action] = {"count": count, "estimated_minutes": minutes}
    result['total_hours'] = round(total_minutes / 60, 1)
    return result

# ============ BOUQUET ROUTES (Phase 3) ============

class BouquetCreate(BaseModel):
    name: Optional[str] = None
    occasion: Optional[str] = None
    received_date: Optional[str] = None
    notes: Optional[str] = None
    personal_note: Optional[str] = None

class BouquetUpdate(BaseModel):
    name: Optional[str] = None
    occasion: Optional[str] = None
    notes: Optional[str] = None
    personal_note: Optional[str] = None
    is_active: Optional[bool] = None
    vase_life_achieved: Optional[int] = None

@api_router.get("/bouquets")
async def get_bouquets(current_user: dict = Depends(get_current_user)):
    bouquets = await db.bouquets.find(
        {"user_id": current_user['user_id']}, {"_id": 0}
    ).sort("created_at", -1).to_list(100)
    return [serialize_doc(b) for b in bouquets]

@api_router.get("/bouquets/limits")
async def get_bouquet_limits(current_user: dict = Depends(get_current_user)):
    """Return tier-aware bouquet limit and usage so the frontend can render a counter/banner."""
    user = await db.users.find_one({"id": current_user['user_id']})
    tier = (user or {}).get('tier', 'free')
    active_count = await db.bouquets.count_documents({
        "user_id": current_user['user_id'],
        "is_active": True
    })
    total_count = await db.bouquets.count_documents({"user_id": current_user['user_id']})
    if not entitlements.is_pro(user):
        max_active = FREE_ACTIVE_BOUQUET_LIMIT
        can_create = active_count < max_active
    else:
        max_active = None
        can_create = True
    return {
        "tier": tier,
        "active_count": active_count,
        "total_count": total_count,
        "max_active": max_active,
        "can_create": can_create,
    }

@api_router.post("/bouquets")
async def create_bouquet(input: BouquetCreate, current_user: dict = Depends(get_current_user)):
    # Free-tier limit: max 2 active bouquets. No gating on viewing/editing.
    await _require_bouquet_room(current_user['user_id'])
    now = datetime.now(timezone.utc)
    slug = secrets.token_urlsafe(8)
    bouquet = {
        "id": str(uuid.uuid4()), "user_id": current_user['user_id'],
        "name": input.name or "My Bouquet",
        "occasion": input.occasion or "",
        "received_date": input.received_date or now.date().isoformat(),
        "photo_url": "", "public_slug": slug,
        "vase_life_expected": None, "vase_life_achieved": None,
        "notes": input.notes or "", "personal_note": input.personal_note or "",
        "florist_user_id": None, "studio_name": "",
        "is_active": True,
        "created_at": now.isoformat(), "updated_at": now.isoformat()
    }
    await db.bouquets.insert_one(bouquet)
    # Phase 14C.3.b — bouquet count badges
    await check_and_award_badges(current_user['user_id'])
    return serialize_doc({k: v for k, v in bouquet.items() if k != '_id'})

@api_router.get("/bouquets/{bouquet_id}")
async def get_bouquet(bouquet_id: str, current_user: dict = Depends(get_current_user)):
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    flowers = await db.bouquet_flowers.find({"bouquet_id": bouquet_id}, {"_id": 0}).to_list(50)
    care_logs = await db.bouquet_care_logs.find(
        {"bouquet_id": bouquet_id}, {"_id": 0}
    ).sort("logged_at", -1).to_list(50)
    result = serialize_doc(bouquet)
    result['flowers'] = [serialize_doc(f) for f in flowers]
    result['care_logs'] = [serialize_doc(l) for l in care_logs]
    return result

@api_router.patch("/bouquets/{bouquet_id}")
async def update_bouquet(bouquet_id: str, input: BouquetUpdate, current_user: dict = Depends(get_current_user)):
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    updates = {k: v for k, v in input.model_dump().items() if v is not None}
    if updates.get('is_active') is True and bouquet.get('is_active') is not True:
        await _require_bouquet_room(current_user['user_id'])  # reactivating takes a place, same as adding one
    updates['updated_at'] = datetime.now(timezone.utc).isoformat()
    await db.bouquets.update_one({"id": bouquet_id}, {"$set": updates})
    updated = await db.bouquets.find_one({"id": bouquet_id})
    return serialize_doc(updated)

@api_router.post("/bouquets/{bouquet_id}/identify")
async def identify_bouquet(bouquet_id: str, current_user: dict = Depends(get_current_user)):
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    # Check if bouquet has a photo
    if not bouquet.get('photo_url'):
        raise HTTPException(status_code=400, detail="Upload a bouquet photo first to identify flowers")
    await _ai_guard(current_user)
    try:
        # Download the photo
        photo_data, _ = get_object(bouquet['photo_url'])
        image_base64 = base64.b64encode(photo_data).decode('utf-8')
        system = "You are a professional florist and botanical expert. Always respond with valid JSON only, no markdown."
        prompt = """Identify all flowers and foliage visible in this bouquet. For each, return:
common_name, latin_name, estimated_stem_count, vase_life_days (realistic integer average), 
care_instructions (2 sentences), ai_confidence (0.0-1.0).
Return ONLY valid JSON array: [{ "common_name": "...", "latin_name": "...", "estimated_stem_count": N, "vase_life_days": N, "care_instructions": "...", "ai_confidence": 0.N }]"""
        response = await call_claude_vision(system, prompt, image_base64)
        await entitlements.record_call(db, current_user["user_id"], "identify_bouquet")
        flowers_data = parse_json_response(response)
        if isinstance(flowers_data, dict) and 'flowers' in flowers_data:
            flowers_data = flowers_data['flowers']
        if not isinstance(flowers_data, list):
            flowers_data = [flowers_data]
        # Save flowers
        min_vase_life = 999
        for f in flowers_data:
            flower_doc = {
                "id": str(uuid.uuid4()), "bouquet_id": bouquet_id,
                "common_name": f.get('common_name', 'Unknown'),
                "latin_name": f.get('latin_name', ''),
                "stem_count": f.get('estimated_stem_count', 1),
                "vase_life_days": f.get('vase_life_days', 7),
                "ai_confidence": f.get('ai_confidence', 0.5),
                "care_instructions": f.get('care_instructions', ''),
                "preserve_note": "", "removed_at": None,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            await db.bouquet_flowers.insert_one(flower_doc)
            if flower_doc['vase_life_days'] < min_vase_life:
                min_vase_life = flower_doc['vase_life_days']
        if min_vase_life < 999:
            await db.bouquets.update_one(
                {"id": bouquet_id},
                {"$set": {"vase_life_expected": min_vase_life, "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
        return {"flowers": flowers_data, "vase_life_expected": min_vase_life if min_vase_life < 999 else None}
    except Exception as e:
        logger.error(f"Bouquet identification failed: {e}")
        raise HTTPException(status_code=500, detail="We couldn't identify those flowers just now. Please try again.")

@api_router.post("/bouquets/{bouquet_id}/identify-text")
async def identify_bouquet_text(bouquet_id: str, current_user: dict = Depends(get_current_user)):
    """Text-based identification when no photo available - describe the bouquet"""
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    description = bouquet.get('notes', '') or bouquet.get('name', 'mixed bouquet')
    await _ai_guard(current_user)
    try:
        system = "You are a professional florist. Always respond with valid JSON only."
        prompt = f"""Based on this bouquet description: "{description}"
Suggest likely flowers that would be in this arrangement. For each, return:
common_name, latin_name, estimated_stem_count, vase_life_days, care_instructions (2 sentences), ai_confidence (0.0-1.0).
Return ONLY valid JSON array: [{{ "common_name": "...", "latin_name": "...", "estimated_stem_count": 3, "vase_life_days": 7, "care_instructions": "...", "ai_confidence": 0.5 }}]"""
        response = await call_claude(system, prompt)
        await entitlements.record_call(db, current_user['user_id'], "bouquet_identify")
        flowers_data = parse_json_response(response)
        if isinstance(flowers_data, dict) and 'flowers' in flowers_data:
            flowers_data = flowers_data['flowers']
        if not isinstance(flowers_data, list):
            flowers_data = [flowers_data]
        min_vase_life = 999
        for f in flowers_data:
            flower_doc = {
                "id": str(uuid.uuid4()), "bouquet_id": bouquet_id,
                "common_name": f.get('common_name', 'Unknown'),
                "latin_name": f.get('latin_name', ''),
                "stem_count": f.get('estimated_stem_count', 1),
                "vase_life_days": f.get('vase_life_days', 7),
                "ai_confidence": f.get('ai_confidence', 0.3),
                "care_instructions": f.get('care_instructions', ''),
                "preserve_note": "", "removed_at": None,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            await db.bouquet_flowers.insert_one(flower_doc)
            if flower_doc['vase_life_days'] < min_vase_life:
                min_vase_life = flower_doc['vase_life_days']
        if min_vase_life < 999:
            await db.bouquets.update_one(
                {"id": bouquet_id},
                {"$set": {"vase_life_expected": min_vase_life, "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
        return {"flowers": flowers_data, "vase_life_expected": min_vase_life if min_vase_life < 999 else None}
    except Exception as e:
        logger.error(f"Text identification failed: {e}")
        raise HTTPException(status_code=500, detail="We couldn't identify those flowers just now. Please try again.")

@api_router.get("/bouquets/{bouquet_id}/care-plan")
async def get_bouquet_care_plan(bouquet_id: str, current_user: dict = Depends(get_current_user)):
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    flowers = await db.bouquet_flowers.find({"bouquet_id": bouquet_id}, {"_id": 0}).to_list(50)
    if not flowers:
        raise HTTPException(status_code=400, detail="No flowers identified yet. Identify flowers first.")
    # Check cache
    if bouquet.get('care_plan'):
        return bouquet['care_plan']
    await _ai_guard(current_user)
    try:
        flower_info = ", ".join([f"{f.get('common_name', '')} (vase life {f.get('vase_life_days', 7)}d)" for f in flowers])
        system = "You are a professional florist providing care advice. Always respond with valid JSON only."
        prompt = f"""Generate a care plan for a bouquet containing: {flower_info}.
Received on: {bouquet.get('received_date', 'today')}.
Base timeline on the shortest-lived flower.
Return ONLY valid JSON: {{ "vase_life_days": N, "immediate_steps": ["..."], "daily_steps": ["..."], "day_specific": [{{ "day": N, "action": "..." }}], "preserve_note": "..." }}"""
        response = await call_claude(system, prompt)
        await entitlements.record_call(db, current_user['user_id'], "bouquet_care_plan")
        care_plan = parse_json_response(response)
        await db.bouquets.update_one(
            {"id": bouquet_id},
            {"$set": {"care_plan": care_plan, "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        return care_plan
    except Exception as e:
        logger.error(f"Care plan generation failed: {e}")
        raise HTTPException(status_code=500, detail="We couldn't make a care plan just now. Please try again.")

class BouquetCareLogCreate(BaseModel):
    action: str  # water_change | stem_recut | remove_flower | photo | note
    notes: Optional[str] = None

@api_router.post("/bouquets/{bouquet_id}/care-logs")
async def create_bouquet_care_log(bouquet_id: str, input: BouquetCareLogCreate, current_user: dict = Depends(get_current_user)):
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    log = {
        "id": str(uuid.uuid4()), "bouquet_id": bouquet_id,
        "action": input.action, "notes": input.notes or "",
        "photo_url": "", "logged_at": datetime.now(timezone.utc).isoformat()
    }
    await db.bouquet_care_logs.insert_one(log)
    return serialize_doc({k: v for k, v in log.items() if k != '_id'})

@api_router.post("/bouquets/{bouquet_id}/photo")
async def upload_bouquet_photo(bouquet_id: str, file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    bouquet = await db.bouquets.find_one({"id": bouquet_id, "user_id": current_user['user_id']})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    data, ext, sniffed = await _read_validated_image(file, current_user['user_id'])
    path = generate_storage_path(current_user['user_id'], ext)
    try:
        result = put_object(path, data, sniffed)
        await db.bouquets.update_one(
            {"id": bouquet_id},
            {"$set": {"photo_url": result["path"], "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        return {"path": result["path"], "size": result["size"]}
    except Exception as e:
        logger.error(f"Bouquet photo upload failed: {e}")
        raise HTTPException(status_code=500, detail="Upload failed. Please try again.")

# Public bouquet page (no auth)
@api_router.get("/bouquets/public/{slug}")
async def get_public_bouquet(slug: str):
    bouquet = await db.bouquets.find_one({"public_slug": slug})
    if not bouquet:
        raise HTTPException(status_code=404, detail="Bouquet not found")
    flowers = await db.bouquet_flowers.find({"bouquet_id": bouquet['id']}, {"_id": 0}).to_list(50)
    care_plan = bouquet.get('care_plan')
    user = await db.users.find_one({"id": bouquet['user_id']})
    return {
        "name": bouquet.get('name', 'Bouquet'),
        "occasion": bouquet.get('occasion', ''),
        "received_date": bouquet.get('received_date'),
        "photo_url": bouquet.get('photo_url', ''),
        "vase_life_expected": bouquet.get('vase_life_expected'),
        "personal_note": bouquet.get('personal_note', ''),
        "studio_name": bouquet.get('studio_name', ''),
        "flowers": [serialize_doc(f) for f in flowers],
        "care_plan": care_plan,
        "owner_username": user.get('username', '') if user else '',
        "is_active": bouquet.get('is_active', True)
    }

# ============ SOCIAL FEED ROUTES (Phase 4) ============

class PostCreate(BaseModel):
    post_type: str = "plant_update"  # plant_update | bouquet | propagation | milestone | swap_complete
    caption: Optional[str] = Field(None, max_length=2000)
    plant_id: Optional[str] = None
    bouquet_id: Optional[str] = None
    photo_url: Optional[str] = None
    milestone_type: Optional[str] = None

    @field_validator('post_type')
    @classmethod
    def _known_post_type(cls, v: str) -> str:
        if v not in limits.USER_POST_TYPES:
            raise ValueError('Unknown post type.')
        return v

    @model_validator(mode='after')
    def _not_empty(self):
        if not any([(self.caption or '').strip(), self.photo_url, self.plant_id, self.bouquet_id, self.milestone_type]):
            raise ValueError('A post needs a caption, a photo, or something attached.')
        return self

class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    photo_url: Optional[str] = None

def _own_photo(value: Optional[str], user_id: str) -> str:
    """A photo attached to a plant, post, comment, message or portfolio item has to be one the person uploaded.
    Anything else (another person's file, a web address, a script) is refused rather than stored."""
    value = (value or "").strip()
    if value and not owns_path(value, user_id):
        raise HTTPException(status_code=403, detail="That photo isn't yours to attach.")
    return value


async def _grove_readable_or_404(grove_id: str, viewer_id: str) -> dict:
    """A public grove can be read by anyone signed in; a private one only by its members. A private grove that
    isn't yours is reported as not found, so its existence isn't confirmed either."""
    grove = await db.groves.find_one({"id": grove_id})
    if not grove or grove.get('removed_by_moderation'):
        raise HTTPException(status_code=404, detail="Grove not found")
    if grove.get('is_private') and not await db.grove_members.find_one({"grove_id": grove_id, "user_id": viewer_id}):
        raise HTTPException(status_code=404, detail="Grove not found")
    return grove


async def _post_visible_or_404(post_id: str, viewer_id: str) -> dict:
    """A post is for its author and for people who share a grove with the author, which is the same rule the feed
    uses. Anyone else is told it doesn't exist."""
    post = await db.posts.find_one({"id": post_id})
    if post and post['user_id'] != viewer_id and post['user_id'] in await moderation.hidden_user_ids(db, viewer_id):
        post = None  # a blocked person's posts, in either direction, do not exist for you
    if post and post['user_id'] != viewer_id:
        mine = await db.grove_members.find({"user_id": viewer_id}).to_list(200)
        grove_ids = [m['grove_id'] for m in mine]
        shared = bool(grove_ids) and await db.grove_members.find_one(
            {"user_id": post['user_id'], "grove_id": {"$in": grove_ids}}
        )
        if not shared:
            post = None
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@api_router.get("/feed")
async def get_feed(current_user: dict = Depends(get_current_user), page: int = Query(1, ge=1, le=10000), limit: int = Query(20, ge=1, le=limits.MAX_FEED_PAGE_SIZE)):
    skip = (page - 1) * limit
    # Get user's grove memberships
    memberships = await db.grove_members.find({"user_id": current_user['user_id']}).to_list(50)
    grove_ids = [m['grove_id'] for m in memberships]
    # Get all grove member user_ids
    member_user_ids = set()
    if grove_ids:
        members = await db.grove_members.find({"grove_id": {"$in": grove_ids}}).to_list(500)
        member_user_ids = {m['user_id'] for m in members}
    # Include own posts and grove members' posts, leaving out anyone blocked in either direction
    member_user_ids -= await moderation.hidden_user_ids(db, current_user['user_id'])
    member_user_ids.add(current_user['user_id'])
    posts = await db.posts.find(
        {"user_id": {"$in": list(member_user_ids)}}, {"_id": 0}
    ).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    # Enrich posts with user info
    enriched = []
    # Bulk fetch reactions for all post IDs in this page
    post_id_list = [p['id'] for p in posts]
    reactions_all = []
    if post_id_list:
        reactions_all = await db.reactions.find(
            {"post_id": {"$in": post_id_list}}, {"_id": 0}
        ).to_list(5000)
    reactions_by_post = {}
    for r in reactions_all:
        reactions_by_post.setdefault(r['post_id'], []).append(r)
    for post in posts:
        user = await db.users.find_one({"id": post['user_id']})
        post_data = serialize_doc(post)
        post_data['username'] = user.get('username', 'Unknown') if user else 'Unknown'
        post_data['display_name'] = _shown(user, 'display_name', current_user['user_id'])
        post_data['avatar_url'] = _shown(user, 'avatar_url', current_user['user_id'])
        # Pre-testing diagnostic: surface verified flags so the FeedPage
        # can render the Verified Pro checkmark next to the author's name
        # when the user has both flags set.
        post_data['verified_user'] = bool(user.get('verified_user')) if user else False
        post_data['verified_by_admin'] = bool(user.get('verified_by_admin')) if user else False
        # Back-compat kudos
        kudos = await db.kudos.find_one({"post_id": post['id'], "user_id": current_user['user_id']})
        post_data['user_gave_kudos'] = kudos is not None
        # Reactions counts + user's own reactions
        p_reactions = reactions_by_post.get(post['id'], [])
        counts = {"leaf": 0, "light": 0, "cutting": 0}
        user_types = []
        for r in p_reactions:
            rt = r.get('type')
            if rt in counts:
                counts[rt] += 1
            if r.get('user_id') == current_user['user_id'] and rt in counts:
                user_types.append(rt)
        post_data['reactions'] = counts
        post_data['user_reactions'] = user_types
        # Get plant info if applicable
        if post.get('plant_id'):
            plant = await db.plants.find_one({"id": post['plant_id']})
            if plant:
                post_data['plant_name'] = plant.get('nickname') or plant.get('common_name', '')
                post_data['plant_latin_name'] = plant.get('latin_name', '')
        enriched.append(post_data)
    return {"posts": enriched, "page": page, "limit": limit}

@api_router.post("/posts")
async def create_post(input: PostCreate, current_user: dict = Depends(get_current_user)):
    await require_can_take_part(current_user['user_id'])
    content_filter.check(input.caption, "post", current_user['user_id'])
    input.photo_url = _own_photo(input.photo_url, current_user['user_id']) or None
    now = datetime.now(timezone.utc)
    if input.plant_id and not await db.plants.find_one({"id": input.plant_id, "user_id": current_user['user_id']}, {"_id": 0, "id": 1}):
        raise HTTPException(status_code=404, detail="Plant not found")
    repeat = await db.posts.find_one({
        "user_id": current_user['user_id'], "post_type": input.post_type, "caption": input.caption or "",
        "plant_id": input.plant_id, "bouquet_id": input.bouquet_id, "photo_url": input.photo_url or "",
        "created_at": {"$gte": (now - timedelta(seconds=30)).isoformat()},
    }, {"_id": 0})
    if repeat:
        return serialize_doc(repeat)
    post = {
        "id": str(uuid.uuid4()), "user_id": current_user['user_id'],
        "plant_id": input.plant_id, "bouquet_id": input.bouquet_id,
        "post_type": input.post_type, "caption": input.caption or "",
        "photo_url": input.photo_url or "", "milestone_type": input.milestone_type,
        "kudos_count": 0, "comment_count": 0,
        "created_at": now.isoformat()
    }
    await db.posts.insert_one(post)
    # Phase 11C — community_engage mission
    await missions_mod.on_community_action(db, current_user['user_id'], 'post')
    # Phase 14C.3.b — post_first / post_10 badges + photo_post family
    await check_and_award_badges(current_user['user_id'])
    return serialize_doc({k: v for k, v in post.items() if k != '_id'})

@api_router.get("/posts/{post_id}")
async def get_post(post_id: str, current_user: dict = Depends(get_current_user)):
    post = await _post_visible_or_404(post_id, current_user['user_id'])
    user = await db.users.find_one({"id": post['user_id']})
    result = serialize_doc(post)
    result['username'] = user.get('username', '') if user else ''
    result['display_name'] = _shown(user, 'display_name', current_user['user_id'])
    return result

@api_router.delete("/posts/{post_id}")
async def delete_post(post_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.posts.delete_one({"id": post_id, "user_id": current_user['user_id']})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Post not found")
    return {"message": "Post deleted"}

@api_router.post("/posts/{post_id}/kudos")
async def add_kudos(post_id: str, current_user: dict = Depends(get_current_user)):
    await require_can_take_part(current_user['user_id'])
    await _post_visible_or_404(post_id, current_user['user_id'])
    existing = await db.kudos.find_one({"post_id": post_id, "user_id": current_user['user_id']})
    if existing:
        raise HTTPException(status_code=400, detail="Already gave kudos")
    await db.kudos.insert_one({
        "id": str(uuid.uuid4()), "post_id": post_id,
        "user_id": current_user['user_id'],
        "created_at": datetime.now(timezone.utc).isoformat()
    })
    await db.posts.update_one({"id": post_id}, {"$inc": {"kudos_count": 1}})
    # Phase 14C.3.b — kudos_given_first for the giver, kudos_received_first for
    # the post's author. Both checks are idempotent.
    await check_and_award_badges(current_user['user_id'])
    target_post = await db.posts.find_one({"id": post_id}, {"user_id": 1})
    if target_post and target_post.get("user_id") and target_post["user_id"] != current_user["user_id"]:
        await check_and_award_badges(target_post["user_id"])
    return {"message": "Kudos given"}

@api_router.delete("/posts/{post_id}/kudos")
async def remove_kudos(post_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.kudos.delete_one({"post_id": post_id, "user_id": current_user['user_id']})
    if result.deleted_count > 0:
        await db.posts.update_one({"id": post_id}, {"$inc": {"kudos_count": -1}})
    return {"message": "Kudos removed"}

# === Grove reactions: leaf / light / cutting ===
REACTION_TYPES = {"leaf", "light", "cutting"}

class ReactionInput(BaseModel):
    type: str

@api_router.get("/posts/{post_id}/reactions")
async def get_post_reactions(post_id: str, current_user: dict = Depends(get_current_user)):
    await _post_visible_or_404(post_id, current_user['user_id'])
    reactions = await db.reactions.find({"post_id": post_id}, {"_id": 0}).to_list(1000)
    counts = {t: 0 for t in REACTION_TYPES}
    user_types = set()
    for r in reactions:
        rt = r.get('type')
        if rt in counts:
            counts[rt] += 1
        if r.get('user_id') == current_user['user_id']:
            user_types.add(rt)
    return {"counts": counts, "user_reactions": list(user_types)}

@api_router.post("/posts/{post_id}/reactions")
async def add_reaction(post_id: str, input: ReactionInput, current_user: dict = Depends(get_current_user)):
    if input.type not in REACTION_TYPES:
        raise HTTPException(status_code=400, detail="Invalid reaction type")
    await require_can_take_part(current_user['user_id'])
    post = await _post_visible_or_404(post_id, current_user['user_id'])
    existing = await db.reactions.find_one({
        "post_id": post_id, "user_id": current_user['user_id'], "type": input.type
    })
    if existing:
        return {"added": False, "type": input.type}
    await db.reactions.insert_one({
        "id": str(uuid.uuid4()),
        "post_id": post_id,
        "user_id": current_user['user_id'],
        "type": input.type,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    # Notify the post author of the reaction (respects prefs; auto-suppresses self)
    actor = await db.users.find_one({"id": current_user['user_id']})
    actor_username = (actor or {}).get('username', 'someone')
    plant_name = ""
    if post.get('plant_id'):
        p = await db.plants.find_one({"id": post['plant_id']})
        if p:
            plant_name = p.get('nickname') or p.get('common_name', '')
    reaction_labels = {"leaf": "Leaf", "light": "Light", "cutting": "Cutting"}
    body_suffix = f" on your {plant_name} post." if plant_name else " on your post."
    await create_notification(
        user_id=post['user_id'],
        ntype="kudos_received",
        title=f"@{actor_username} left a reaction",
        body=f"{reaction_labels.get(input.type, input.type.title())}{body_suffix}",
        entity_type="post",
        entity_id=post_id,
        data={"reaction_type": input.type, "from_username": actor_username},
        actor_id=current_user['user_id'],
    )
    # "cutting" reaction auto-adds to wishlist
    if input.type == "cutting":
        existing_wish = await db.wishlist_items.find_one({
            "user_id": current_user['user_id'],
            "source_post_id": post_id
        })
        if not existing_wish:
            common_name = ""
            latin_name = ""
            plant_id = post.get('plant_id')
            if plant_id:
                plant = await db.plants.find_one({"id": plant_id})
                if plant:
                    common_name = plant.get('common_name', '') or plant.get('nickname', '')
                    latin_name = plant.get('latin_name', '')
            # Fallback: use caption snippet so users still get a wishlist entry for photo/caption-only posts
            if not common_name:
                caption = (post.get('caption') or '').strip()
                common_name = (caption[:60] + '…') if len(caption) > 60 else (caption or 'Grove cutting')
            await db.wishlist_items.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": current_user['user_id'],
                "plant_id": plant_id,
                "source_post_id": post_id,
                "common_name": common_name,
                "latin_name": latin_name,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
    # Phase 11C — community_engage mission
    await missions_mod.on_community_action(db, current_user['user_id'], 'reaction')
    return {"added": True, "type": input.type}

@api_router.delete("/posts/{post_id}/reactions/{reaction_type}")
async def remove_reaction(post_id: str, reaction_type: str, current_user: dict = Depends(get_current_user)):
    if reaction_type not in REACTION_TYPES:
        raise HTTPException(status_code=400, detail="Invalid reaction type")
    result = await db.reactions.delete_one({
        "post_id": post_id, "user_id": current_user['user_id'], "type": reaction_type
    })
    return {"removed": result.deleted_count > 0}

@api_router.get("/wishlist")
async def get_wishlist(current_user: dict = Depends(get_current_user)):
    items = await db.wishlist_items.find(
        {"user_id": current_user['user_id']}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    return [serialize_doc(i) for i in items]

@api_router.delete("/wishlist/{item_id}")
async def remove_wishlist_item(item_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.wishlist_items.delete_one({"id": item_id, "user_id": current_user['user_id']})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Wishlist item not found")
    return {"removed": True}

@api_router.get("/posts/{post_id}/comments")
async def get_comments(post_id: str, current_user: dict = Depends(get_current_user)):
    await _post_visible_or_404(post_id, current_user['user_id'])
    comments = await db.comments.find({"post_id": post_id}, {"_id": 0}).sort("created_at", 1).to_list(100)
    hidden = await moderation.hidden_user_ids(db, current_user['user_id'])
    enriched = []
    for c in comments:
        if c['user_id'] in hidden:
            continue
        user = await db.users.find_one({"id": c['user_id']})
        comment_data = serialize_doc(c)
        comment_data['username'] = user.get('username', '') if user else ''
        comment_data['display_name'] = _shown(user, 'display_name', current_user['user_id'])
        enriched.append(comment_data)
    return enriched

@api_router.post("/posts/{post_id}/comments")
async def create_comment(post_id: str, input: CommentCreate, current_user: dict = Depends(get_current_user)):
    await require_can_take_part(current_user['user_id'])
    content_filter.check(input.body, "comment", current_user['user_id'])
    post = await _post_visible_or_404(post_id, current_user['user_id'])
    input.photo_url = _own_photo(input.photo_url, current_user['user_id']) or None
    comment = {
        "id": str(uuid.uuid4()), "post_id": post_id,
        "user_id": current_user['user_id'], "body": input.body,
        "photo_url": input.photo_url or "",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.comments.insert_one(comment)
    await db.posts.update_one({"id": post_id}, {"$inc": {"comment_count": 1}})
    user = await db.users.find_one({"id": current_user['user_id']})
    actor_username = (user or {}).get('username', 'someone')
    # Notify post author of the new comment
    preview = (input.body or '')[:90]
    await create_notification(
        user_id=post['user_id'],
        ntype="comment_received",
        title=f"@{actor_username} commented",
        body=preview if preview else "Left a comment on your post.",
        entity_type="post",
        entity_id=post_id,
        data={"from_username": actor_username, "comment_preview": preview},
        actor_id=current_user['user_id'],
    )
    result = serialize_doc({k: v for k, v in comment.items() if k != '_id'})
    result['username'] = user.get('username', '') if user else ''
    result['display_name'] = _shown(user, 'display_name', current_user['user_id'])
    # Phase 11C — community_engage mission
    await missions_mod.on_community_action(db, current_user['user_id'], 'comment')
    return result

# ============ GROVES ROUTES (Phase 4) ============

class GroveCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: Optional[str] = Field(None, max_length=500)
    is_private: bool = False

@api_router.get("/groves")
async def get_groves(current_user: dict = Depends(get_current_user)):
    # Get user's groves
    memberships = await db.grove_members.find({"user_id": current_user['user_id']}).to_list(50)
    grove_ids = [m['grove_id'] for m in memberships]
    groves = await db.groves.find({"id": {"$in": grove_ids}, "removed_by_moderation": {"$ne": True}}, {"_id": 0}).to_list(50)
    result = []
    for g in groves:
        member_count = await db.grove_members.count_documents({"grove_id": g['id']})
        grove_data = serialize_doc(g)
        grove_data['member_count'] = member_count
        # Check role
        membership = next((m for m in memberships if m['grove_id'] == g['id']), None)
        grove_data['user_role'] = membership.get('role', 'member') if membership else None
        result.append(grove_data)
    return result

@api_router.post("/groves")
async def create_grove(input: GroveCreate, current_user: dict = Depends(get_current_user)):
    content_filter.check(input.name, "grove_name", current_user['user_id'])
    content_filter.check(input.description, "grove_description", current_user['user_id'])
    now = datetime.now(timezone.utc)
    grove_id = str(uuid.uuid4())
    grove = {
        "id": grove_id, "name": input.name,
        "description": input.description or "",
        "is_private": input.is_private,
        "created_by": current_user['user_id'],
        "created_at": now.isoformat()
    }
    await db.groves.insert_one(grove)
    # Auto-join creator as admin
    await db.grove_members.insert_one({
        "id": str(uuid.uuid4()), "grove_id": grove_id,
        "user_id": current_user['user_id'], "role": "admin",
        "joined_at": now.isoformat()
    })
    return serialize_doc({k: v for k, v in grove.items() if k != '_id'})

@api_router.get("/groves/discover")
async def discover_groves(current_user: dict = Depends(get_current_user)):
    # Get public groves user hasn't joined
    memberships = await db.grove_members.find({"user_id": current_user['user_id']}).to_list(50)
    joined_ids = {m['grove_id'] for m in memberships}
    all_public = await db.groves.find({"is_private": False, "removed_by_moderation": {"$ne": True}}, {"_id": 0}).limit(20).to_list(20)
    result = []
    for g in all_public:
        if g['id'] not in joined_ids:
            member_count = await db.grove_members.count_documents({"grove_id": g['id']})
            grove_data = serialize_doc(g)
            grove_data['member_count'] = member_count
            result.append(grove_data)
    return result

@api_router.get("/groves/{grove_id}")
async def get_grove(grove_id: str, current_user: dict = Depends(get_current_user)):
    grove = await _grove_readable_or_404(grove_id, current_user['user_id'])  # a private grove isn't visible to non-members
    member_count = await db.grove_members.count_documents({"grove_id": grove_id})
    membership = await db.grove_members.find_one({"grove_id": grove_id, "user_id": current_user['user_id']})
    result = serialize_doc(grove)
    result['member_count'] = member_count
    result['user_role'] = membership.get('role') if membership else None
    result['is_member'] = membership is not None
    return result

GROVE_INVITE_DAYS = 7


class GroveJoinBody(BaseModel):
    invite_code: Optional[str] = Field(None, max_length=80)


@api_router.post("/groves/{grove_id}/invites")
async def create_grove_invite(grove_id: str, current_user: dict = Depends(get_current_user)):
    """An admin of a grove makes a single-use code that lets one person join it, good for a week. Only a hash of the
    code is kept, so it is shown here once."""
    await _grove_readable_or_404(grove_id, current_user['user_id'])
    me = await db.grove_members.find_one({"grove_id": grove_id, "user_id": current_user['user_id']})
    if not me or me.get('role') != 'admin':
        raise HTTPException(status_code=403, detail="Only a grove admin can invite people.")
    code = secrets.token_urlsafe(12)
    now = datetime.now(timezone.utc)
    await db.grove_invites.insert_one({
        "id": str(uuid.uuid4()), "grove_id": grove_id, "code_hash": auth_flow.hash_token(code),
        "created_by": current_user['user_id'], "created_at": now.isoformat(),
        "expires_at": (now + timedelta(days=GROVE_INVITE_DAYS)).isoformat(), "used_at": None,
    })
    return {"invite_code": code, "expires_in_days": GROVE_INVITE_DAYS}


@api_router.post("/groves/{grove_id}/join")
async def join_grove(grove_id: str, body: Optional[GroveJoinBody] = None, current_user: dict = Depends(get_current_user)):
    grove = await db.groves.find_one({"id": grove_id})
    if not grove or grove.get('removed_by_moderation'):
        raise HTTPException(status_code=404, detail="Grove not found")
    if grove.get('is_private'):
        # A private grove is joined by invite only. Anything else is answered as "not found", so a guess learns nothing.
        code = (body.invite_code if body else None) or ""
        invite = await db.grove_invites.find_one({"grove_id": grove_id, "code_hash": auth_flow.hash_token(code), "used_at": None}) if code else None
        if not invite or auth_flow.is_expired(invite.get('expires_at')):
            raise HTTPException(status_code=404, detail="Grove not found")
        used = await db.grove_invites.update_one(
            {"id": invite['id'], "used_at": None},
            {"$set": {"used_at": datetime.now(timezone.utc).isoformat(), "used_by": current_user['user_id']}},
        )
        if getattr(used, "matched_count", 1) == 0:
            raise HTTPException(status_code=404, detail="Grove not found")
    existing = await db.grove_members.find_one({"grove_id": grove_id, "user_id": current_user['user_id']})
    if existing:
        raise HTTPException(status_code=400, detail="Already a member")
    await db.grove_members.insert_one({
        "id": str(uuid.uuid4()), "grove_id": grove_id,
        "user_id": current_user['user_id'], "role": "member",
        "joined_at": datetime.now(timezone.utc).isoformat()
    })
    # Phase 14C.3.b — grove_joined_first
    await check_and_award_badges(current_user['user_id'])
    return {"message": "Joined grove"}

@api_router.delete("/groves/{grove_id}/leave")
async def leave_grove(grove_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.grove_members.delete_one({"grove_id": grove_id, "user_id": current_user['user_id']})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Not a member")
    return {"message": "Left grove"}

@api_router.get("/groves/{grove_id}/members")
async def get_grove_members(grove_id: str, current_user: dict = Depends(get_current_user)):
    await _grove_readable_or_404(grove_id, current_user['user_id'])
    members = await db.grove_members.find({"grove_id": grove_id}).to_list(100)
    hidden = await moderation.hidden_user_ids(db, current_user['user_id'])
    result = []
    for m in members:
        if m['user_id'] in hidden:
            continue
        user = await db.users.find_one({"id": m['user_id']})
        if user:
            result.append({
                "user_id": m['user_id'],
                "username": user.get('username', ''),
                "display_name": _shown(user, 'display_name', current_user['user_id']),
                "avatar_url": _shown(user, 'avatar_url', current_user['user_id']),
                "role": m.get('role', 'member'),
                "joined_at": m.get('joined_at'),
                # Pre-testing diagnostic: surface verified flags so the
                # member list can render the Verified Pro checkmark.
                "verified_user": bool(user.get('verified_user')),
                "verified_by_admin": bool(user.get('verified_by_admin')),
            })
    return result

@api_router.get("/groves/{grove_id}/feed")
async def get_grove_feed(grove_id: str, current_user: dict = Depends(get_current_user), page: int = 1, limit: int = 20):
    await _grove_readable_or_404(grove_id, current_user['user_id'])
    members = await db.grove_members.find({"grove_id": grove_id}).to_list(200)
    hidden = await moderation.hidden_user_ids(db, current_user['user_id'])
    member_ids = [m['user_id'] for m in members if m['user_id'] not in hidden]
    skip = (page - 1) * limit
    posts = await db.posts.find(
        {"user_id": {"$in": member_ids}}, {"_id": 0}
    ).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    enriched = []
    for post in posts:
        user = await db.users.find_one({"id": post['user_id']})
        post_data = serialize_doc(post)
        post_data['username'] = user.get('username', '') if user else ''
        post_data['display_name'] = _shown(user, 'display_name', current_user['user_id'])
        # Pre-testing diagnostic: surface verified flags for Grove feed.
        post_data['verified_user'] = bool(user.get('verified_user')) if user else False
        post_data['verified_by_admin'] = bool(user.get('verified_by_admin')) if user else False
        kudos = await db.kudos.find_one({"post_id": post['id'], "user_id": current_user['user_id']})
        post_data['user_gave_kudos'] = kudos is not None
        if post.get('plant_id'):
            plant = await db.plants.find_one({"id": post['plant_id']})
            if plant:
                post_data['plant_name'] = plant.get('nickname') or plant.get('common_name', '')
                post_data['plant_latin_name'] = plant.get('latin_name', '')
        enriched.append(post_data)
    return {"posts": enriched, "page": page, "limit": limit}


# ============ PHASE 14C.3.c — GROVE CHAT (5s polling, no WebSockets) ============
#
# Per-Grove chat. Messages are visible only to current members of the grove.
# Polling via `since` cursor (ISO timestamp). No WebSockets.
#
# Schema (db.grove_messages):
#   id              str (uuid4)
#   grove_id        str
#   user_id         str (author)
#   body            str  (trimmed; <= 4000 chars; may be empty if photo present)
#   photo_path      str | None  (storage path returned by /api/upload)
#   created_at      str (ISO)
#   updated_at      str (ISO)
#   edited          bool
#   is_deleted      bool      (soft delete; row stays for badge counts + audit)
#   deleted_at      str | None
#   deleted_by      str | None  (user_id; sender or grove owner/admin)

MAX_CHAT_BODY_LEN = 4000
CHAT_POLL_LIMIT_DEFAULT = 50
CHAT_POLL_LIMIT_MAX = 200


async def _require_grove_membership(grove_id: str, user_id: str) -> dict:
    grove = await db.groves.find_one({"id": grove_id})
    if not grove or grove.get('removed_by_moderation'):
        raise HTTPException(status_code=404, detail="Grove not found")
    membership = await db.grove_members.find_one({"grove_id": grove_id, "user_id": user_id})
    if not membership:
        raise HTTPException(status_code=403, detail="You must be a member of this Grove to access chat.")
    return {"grove": grove, "membership": membership}


async def _hydrate_message(msg: dict, viewer_id: Optional[str] = None) -> dict:
    """Attach author display fields. Soft-deleted messages still hydrate so
    UIs can show a tombstone, but we strip body/photo to avoid leaking content."""
    user = await db.users.find_one({"id": msg.get("user_id")}) if msg.get("user_id") else None
    out = serialize_doc(msg)
    out["author_username"] = (user or {}).get("username", "")
    out["author_display_name"] = _shown(user, "display_name", viewer_id)
    out["author_avatar_url"] = _shown(user, "avatar_url", viewer_id)
    if out.get("is_deleted"):
        out["body"] = ""
        out["photo_path"] = None
    return out


class GroveMessageCreate(BaseModel):
    body: Optional[str] = ""
    photo_path: Optional[str] = None


class GroveMessageEdit(BaseModel):
    body: str


@api_router.get("/groves/{grove_id}/messages")
async def list_grove_messages(
    grove_id: str,
    since: Optional[str] = None,  # ISO timestamp; returns messages created strictly after
    limit: int = CHAT_POLL_LIMIT_DEFAULT,
    current_user: dict = Depends(get_current_user),
):
    await _require_grove_membership(grove_id, current_user["user_id"])
    limit = max(1, min(limit, CHAT_POLL_LIMIT_MAX))
    query: dict = {"grove_id": grove_id}
    if since:
        # Strictly-after semantics so the polling client doesn't replay the
        # last cursor message on every tick.
        query["created_at"] = {"$gt": since}
        # When polling, return oldest-first up to `limit` so newer messages
        # appended below the cursor in time order.
        cursor = db.grove_messages.find(query).sort("created_at", 1).limit(limit)
        rows = await cursor.to_list(limit)
    else:
        # Initial load: return the most-recent `limit` messages, but in
        # chronological order so the UI can append at the bottom.
        cursor = db.grove_messages.find(query).sort("created_at", -1).limit(limit)
        rows = await cursor.to_list(limit)
        rows.reverse()
    hidden = await moderation.hidden_user_ids(db, current_user["user_id"])
    items = [await _hydrate_message(r, current_user["user_id"]) for r in rows if r.get("user_id") not in hidden]
    # Server-side hint for the next poll cursor — clients should use the last
    # `created_at` in the returned list, but we return it explicitly so empty
    # poll responses can still echo back the same cursor without bookkeeping.
    next_cursor = items[-1]["created_at"] if items else since
    return {
        "grove_id": grove_id,
        "items": items,
        "next_cursor": next_cursor,
        "server_time": datetime.now(timezone.utc).isoformat(),
    }


@api_router.post("/groves/{grove_id}/messages")
async def create_grove_message(
    grove_id: str,
    body: GroveMessageCreate,
    current_user: dict = Depends(get_current_user),
):
    await _require_grove_membership(grove_id, current_user["user_id"])
    text = (body.body or "").strip()
    photo_path = (body.photo_path or "").strip() or None
    if not text and not photo_path:
        raise HTTPException(status_code=400, detail="Message must include text or a photo.")
    content_filter.check(text, "grove_message", current_user["user_id"])
    if len(text) > MAX_CHAT_BODY_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"Message too long ({len(text)} chars; max {MAX_CHAT_BODY_LEN}).",
        )
    photo_path = _own_photo(photo_path, current_user["user_id"]) or None

    now_iso = datetime.now(timezone.utc).isoformat()
    msg = {
        "id": str(uuid.uuid4()),
        "grove_id": grove_id,
        "user_id": current_user["user_id"],
        "body": text,
        "photo_path": photo_path,
        "created_at": now_iso,
        "updated_at": now_iso,
        "edited": False,
        "is_deleted": False,
        "deleted_at": None,
        "deleted_by": None,
    }
    await db.grove_messages.insert_one(msg)
    # Phase 14C.3.c — grove_chat_first / grove_chat_50
    try:
        await check_and_award_badges(current_user["user_id"])
    except Exception:
        pass
    return await _hydrate_message(msg, current_user["user_id"])


@api_router.patch("/groves/{grove_id}/messages/{message_id}")
async def edit_grove_message(
    grove_id: str,
    message_id: str,
    body: GroveMessageEdit,
    current_user: dict = Depends(get_current_user),
):
    await _require_grove_membership(grove_id, current_user["user_id"])
    msg = await db.grove_messages.find_one({"id": message_id, "grove_id": grove_id})
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    if msg.get("is_deleted"):
        raise HTTPException(status_code=410, detail="Message has been deleted")
    if msg.get("user_id") != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="You can only edit your own messages")
    new_body = (body.body or "").strip()
    if not new_body and not msg.get("photo_path"):
        raise HTTPException(status_code=400, detail="Message must include text or a photo.")
    content_filter.check(new_body, "grove_message", current_user["user_id"])
    if len(new_body) > MAX_CHAT_BODY_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"Message too long ({len(new_body)} chars; max {MAX_CHAT_BODY_LEN}).",
        )
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.grove_messages.update_one(
        {"id": message_id},
        {"$set": {"body": new_body, "edited": True, "updated_at": now_iso}},
    )
    msg = await db.grove_messages.find_one({"id": message_id})
    return await _hydrate_message(msg, current_user["user_id"])


@api_router.delete("/groves/{grove_id}/messages/{message_id}")
async def delete_grove_message(
    grove_id: str,
    message_id: str,
    current_user: dict = Depends(get_current_user),
):
    membership_ctx = await _require_grove_membership(grove_id, current_user["user_id"])
    msg = await db.grove_messages.find_one({"id": message_id, "grove_id": grove_id})
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    if msg.get("is_deleted"):
        return {"deleted": True, "already": True}
    is_sender = msg.get("user_id") == current_user["user_id"]
    is_grove_admin = membership_ctx["membership"].get("role") in ("owner", "admin")
    user_doc = await db.users.find_one({"id": current_user["user_id"]}) or {}
    is_site_admin = bool(user_doc.get("is_admin"))
    if not (is_sender or is_grove_admin or is_site_admin):
        raise HTTPException(status_code=403, detail="You can only delete your own messages.")
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.grove_messages.update_one(
        {"id": message_id},
        {"$set": {
            "is_deleted": True,
            "deleted_at": now_iso,
            "deleted_by": current_user["user_id"],
            "updated_at": now_iso,
        }},
    )
    return {"deleted": True, "by": "sender" if is_sender else ("grove_admin" if is_grove_admin else "site_admin")}



# ============ STARTUP ============

@app.on_event("startup")
async def startup():
    logger.info("Starting Grove API...")
    try:
        init_storage()
        logger.info("Storage initialized")
    except Exception as e:
        logger.warning(f"Storage init failed (non-fatal): {e}")
    await seed_database(db)
    try:
        await apply_sourced_safety(db)
    except Exception:
        logger.exception("Could not apply sourced pet-safety data")
    await seed_trivia(db)
    try:
        # The AI cost caps count a person's recent calls (entitlements.over_cap). The monthly cap looks back 30 days,
        # so a record can go after 35.
        await db.ai_usage.create_index([("user_id", 1), ("at", -1)])
        await db.ai_usage.create_index("at", expireAfterSeconds=35 * 24 * 3600)
    except Exception:
        logger.exception("Could not create the ai_usage indexes (non-fatal)")
    logger.info("Grove API ready")

@app.on_event("shutdown")
async def shutdown():
    client.close()

# Include router and middleware
# ============ GOALS ROUTES ============

class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
    goal_type: str  # 'streak_days', 'care_logs_count', 'plant_count', 'bouquet_vase_life', 'custom'
    target_value: int = Field(ge=1, le=1_000_000)
    end_date: Optional[str] = None

    @field_validator('goal_type')
    @classmethod
    def _known_goal_type(cls, v: str) -> str:
        if v not in limits.GOAL_TYPES:
            raise ValueError('Unknown goal type.')
        return v

class GoalUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
    current_value: Optional[int] = Field(None, ge=0, le=1_000_000)
    status: Optional[str] = None

    @field_validator('status')
    @classmethod
    def _known_status(cls, v):
        if v is not None and v not in limits.GOAL_STATUSES:
            raise ValueError('Unknown goal status.')
        return v

@api_router.get("/goals")
async def get_goals(status: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    query = {"user_id": current_user['user_id']}
    if status:
        query['status'] = status
    goals = await db.goals.find(query).sort("created_at", -1).to_list(100)
    return [serialize_doc(g) for g in goals]

@api_router.post("/goals")
async def create_goal(input: GoalCreate, current_user: dict = Depends(get_current_user)):
    repeat = await db.goals.find_one({
        "user_id": current_user['user_id'], "title": input.title, "goal_type": input.goal_type,
        "target_value": input.target_value, "status": "active",
    })
    if repeat:
        return serialize_doc(repeat)
    goal_id = str(uuid.uuid4())
    goal = {
        "id": goal_id,
        "user_id": current_user['user_id'],
        "title": input.title,
        "description": input.description or "",
        "goal_type": input.goal_type,
        "target_value": input.target_value,
        "current_value": 0,
        "status": "active",
        "start_date": datetime.now(timezone.utc).isoformat(),
        "end_date": input.end_date,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    await db.goals.insert_one(goal)
    return serialize_doc(goal)

@api_router.patch("/goals/{goal_id}")
async def update_goal(goal_id: str, input: GoalUpdate, current_user: dict = Depends(get_current_user)):
    goal = await db.goals.find_one({"id": goal_id, "user_id": current_user['user_id']})
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    updates = {k: v for k, v in input.model_dump().items() if v is not None}
    updates['updated_at'] = datetime.now(timezone.utc).isoformat()
    await db.goals.update_one({"id": goal_id}, {"$set": updates})
    updated = await db.goals.find_one({"id": goal_id})
    return serialize_doc(updated)

@api_router.post("/goals/{goal_id}/complete")
async def complete_goal(goal_id: str, current_user: dict = Depends(get_current_user)):
    goal = await db.goals.find_one({"id": goal_id, "user_id": current_user['user_id']})
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    await db.goals.update_one(
        {"id": goal_id},
        {"$set": {"status": "completed", "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    # Create notification
    await create_notification(
        user_id=current_user['user_id'],
        ntype="goal_completed",
        title="Goal completed!",
        body=f"Congrats! You completed: {goal['title']}",
        entity_type="goal",
        entity_id=goal_id,
    )
    updated = await db.goals.find_one({"id": goal_id})
    return serialize_doc(updated)

# ============ CHALLENGES ROUTES ============

@api_router.get("/challenges")
async def get_challenge_templates(current_user: dict = Depends(get_current_user)):
    templates = await db.challenge_templates.find({}, {"_id": 0}).to_list(100)
    return [serialize_doc(t) for t in templates]

@api_router.post("/challenges/{slug}/start")
async def start_challenge(slug: str, current_user: dict = Depends(get_current_user)):
    template = await db.challenge_templates.find_one({"slug": slug})
    if not template:
        raise HTTPException(status_code=404, detail="Challenge not found")
    # Create a goal from the template
    goal_id = str(uuid.uuid4())
    end_date = None
    if template.get('duration_days'):
        end_date = (datetime.now(timezone.utc) + timedelta(days=template['duration_days'])).isoformat()
    goal = {
        "id": goal_id,
        "user_id": current_user['user_id'],
        "title": template['title'],
        "description": template.get('description', ''),
        "goal_type": template['goal_type'],
        "target_value": template['target_value'],
        "current_value": 0,
        "status": "active",
        "start_date": datetime.now(timezone.utc).isoformat(),
        "end_date": end_date,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    await db.goals.insert_one(goal)
    return serialize_doc(goal)

# ============ NOTIFICATIONS ROUTES ============

# Per-user notification preferences. Defaults, the legacy-snapshot migration,
# and the care send policy (quiet hours + daily cap) live in notification_policy.
DEFAULT_NOTIFICATION_PREFS = notification_policy.DEFAULT_NOTIFICATION_PREFS

# Map notification type -> preference key that controls whether it should be created.
# Keep this mapping narrow: most types are always recorded in-app even if push/email is off.
# These are the types that respect an opt-out for IN-APP creation per user's prefs.
RETIRED_NOTIFICATION_TYPES = frozenset({"streak_at_risk", "streak_milestone"})

NOTIFICATION_OPT_OUT_KEYS = {
    "kudos_received": "push_kudos_received",
}


async def get_user_notification_prefs(user_id: str) -> dict:
    user = await db.users.find_one({"id": user_id})
    return notification_policy.merge_prefs((user or {}).get("notification_preferences"))


async def create_notification(
    user_id: str,
    ntype: str,
    title: str,
    body: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    data: Optional[dict] = None,
    actor_id: Optional[str] = None,
) -> Optional[dict]:
    """Centralized notification creator. Returns None if user has opted out of this type.
    Also suppresses self-notifications (actor_id == user_id)."""
    if actor_id and actor_id == user_id:
        return None
    if actor_id and actor_id in await moderation.hidden_user_ids(db, user_id):
        return None  # nothing reaches someone from a person they blocked, or who blocked them
    # Streak notifications are retired: check-ins never send loss alerts or milestone pushes.
    if ntype in RETIRED_NOTIFICATION_TYPES:
        return None
    # Respect in-app opt-outs
    opt_key = NOTIFICATION_OPT_OUT_KEYS.get(ntype)
    if opt_key:
        prefs = await get_user_notification_prefs(user_id)
        if not prefs.get(opt_key, True):
            return None
    doc = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "type": ntype,
        "title": title,
        "body": body,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "data": data or {},
        "is_read": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.notifications.insert_one(doc)
    return doc


@api_router.get("/notifications")
async def get_notifications(limit: int = 50, current_user: dict = Depends(get_current_user)):
    notifications = await db.notifications.find(
        {"user_id": current_user['user_id']}
    ).sort("created_at", -1).limit(limit).to_list(limit)
    unread_count = await db.notifications.count_documents(
        {"user_id": current_user['user_id'], "is_read": False}
    )
    return {"notifications": [serialize_doc(n) for n in notifications], "unread_count": unread_count}


@api_router.get("/notifications/unread-count")
async def get_notifications_unread_count(current_user: dict = Depends(get_current_user)):
    count = await db.notifications.count_documents(
        {"user_id": current_user['user_id'], "is_read": False}
    )
    return {"unread_count": count}


@api_router.post("/notifications/mark-read")
async def mark_notification_read(notification_ids: List[str], current_user: dict = Depends(get_current_user)):
    await db.notifications.update_many(
        {"id": {"$in": notification_ids}, "user_id": current_user['user_id']},
        {"$set": {"is_read": True, "read_at": datetime.now(timezone.utc).isoformat()}}
    )
    return {"success": True}


@api_router.patch("/notifications/{notification_id}/read")
async def mark_single_notification_read(notification_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.notifications.update_one(
        {"id": notification_id, "user_id": current_user['user_id']},
        {"$set": {"is_read": True, "read_at": datetime.now(timezone.utc).isoformat()}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"success": True}


@api_router.post("/notifications/mark-all-read")
@api_router.patch("/notifications/read-all")
async def mark_all_notifications_read(current_user: dict = Depends(get_current_user)):
    result = await db.notifications.update_many(
        {"user_id": current_user['user_id'], "is_read": False},
        {"$set": {"is_read": True, "read_at": datetime.now(timezone.utc).isoformat()}}
    )
    return {"success": True, "modified_count": result.modified_count}


@api_router.delete("/notifications/{notification_id}")
async def delete_notification(notification_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.notifications.delete_one(
        {"id": notification_id, "user_id": current_user['user_id']}
    )
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"success": True}


# ---- Notification preferences ----

class NotificationPreferencesInput(BaseModel):
    push_care_due: Optional[bool] = None
    push_care_overdue: Optional[bool] = None
    push_swap_match: Optional[bool] = None
    push_swap_message: Optional[bool] = None
    push_kudos_received: Optional[bool] = None
    push_sitter_logged: Optional[bool] = None
    push_bloom_hour: Optional[bool] = None
    push_bouquet_reminder: Optional[bool] = None
    push_grove_challenge: Optional[bool] = None
    email_digest: Optional[bool] = None
    email_swap_match: Optional[bool] = None
    quiet_hours_enabled: Optional[bool] = None
    quiet_hours_start: Optional[str] = None
    quiet_hours_end: Optional[str] = None
    care_daily_cap: Optional[int] = Field(None, ge=1, le=3)

    @field_validator('quiet_hours_start', 'quiet_hours_end')
    @classmethod
    def _clock_time(cls, v):
        if v is not None and not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', v):
            raise ValueError('Use a time like 21:00.')
        return v


@api_router.get("/users/me/notification-preferences")
async def get_notification_preferences(current_user: dict = Depends(get_current_user)):
    prefs = await get_user_notification_prefs(current_user['user_id'])
    return prefs


@api_router.patch("/users/me/notification-preferences")
async def update_notification_preferences(
    input: NotificationPreferencesInput,
    current_user: dict = Depends(get_current_user)
):
    # Store only what the user chose, so later default changes still reach
    # every field they never touched.
    user = await db.users.find_one({"id": current_user['user_id']}) or {}
    updates = {k: v for k, v in input.model_dump().items() if v is not None}
    stored = notification_policy.stored_after_update(user.get("notification_preferences"), updates)
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {"notification_preferences": stored}}
    )
    return notification_policy.merge_prefs(stored)

# ============ DAILY MISSIONS + FIRST 90 SECONDS (Phase 11C) ============

@api_router.get("/missions/daily")
async def get_daily_mission(current_user: dict = Depends(get_current_user)):
    return await missions_mod.get_or_assign_daily_mission(db, current_user['user_id'])


@api_router.post("/missions/health-check")
async def mission_health_check(current_user: dict = Depends(get_current_user)):
    """Frontend pings this when the user opens a plant's health panel."""
    result = await missions_mod.on_health_check(db, current_user['user_id'])
    return {"completed": bool(result), "mission": result}


@api_router.post("/users/me/celebrate-first-care")
async def celebrate_first_care(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.get('first_care_celebrated'):
        return {"already": True}
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {
            "first_care_celebrated": True,
            "first_care_celebrated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"already": False}


@api_router.post("/users/me/dismiss-first-session-banner")
async def dismiss_first_session_banner(current_user: dict = Depends(get_current_user)):
    await db.users.update_one(
        {"id": current_user['user_id']},
        {"$set": {
            "first_session_banner_dismissed": True,
            "first_session_banner_dismissed_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"dismissed": True}

# ============ FLORIST PRO ROUTES ============

class PortfolioItemCreate(BaseModel):
    title: str
    description: Optional[str] = None
    photo_url: Optional[str] = None
    tags: Optional[List[str]] = []

@api_router.get("/florist/portfolio")
async def get_portfolio(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    if user.get('tier') not in ['pro', 'florist_pro']:
        raise HTTPException(status_code=403, detail="Florist Pro tier required")
    items = await db.portfolio_items.find({"user_id": current_user['user_id']}).sort("created_at", -1).to_list(100)
    return [serialize_doc(i) for i in items]

@api_router.post("/florist/portfolio")
async def create_portfolio_item(input: PortfolioItemCreate, current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    if user.get('tier') not in ['pro', 'florist_pro']:
        raise HTTPException(status_code=403, detail="Florist Pro tier required")
    input.photo_url = _own_photo(input.photo_url, current_user['user_id']) or None
    item_id = str(uuid.uuid4())
    item = {
        "id": item_id,
        "user_id": current_user['user_id'],
        "title": input.title,
        "description": input.description or "",
        "photo_url": input.photo_url or "",
        "tags": input.tags or [],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.portfolio_items.insert_one(item)
    return serialize_doc(item)

@api_router.delete("/florist/portfolio/{item_id}")
async def delete_portfolio_item(item_id: str, current_user: dict = Depends(get_current_user)):
    result = await db.portfolio_items.delete_one({"id": item_id, "user_id": current_user['user_id']})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Item not found")
    return {"success": True}

# ============ ENCYCLOPEDIA ROUTES ============

@api_router.get("/encyclopedia/species")
async def get_species_list(
    q: Optional[str] = None,
    page: int = 1,
    limit: int = 20,
    current_user: dict = Depends(get_optional_user)
):
    skip = (page - 1) * limit
    query = {}
    if q and len(q) >= 2:
        query = species_search_query(q, CURATED_SPECIES)
    species = await db.species.find(query, {"_id": 0}).skip(skip).limit(limit).to_list(limit)
    total = await db.species.count_documents(query)
    return {
        "species": [serialize_doc(scrub_species(s)) for s in species],
        "total": total,
        "page": page,
        "limit": limit
    }

@api_router.get("/encyclopedia/species/{species_id}")
async def get_species_detail(species_id: str, current_user: dict = Depends(get_optional_user)):
    species = await db.species.find_one({"id": species_id}, {"_id": 0})
    if not species:
        raise HTTPException(status_code=404, detail="Species not found")
    # Get count of plants in collections
    plant_count = await db.plants.count_documents({"species_id": species_id, "is_archived": {"$ne": True}})
    species_data = serialize_doc(scrub_species(species))
    species_data['in_collections_count'] = plant_count
    # Phase 14B.2 — hydrate companion entries with the linked species' ids and
    # display names so the frontend can render and link them in one fetch.
    raw_companions = species_data.get('companions') or []
    if raw_companions:
        slugs = [c.get('slug') for c in raw_companions if c.get('slug')]
        linked = await db.species.find(
            {"slug": {"$in": slugs}},
            {"_id": 0, "id": 1, "slug": 1, "common_name": 1, "latin_name": 1, "default_light_level": 1, "default_watering_days": 1},
        ).to_list(50)
        by_slug = {l['slug']: l for l in linked}
        hydrated = []
        for c in raw_companions:
            link = by_slug.get(c.get('slug'))
            if not link:
                continue
            hydrated.append({
                "id": link['id'],
                "slug": link['slug'],
                "common_name": link['common_name'],
                "latin_name": link['latin_name'],
                "light": link.get('default_light_level'),
                "watering_days": link.get('default_watering_days'),
                "reasoning": c.get('reasoning', ''),
            })
        species_data['companions'] = hydrated
    return species_data

# ============ Phase 14B.2 — THEMED GUILDS + SPECIES PERFORMANCE ============

@api_router.get("/guilds")
async def list_guilds(current_user: dict = Depends(get_optional_user)):
    """List all curated themed guilds with a lightweight species preview."""
    guilds = await db.guilds.find({}, {"_id": 0}).to_list(100)
    if not guilds:
        return {"guilds": []}
    for g in guilds:
        g["design_notes"] = shown_safety_text(g.get("design_notes"))
    # Hydrate species previews (id + name + first photo) for each guild
    all_species_ids = list({sid for g in guilds for sid in g.get('species_ids', [])})
    species_lookup = {}
    if all_species_ids:
        rows = await db.species.find(
            {"id": {"$in": all_species_ids}},
            {"_id": 0, "id": 1, "common_name": 1, "latin_name": 1, "slug": 1, "default_light_level": 1},
        ).to_list(200)
        species_lookup = {r['id']: r for r in rows}
    out = []
    for g in guilds:
        species_preview = []
        for sid in g.get('species_ids', []):
            s = species_lookup.get(sid)
            if s:
                species_preview.append({
                    "id": s['id'],
                    "slug": s.get('slug'),
                    "common_name": s['common_name'],
                    "latin_name": s['latin_name'],
                    "light": s.get('default_light_level'),
                })
        out.append({
            "id": g['id'],
            "slug": g['slug'],
            "name": g['name'],
            "subtitle": g.get('subtitle', ''),
            "accent_color": g.get('accent_color', '#3B6D11'),
            "tags": g.get('tags', []),
            "species_count": len(species_preview),
            "species": species_preview,
        })
    return {"guilds": out}

@api_router.get("/guilds/{slug}")
async def get_guild_detail(slug: str, current_user: dict = Depends(get_optional_user)):
    guild = await db.guilds.find_one({"slug": slug}, {"_id": 0})
    if not guild:
        raise HTTPException(status_code=404, detail="Guild not found")
    guild["design_notes"] = shown_safety_text(guild.get("design_notes"))
    rows = await db.species.find(
        {"id": {"$in": guild.get('species_ids', [])}},
        {"_id": 0},
    ).to_list(50)
    by_id = {r['id']: serialize_doc(r) for r in rows}
    species_full = [by_id[sid] for sid in guild.get('species_ids', []) if sid in by_id]
    return {
        "id": guild['id'],
        "slug": guild['slug'],
        "name": guild['name'],
        "subtitle": guild.get('subtitle', ''),
        "description": guild.get('description', ''),
        "design_notes": guild.get('design_notes', ''),
        "accent_color": guild.get('accent_color', '#3B6D11'),
        "tags": guild.get('tags', []),
        "species": species_full,
    }

# Phase 14B.2 — Species-level community performance reports.
#
# Aggregates anonymized data across the entire user base for a given species:
#   1. Success rate at 1 year (alive_at_1yr / total_with_>=1yr_history)
#   2. Avg days from acquisition to first bloom (when bloom care logs exist)
#   3. Most-common reported problems (from care logs and plant statuses)
#   4. Watering cadence among healthy plants (median of watering_frequency_days)
#
# Hardiness-zone breakdowns come in 14C; for now we only aggregate overall.

PROBLEM_KEYWORDS = {
    "yellow leaves": ["yellow"],
    "leaf drop": ["drop", "dropping", "shed"],
    "wilting": ["wilt", "wilting", "limp"],
    "root rot": ["rot", "mushy", "soft"],
    "pests": ["pest", "spider mite", "mealy", "scale", "thrip", "fungus gnat", "aphid"],
    "brown tips": ["brown tip", "crispy", "crispy edges", "brown edges"],
    "stretched / leggy": ["leggy", "stretched", "etiolated"],
}

def _extract_problems(text: str) -> list:
    if not text:
        return []
    t = text.lower()
    found = []
    for label, keys in PROBLEM_KEYWORDS.items():
        if any(k in t for k in keys):
            found.append(label)
    return found

@api_router.get("/encyclopedia/species/{species_id}/performance")
async def get_species_performance(species_id: str, current_user: dict = Depends(get_optional_user)):
    species = await db.species.find_one({"id": species_id}, {"_id": 0})
    if not species:
        raise HTTPException(status_code=404, detail="Species not found")
    # Pull all plants (including archived) so survival is computable
    plants = await db.plants.find(
        {"species_id": species_id},
        {"_id": 0, "id": 1, "user_id": 1, "status": 1, "is_archived": 1,
         "watering_frequency_days": 1, "created_at": 1, "deceased_at": 1},
    ).to_list(2000)
    total_plants = len(plants)
    unique_users = len({p.get('user_id') for p in plants if p.get('user_id')})
    # Phase 14C — fetch hardiness zones for the relevant users so we can
    # break stats down by zone.
    user_zones = {}
    if plants:
        user_ids = list({p.get('user_id') for p in plants if p.get('user_id')})
        user_rows = await db.users.find(
            {"id": {"$in": user_ids}},
            {"_id": 0, "id": 1, "hardiness_zone": 1, "hardiness_zone_system": 1},
        ).to_list(2000)
        user_zones = {u['id']: u for u in user_rows}
    now = datetime.now(timezone.utc)
    # 1) Success rate at 1y — limited to plants with ≥1y of recorded history
    cohort_one_year = []
    survivors_one_year = 0
    for p in plants:
        try:
            created = datetime.fromisoformat((p.get('created_at') or '').replace('Z', '+00:00'))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        age_days = (now - created).total_seconds() / 86400
        if age_days < 365:
            continue
        cohort_one_year.append(p)
        if not p.get('is_archived') and p.get('status') not in ('deceased', 'critical'):
            survivors_one_year += 1
    success_rate_1y = (
        round(survivors_one_year / len(cohort_one_year) * 100)
        if cohort_one_year else None
    )
    # 2) Avg days to first bloom — uses care logs with action='bloom' or note keyword
    bloom_logs = await db.care_logs.find(
        {"plant_id": {"$in": [p['id'] for p in plants]}, "action": "bloom"},
        {"_id": 0, "plant_id": 1, "logged_at": 1},
    ).to_list(2000)
    days_to_bloom = []
    plants_by_id = {p['id']: p for p in plants}
    seen_first = set()
    for bl in sorted(bloom_logs, key=lambda x: x.get('logged_at') or ''):
        pid = bl.get('plant_id')
        if pid in seen_first:
            continue
        seen_first.add(pid)
        plant = plants_by_id.get(pid)
        if not plant:
            continue
        try:
            created = datetime.fromisoformat((plant.get('created_at') or '').replace('Z', '+00:00'))
            bloom_at = datetime.fromisoformat(bl['logged_at'].replace('Z', '+00:00'))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if bloom_at.tzinfo is None:
                bloom_at = bloom_at.replace(tzinfo=timezone.utc)
            days_to_bloom.append((bloom_at - created).total_seconds() / 86400)
        except Exception:
            continue
    avg_days_to_bloom = (
        round(sum(days_to_bloom) / len(days_to_bloom)) if days_to_bloom else None
    )
    # 3) Common problems — scan care log notes for keyword hits
    note_logs = await db.care_logs.find(
        {"plant_id": {"$in": [p['id'] for p in plants]}, "notes": {"$ne": ""}},
        {"_id": 0, "notes": 1},
    ).to_list(5000)
    problem_counts = {}
    for log in note_logs:
        for prob in _extract_problems(log.get('notes', '')):
            problem_counts[prob] = problem_counts.get(prob, 0) + 1
    common_problems = sorted(
        [{"label": k, "count": v} for k, v in problem_counts.items()],
        key=lambda x: x['count'], reverse=True,
    )[:5]
    # 4) Successful watering cadence — median freq among healthy plants
    healthy_freqs = sorted(
        p.get('watering_frequency_days') for p in plants
        if p.get('status') == 'healthy' and p.get('watering_frequency_days')
    )
    median_water_days = None
    if healthy_freqs:
        mid = len(healthy_freqs) // 2
        median_water_days = (
            healthy_freqs[mid] if len(healthy_freqs) % 2
            else round((healthy_freqs[mid - 1] + healthy_freqs[mid]) / 2)
        )
    # Confidence label drives the disclosure wording on the frontend
    confidence = (
        "low" if total_plants < 5
        else ("emerging" if total_plants < 25 else "established")
    )
    # Phase 14C — by-hardiness-zone breakdown. Each zone shows survival % when
    # the cohort is large enough (≥3 plants ≥1y old per zone).
    by_zone = {}
    for p in plants:
        u = user_zones.get(p.get('user_id'))
        if not u or not u.get('hardiness_zone'):
            continue
        zone = u['hardiness_zone']
        bucket = by_zone.setdefault(zone, {
            'zone': zone,
            'system': u.get('hardiness_zone_system', 'USDA'),
            'total': 0,
            'cohort_one_year': 0,
            'survivors_one_year': 0,
        })
        bucket['total'] += 1
        try:
            created = datetime.fromisoformat((p.get('created_at') or '').replace('Z', '+00:00'))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            age_days = (datetime.now(timezone.utc) - created).total_seconds() / 86400
            if age_days >= 365:
                bucket['cohort_one_year'] += 1
                if not p.get('is_archived') and p.get('status') not in ('deceased', 'critical'):
                    bucket['survivors_one_year'] += 1
        except Exception:
            pass
    by_hardiness_zone = []
    for z in sorted(by_zone.keys()):
        b = by_zone[z]
        rate = (
            round(b['survivors_one_year'] / b['cohort_one_year'] * 100)
            if b['cohort_one_year'] >= 3 else None
        )
        by_hardiness_zone.append({
            'zone': b['zone'],
            'system': b['system'],
            'total_plants': b['total'],
            'cohort_one_year': b['cohort_one_year'],
            'success_rate_1y_pct': rate,
        })
    return {
        "species_id": species_id,
        "species_common_name": species.get('common_name'),
        "sample": {
            "total_plants": total_plants,
            "unique_growers": unique_users,
            "cohort_one_year": len(cohort_one_year),
            "confidence": confidence,
        },
        "success_rate_1y_pct": success_rate_1y,
        "avg_days_to_first_bloom": avg_days_to_bloom,
        "common_problems": common_problems,
        "median_watering_days_healthy": median_water_days,
        "by_hardiness_zone": by_hardiness_zone,
    }

# Species whose narrative is being written right now, so a burst of requests starts one model call, not many.
_NARRATIVES_IN_FLIGHT = set()

# Cached AI narrative summary of the performance report. Cache TTL 7 days.
@api_router.get("/encyclopedia/species/{species_id}/narrative")
async def get_species_narrative(species_id: str, current_user: dict = Depends(get_optional_user)):
    cached = await db.species_narratives.find_one({"species_id": species_id})
    now = datetime.now(timezone.utc)
    if cached:
        try:
            generated_at = datetime.fromisoformat(cached['generated_at'].replace('Z', '+00:00'))
            if generated_at.tzinfo is None:
                generated_at = generated_at.replace(tzinfo=timezone.utc)
            if (now - generated_at).total_seconds() < 7 * 86400:
                return {
                    "narrative": cached['narrative'],
                    "generated_at": cached['generated_at'],
                    "from_cache": True,
                }
        except Exception:
            pass
    # Build the performance payload first so we can prompt with structured stats
    species = await db.species.find_one({"id": species_id}, {"_id": 0})
    if not species:
        raise HTTPException(status_code=404, detail="Species not found")
    perf = await get_species_performance(species_id, current_user)
    # Skip narrative when sample size is too small to be meaningful
    if perf['sample']['total_plants'] == 0:
        return {
            "narrative": "Not enough growers on FloraGrove yet to summarize how this species fares in the community. As more people add it to their collections, this section will update.",
            "generated_at": now.isoformat(),
            "from_cache": False,
            "skipped_reason": "no_data",
        }
    # Generate via Claude, only for a signed-in account that is within its cost caps and only one at a time per
    # species; everyone else gets the plain summary built from the numbers below.
    narrative = None
    if current_user and species_id not in _NARRATIVES_IN_FLIGHT:
        _NARRATIVES_IN_FLIGHT.add(species_id)
        try:
            await _ai_guard(current_user)
            narrative = await ai_service.summarize_species_performance(species, perf)
            await entitlements.record_call(db, current_user['user_id'], "species_narrative")
        except HTTPException:
            pass  # over a cap: the plain summary is shown instead of an error
        except Exception as e:
            logger.warning(f"Species narrative generation failed: {e}")
        finally:
            _NARRATIVES_IN_FLIGHT.discard(species_id)
    if not narrative:
        # Deterministic fallback so the surface is never empty
        bits = []
        if perf['success_rate_1y_pct'] is not None:
            bits.append(
                f"{perf['success_rate_1y_pct']}% of growers on FloraGrove keep this plant alive past one year"
                f" (across {perf['sample']['cohort_one_year']} plants with at least a year of history)."
            )
        if perf['median_watering_days_healthy'] is not None:
            bits.append(
                f"Healthy specimens are watered roughly every {perf['median_watering_days_healthy']} days."
            )
        if perf['common_problems']:
            top = perf['common_problems'][0]['label']
            bits.append(f"The most commonly reported issue is {top}.")
        if perf['avg_days_to_first_bloom']:
            bits.append(
                f"From acquisition to first bloom takes about {perf['avg_days_to_first_bloom']} days on average."
            )
        narrative = " ".join(bits) if bits else (
            "Early data — not enough patterns yet to summarize. Check back as more growers add this species."
        )
    await db.species_narratives.update_one(
        {"species_id": species_id},
        {"$set": {
            "species_id": species_id,
            "narrative": narrative,
            "generated_at": now.isoformat(),
        }},
        upsert=True,
    )
    return {
        "narrative": narrative,
        "generated_at": now.isoformat(),
        "from_cache": False,
    }

# Phase 14C — WANT LIST + SWAP GATING

class WantListAddBody(BaseModel):
    species_id: str
    note: Optional[str] = None
    priority: Optional[str] = "medium"  # "low" | "medium" | "high"

@api_router.get("/users/me/wants")
async def list_my_wants(current_user: dict = Depends(get_current_user)):
    """Return the user's want list, hydrated with species metadata."""
    wants = await db.want_list.find(
        {"user_id": current_user['user_id']},
        {"_id": 0},
    ).sort("created_at", -1).to_list(200)
    if not wants:
        return {"wants": []}
    species_ids = [w['species_id'] for w in wants]
    species = await db.species.find(
        {"id": {"$in": species_ids}},
        {"_id": 0, "id": 1, "common_name": 1, "latin_name": 1, "slug": 1,
         "default_light_level": 1, "default_watering_days": 1, "flags": 1},
    ).to_list(200)
    by_id = {s['id']: s for s in species}
    out = []
    for w in wants:
        s = by_id.get(w['species_id'])
        if not s:
            continue
        out.append({
            "id": w['id'],
            "species_id": w['species_id'],
            "species": s,
            "note": w.get('note', ''),
            "priority": w.get('priority', 'medium'),
            "created_at": w.get('created_at'),
        })
    return {"wants": out}

@api_router.post("/users/me/wants")
async def add_to_want_list(body: WantListAddBody, current_user: dict = Depends(get_current_user)):
    species = await db.species.find_one({"id": body.species_id})
    if not species:
        raise HTTPException(status_code=404, detail="Species not found")
    existing = await db.want_list.find_one({
        "user_id": current_user['user_id'],
        "species_id": body.species_id,
    })
    if existing:
        return {"already": True, "id": existing.get('id')}
    entry = {
        "id": str(uuid.uuid4()),
        "user_id": current_user['user_id'],
        "species_id": body.species_id,
        "note": (body.note or '').strip(),
        "priority": body.priority or 'medium',
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.want_list.insert_one(entry)
    return {"added": True, "id": entry['id']}

@api_router.delete("/users/me/wants/{species_id}")
async def remove_from_want_list(species_id: str, current_user: dict = Depends(get_current_user)):
    res = await db.want_list.delete_one({
        "user_id": current_user['user_id'],
        "species_id": species_id,
    })
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Not on your want list")
    return {"removed": True}

# Phase 14C — 1-month "adjust your AI schedule?" nudges. When a plant's
# watering schedule was AI-suggested and ≥30 days have passed without the user
# touching the cadence, surface a single nudge so they can confirm/adjust.
# This closes the loop on the "AI-suggested" label.
AI_SCHEDULE_REVIEW_DAYS = 30

def _is_schedule_review_due(plant: dict) -> bool:
    if plant.get('watering_frequency_source') != 'ai':
        return False
    set_at = (
        plant.get('watering_frequency_set_at')
        or plant.get('updated_at')
        or plant.get('created_at')
    )
    if not set_at:
        return False
    try:
        ts = datetime.fromisoformat(set_at.replace('Z', '+00:00'))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        days = (datetime.now(timezone.utc) - ts).total_seconds() / 86400
        return days >= AI_SCHEDULE_REVIEW_DAYS
    except Exception:
        return False

@api_router.get("/notifications/schedule-reviews")
async def list_schedule_review_nudges(current_user: dict = Depends(get_current_user)):
    """Plants whose AI-suggested watering schedule is due for review.
    Suppress plants the user already dismissed (review_acknowledged_at within
    the same window) so the nudge isn't spammy."""
    plants = await db.plants.find(
        {"user_id": current_user['user_id'], "is_archived": {"$ne": True}},
        {"_id": 0},
    ).to_list(500)
    due = []
    for p in plants:
        if not _is_schedule_review_due(p):
            continue
        ack = p.get('schedule_review_acknowledged_at')
        if ack:
            try:
                ack_ts = datetime.fromisoformat(ack.replace('Z', '+00:00'))
                if ack_ts.tzinfo is None:
                    ack_ts = ack_ts.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - ack_ts).total_seconds() / 86400
                if age < AI_SCHEDULE_REVIEW_DAYS:
                    continue
            except Exception:
                pass
        due.append({
            "plant_id": p.get('id'),
            "common_name": p.get('common_name'),
            "nickname": p.get('nickname'),
            "photo_url": p.get('photo_url'),
            "watering_frequency_days": p.get('watering_frequency_days'),
        })
    return {"plants": due, "count": len(due)}

@api_router.get("/plants/{plant_id}/schedule-suggestion")
async def get_schedule_suggestion(plant_id: str, current_user: dict = Depends(get_current_user)):
    """A suggested watering interval from the person's soil checks, or from the room's light. Never applied for them."""
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']}, {"_id": 0})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    logs = await db.care_logs.find(
        {"plant_id": plant_id, "user_id": current_user['user_id'], "action": {"$in": ["water", "soil_check"]}}, {"_id": 0}
    ).sort("logged_at", -1).limit(60).to_list(60)
    room_doc = await db.rooms.find_one({"user_id": current_user['user_id'], "name": plant.get('room')}) if plant.get('room') else None
    species = await find_library_species(plant.get('species_id'), plant.get('latin_name'), plant.get('common_name'))
    return {"suggestion": schedule_tuning.suggest(plant, logs, (room_doc or {}).get('light'), species)}


class ScheduleSuggestionDismiss(BaseModel):
    days: int = Field(..., ge=1, le=limits.MAX_WATERING_DAYS)


@api_router.post("/plants/{plant_id}/schedule-suggestion/dismiss")
async def dismiss_schedule_suggestion(plant_id: str, body: ScheduleSuggestionDismiss, current_user: dict = Depends(get_current_user)):
    """Not now. The same number is not suggested again until the schedule changes."""
    result = await db.plants.update_one(
        {"id": plant_id, "user_id": current_user['user_id']},
        {"$set": {"schedule_suggestion_dismissed_days": body.days}},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Plant not found")
    return {"dismissed": True}


@api_router.post("/plants/{plant_id}/schedule-review/acknowledge")
async def acknowledge_schedule_review(plant_id: str, current_user: dict = Depends(get_current_user)):
    """User saw the nudge and either confirmed or adjusted — either way,
    suppress the nudge for another 30 days."""
    plant = await db.plants.find_one({"id": plant_id, "user_id": current_user['user_id']})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    await db.plants.update_one(
        {"id": plant_id},
        {"$set": {
            "schedule_review_acknowledged_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"acknowledged": True}

# ============ PHASE 14C.3 — 8-SECTION PACT VERIFICATION FLOW ============
#
# Per Supplement v2 Part C: Verification is a deliberate, high-friction flow.
# Each of the 8 community pact sections must be acknowledged with its own
# checkbox. There is no "agree to all" shortcut — the friction is the feature.
#
# Pact version: '1.0'. If the pact text changes in the future, bump
# CURRENT_PACT_VERSION; users with a stale `verification_pact_version` must
# re-verify before their next swap.
#
# Endpoints:
#   POST /api/users/me/verification/start
#   POST /api/users/me/verification/confirm-email
#   POST /api/users/me/verification/phone     (body: {phone?: str, skip?: bool})
#   POST /api/users/me/verification/agree     (body: {acknowledgments: {1..8: bool}, pact_version: '1.0'})
#   GET  /api/users/me/verification           (current state)

CURRENT_PACT_VERSION = "1.0"
PACT_REQUIRED_SECTIONS = [1, 2, 3, 4, 5, 6, 7, 8]

# Lazy-seed the Verified badge so it's available the moment a user
# completes the pact (Phase 14C.3.b will replace this stub with the full
# 170-badge catalog seed).
async def _ensure_verified_badge() -> dict:
    badge = await db.badges.find_one({"slug": "verified_user"})
    if badge:
        return badge
    doc = {
        "id": str(uuid.uuid4()),
        "slug": "verified_user",
        "name": "Pact signed",
        "description": "Signed the FloraGrove community pact.",
        "category": "Community",
        "icon": "shield-check",
        "tier": None,
        "earnable": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.badges.insert_one(doc)
    return doc

async def _award_badge_idempotent(user_id: str, slug: str):
    """Generic badge award. Skips if user already has it."""
    badge = await db.badges.find_one({"slug": slug})
    if not badge:
        return None
    existing = await db.user_badges.find_one({"user_id": user_id, "badge_slug": slug})
    if existing:
        return existing
    entry = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "badge_id": badge["id"],
        "badge_slug": slug,
        "earned_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.user_badges.insert_one(entry)
    return entry


def _serialize_verification(user: dict) -> dict:
    """Public verification-state snapshot for the UI."""
    return {
        "verification_started_at": user.get("verification_started_at"),
        "verification_email_confirmed": bool(user.get("verification_email_confirmed")),
        "verification_email_confirmed_at": user.get("verification_email_confirmed_at"),
        "verification_phone": user.get("verification_phone"),
        "verification_phone_skipped": bool(user.get("verification_phone_skipped")),
        "is_verified": bool(user.get("is_verified")),
        "verified_user": bool(user.get("verified_user") or user.get("is_verified")),
        "verified_at": user.get("verified_at"),
        "pact_signed_at": user.get("pact_signed_at"),
        "verification_pact_version": user.get("verification_pact_version"),
        "current_pact_version": CURRENT_PACT_VERSION,
        "needs_reverification": bool(
            user.get("is_verified")
            and user.get("verification_pact_version")
            and user.get("verification_pact_version") != CURRENT_PACT_VERSION
        ),
        "verified_by_admin": bool(user.get("verified_by_admin")),
    }


@api_router.get("/users/me/verification")
async def get_verification_status(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    return _serialize_verification(user)


@api_router.post("/users/me/verification/start")
async def start_verification(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    updates = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if not user.get("verification_started_at"):
        updates["verification_started_at"] = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"id": current_user["user_id"]}, {"$set": updates})
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    return _serialize_verification(user)


@api_router.post("/users/me/verification/confirm-email")
async def confirm_verification_email(current_user: dict = Depends(get_current_user)):
    """Soft confirmation: the user is asserting the email on file is one they
    check. We do not send a confirmation link in this MVP; that's a future
    plumbing job. We just record the assertion + a timestamp."""
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.users.update_one(
        {"id": current_user["user_id"]},
        {"$set": {
            "verification_email_confirmed": True,
            "verification_email_confirmed_at": now_iso,
            "updated_at": now_iso,
        }},
    )
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    return _serialize_verification(user)


class VerificationPhoneBody(BaseModel):
    phone: Optional[str] = None
    skip: Optional[bool] = False


@api_router.post("/users/me/verification/phone")
async def set_verification_phone(
    body: VerificationPhoneBody,
    current_user: dict = Depends(get_current_user),
):
    now_iso = datetime.now(timezone.utc).isoformat()
    updates: dict = {"updated_at": now_iso}
    if body.skip:
        updates["verification_phone_skipped"] = True
        # don't blank an existing phone if user changes their mind to skip;
        # they can clear it explicitly via PATCH /users/me if they want.
    elif body.phone:
        cleaned = body.phone.strip()
        if len(cleaned) < 4:
            raise HTTPException(status_code=400, detail="Phone number is too short")
        if len(cleaned) > 32:
            raise HTTPException(status_code=400, detail="Phone number is too long")
        updates["verification_phone"] = cleaned
        updates["verification_phone_skipped"] = False
    else:
        raise HTTPException(status_code=400, detail="Provide a phone number or set skip=true")
    await db.users.update_one({"id": current_user["user_id"]}, {"$set": updates})
    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    return _serialize_verification(user)


class VerificationAgreeBody(BaseModel):
    # The 8 numbered acknowledgements from Supplement v2 Part C. Keys are
    # accepted as ints OR string-ints to be lenient with JSON conventions.
    acknowledgments: Dict[str, bool]
    pact_version: Optional[str] = None


@api_router.post("/users/me/verification/agree")
async def agree_to_pact(
    body: VerificationAgreeBody,
    current_user: dict = Depends(get_current_user),
):
    # Normalise keys to ints
    acks: dict = {}
    for k, v in (body.acknowledgments or {}).items():
        try:
            acks[int(k)] = bool(v)
        except (ValueError, TypeError):
            continue
    missing = [n for n in PACT_REQUIRED_SECTIONS if not acks.get(n)]
    if missing:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "pact_incomplete",
                "message": "All 8 sections must be acknowledged before verification can complete.",
                "missing_sections": missing,
            },
        )
    pact_version = (body.pact_version or CURRENT_PACT_VERSION).strip()
    if pact_version != CURRENT_PACT_VERSION:
        raise HTTPException(
            status_code=400,
            detail=f"Pact version mismatch. Expected '{CURRENT_PACT_VERSION}', got '{pact_version}'.",
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    updates = {
        "is_verified": True,
        "verified_user": True,
        "verified_at": now_iso,
        "pact_signed_at": now_iso,
        "verification_pact_version": pact_version,
        "verification_completed_at": now_iso,
        "verification_acknowledgments": {str(n): True for n in PACT_REQUIRED_SECTIONS},
        "updated_at": now_iso,
    }
    # If admin had previously fast-tracked them, clear that flag — this is
    # now a self-completed verification.
    if not (await db.users.find_one({"id": current_user["user_id"]}) or {}).get("verified_by_admin"):
        updates["verified_by_admin"] = False
    await db.users.update_one({"id": current_user["user_id"]}, {"$set": updates})

    # Lazy-seed and award the Verified badge.
    await _ensure_verified_badge()
    await _award_badge_idempotent(current_user["user_id"], "verified_user")

    user = await db.users.find_one({"id": current_user["user_id"]}) or {}
    return {
        **_serialize_verification(user),
        "badge_awarded": "verified_user",
    }



# ============ ADMIN/DEMO ROUTES ============

# Phase 14C — Manual subscription + verification grants. Per the scoping
# round, verified-Pro is admin-only (no automated payment yet). This is also
# the path the demo seed uses to mark Clare as verified for testing.

class AdminVerifyBody(BaseModel):
    is_verified: Optional[bool] = None
    subscription_tier: Optional[str] = None  # "free" | "pro"
    pro_active: Optional[bool] = None
    pro_started_at: Optional[str] = None
    pact_signed_at: Optional[str] = None

def _deny_admin(current_user: dict):
    """Refuse an admin route to someone who isn't an admin, and keep a record of the attempt."""
    security_log.event("admin.denied", logging.WARNING, actor_id=(current_user or {}).get("user_id"))
    raise HTTPException(status_code=403, detail="Admin access required")


@api_router.post("/admin/users/{user_id}/verify")
async def admin_verify_user(
    user_id: str, body: AdminVerifyBody,
    current_user: dict = Depends(get_current_user),
):
    admin = await db.users.find_one({"id": current_user['user_id']})
    if not admin or not admin.get('is_admin'):
        _deny_admin(current_user)
    target = await db.users.find_one({"id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="At least one field required")
    if 'is_verified' in updates and updates['is_verified'] and 'pact_signed_at' not in updates:
        # Mark a server-recorded pact_signed_at when the admin is fast-tracking
        # verification without the user manually completing the pact UI (Clare
        # in the demo seed). Audit by updated_at + is_verified_by_admin.
        updates['pact_signed_at'] = datetime.now(timezone.utc).isoformat()
        updates['verified_by_admin'] = True
    if 'subscription_tier' in updates and updates['subscription_tier'] == 'pro':
        if 'pro_active' not in updates:
            updates['pro_active'] = True
        if 'pro_started_at' not in updates:
            updates['pro_started_at'] = datetime.now(timezone.utc).isoformat()
    updates['updated_at'] = datetime.now(timezone.utc).isoformat()
    changed = [k for k in updates if k != 'updated_at']
    # Who changed what, from what to what: an append-only record, since this route can grant Pro and verified status.
    await db.admin_audit.insert_one({
        "id": str(uuid.uuid4()), "action": "verify_user", "actor_id": current_user['user_id'], "target_id": user_id,
        "before": {k: target.get(k) for k in changed}, "after": {k: updates[k] for k in changed},
        "at": updates['updated_at'],
    })
    security_log.event("admin.verify_user", actor_id=current_user['user_id'], target_id=user_id, fields=changed)
    await db.users.update_one({"id": user_id}, {"$set": updates})
    user = await db.users.find_one({"id": user_id})
    return serialize_doc(_own_account(user))

def _shown(user: Optional[dict], field: str, viewer_id: Optional[str] = None) -> str:
    """A display name or avatar as another person may see it. Only people who made their profile public show them;
    everyone else is just a username. A person always sees their own."""
    if not user:
        return ""
    if viewer_id and user.get("id") == viewer_id:
        return user.get(field, "") or ""
    return (user.get(field, "") or "") if user.get("profile_public") is True else ""


PUBLIC_USER_FIELDS = ("id", "username", "display_name", "avatar_url", "verified_user", "verified_by_admin")
PUBLIC_PLANT_FIELDS = ("id", "common_name", "latin_name", "nickname", "photo_url")


def _public_user(user: Optional[dict], viewer_id: Optional[str] = None) -> Optional[dict]:
    """What another person may see of an account: a username, a name and avatar if they made their profile public,
    and a badge. Never email, phone, postcode or internal flags."""
    if not user:
        return None
    out = {f: user.get(f, "" if f in ("username", "display_name", "avatar_url") else (False if f.startswith("verified") else None))
           for f in PUBLIC_USER_FIELDS}
    out["display_name"] = _shown(user, "display_name", viewer_id)
    out["avatar_url"] = _shown(user, "avatar_url", viewer_id)
    return out


def _public_plant(plant: Optional[dict]) -> Optional[dict]:
    """What another person may see of a plant: its names and cover photo, not notes, room or the photo gallery."""
    if not plant:
        return None
    return {f: plant.get(f, "") for f in PUBLIC_PLANT_FIELDS}


async def _require_swap_eligible(user_id: str):
    """The swap rules (account age, Pro, community pact) hold on the server, not only in the app."""
    user = await db.users.find_one({"id": user_id})
    result = _swap_eligibility(user)
    if not result["eligible"]:
        raise HTTPException(status_code=403, detail={
            "code": "swap_not_eligible", "missing": result["missing"], "reasons": result["reasons"],
            "message": "Swaps aren't open to this account yet.",
        })


# Phase 14C — Swap-eligibility helper. Three conditions all true:
# (1) account ≥ 90 days old, (2) pro_active, (3) is_verified.
def _swap_eligibility(user: dict) -> dict:
    if not user:
        return {"eligible": False, "missing": ["account"], "reasons": ["No account"]}
    missing = []
    reasons = []
    # 1. Account age
    try:
        created = datetime.fromisoformat((user.get('created_at') or '').replace('Z', '+00:00'))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - created).total_seconds() / 86400
    except Exception:
        age_days = 0
    if age_days < 90:
        missing.append("account_age")
        reasons.append(f"Account is {int(age_days)} days old. Swaps unlock at 90 days.")
    # 2. Pro
    if not (user.get('pro_active') or entitlements.is_pro(user)):
        missing.append("pro")
        reasons.append("Active Pro subscription required.")
    # 3. Verified
    if not user.get('is_verified'):
        missing.append("verified")
        reasons.append("Sign the community pact first.")
    return {
        "eligible": len(missing) == 0,
        "missing": missing,
        "reasons": reasons,
        "account_age_days": int(age_days),
        "pro_active": bool(user.get('pro_active') or entitlements.is_pro(user)),
        "is_verified": bool(user.get('is_verified')),
    }

@api_router.get("/swaps/eligibility")
async def get_swap_eligibility(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    return _swap_eligibility(user)


# ============ SWAP MATCHING ============

class SwapInterestInput(BaseModel):
    plant_id: str
    owner_id: Optional[str] = None


@api_router.post("/swaps/interest")
async def express_swap_interest(input: SwapInterestInput, current_user: dict = Depends(get_current_user)):
    """Swipe right — express interest in another user's plant."""
    user_id = current_user['user_id']
    await require_can_take_part(user_id)
    await _require_swap_eligible(user_id)
    # Verify the plant exists, belongs to someone else and was listed for swap by its owner
    plant = await db.plants.find_one({"id": input.plant_id, "is_archived": {"$ne": True}, "offered_for_swap": True})
    if not plant:
        raise HTTPException(status_code=404, detail="Plant not found")
    if plant['user_id'] == user_id:
        raise HTTPException(status_code=400, detail="Cannot express interest in your own plant")
    owner_id = plant['user_id']
    if owner_id in await moderation.hidden_user_ids(db, user_id):
        raise HTTPException(status_code=404, detail="Plant not found")
    # Prevent duplicate interest
    existing = await db.swap_interests.find_one({
        "user_id": user_id, "plant_id": input.plant_id
    })
    if existing:
        return {"already_interested": True, "interest_id": existing['id']}
    interest_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    await db.swap_interests.insert_one({
        "id": interest_id,
        "user_id": user_id,
        "plant_id": input.plant_id,
        "owner_id": owner_id,
        "status": "pending",  # pending | matched | declined | expired
        "created_at": now,
    })
    # Check for mutual interest — does the owner want any of our plants?
    mutual = await db.swap_interests.find_one({
        "user_id": owner_id,
        "owner_id": user_id,
        "status": "pending",
    })
    if mutual:
        # Create a match
        match_id = str(uuid.uuid4())
        await db.swaps.insert_one({
            "id": match_id,
            "user_a": user_id,
            "user_b": owner_id,
            "interest_a": interest_id,
            "interest_b": mutual['id'],
            "plant_a": mutual.get('plant_id'),  # plant from user_a that owner wants
            "plant_b": input.plant_id,           # plant from owner that user_a wants
            "status": "matched",  # matched | messaging | confirmed | completed | cancelled
            "created_at": now,
            "updated_at": now,
        })
        # Update both interests to matched
        await db.swap_interests.update_many(
            {"id": {"$in": [interest_id, mutual['id']]}},
            {"$set": {"status": "matched"}}
        )
        # Notify both users
        user_doc = await db.users.find_one({"id": user_id})
        owner_doc = await db.users.find_one({"id": owner_id})
        await create_notification(
            user_id=owner_id, ntype="swap_match",
            title="You have a swap match!",
            body=f"@{(user_doc or {}).get('username', 'someone')} is interested in swapping. Check your matches.",
            entity_type="swap", entity_id=match_id,
        )
        await create_notification(
            user_id=user_id, ntype="swap_match",
            title="You have a swap match!",
            body=f"@{(owner_doc or {}).get('username', 'someone')} is also interested. You can now message each other.",
            entity_type="swap", entity_id=match_id,
        )
        return {"interested": True, "matched": True, "match_id": match_id, "interest_id": interest_id}

    return {"interested": True, "matched": False, "interest_id": interest_id}


@api_router.post("/swaps/pass")
async def pass_swap(input: SwapInterestInput, current_user: dict = Depends(get_current_user)):
    """Swipe left — record a pass so we don't show this card again."""
    existing = await db.swap_passes.find_one({
        "user_id": current_user['user_id'], "plant_id": input.plant_id
    })
    if existing:
        return {"already_passed": True}
    await db.swap_passes.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user['user_id'],
        "plant_id": input.plant_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"passed": True}


@api_router.get("/swaps/matches")
async def get_swap_matches(current_user: dict = Depends(get_current_user)):
    """Get all active swap matches for the current user."""
    user_id = current_user['user_id']
    matches = await db.swaps.find({
        "$or": [{"user_a": user_id}, {"user_b": user_id}],
        "status": {"$in": ["matched", "messaging", "confirmed"]},
    }).sort("created_at", -1).to_list(50)

    hidden = await moderation.hidden_user_ids(db, user_id)
    result = []
    for m in matches:
        other_id = m['user_b'] if m['user_a'] == user_id else m['user_a']
        if other_id in hidden:
            continue
        other_user = await db.users.find_one({"id": other_id})
        # Get the plants involved
        my_plant_id = m.get('plant_a') if m['user_a'] == user_id else m.get('plant_b')
        their_plant_id = m.get('plant_b') if m['user_a'] == user_id else m.get('plant_a')
        my_plant = await db.plants.find_one({"id": my_plant_id}, {"_id": 0}) if my_plant_id else None
        their_plant = await db.plants.find_one({"id": their_plant_id}, {"_id": 0}) if their_plant_id else None
        # Unread message count
        unread = await db.swap_messages.count_documents({
            "swap_id": m['id'], "sender_id": other_id, "is_read": False,
        })
        result.append({
            "match": serialize_doc(m),
            "other_user": _public_user(other_user, user_id),
            "my_plant": serialize_doc(my_plant) if my_plant else None,
            "their_plant": _public_plant(their_plant),
            "unread_messages": unread,
        })
    return {"matches": result}


@api_router.get("/swaps/{swap_id}")
async def get_swap_detail(swap_id: str, current_user: dict = Depends(get_current_user)):
    """Get a single swap with messages."""
    user_id = current_user['user_id']
    swap = await db.swaps.find_one({
        "id": swap_id,
        "$or": [{"user_a": user_id}, {"user_b": user_id}],
    })
    if not swap:
        raise HTTPException(status_code=404, detail="Swap not found")
    other_id = swap['user_b'] if swap['user_a'] == user_id else swap['user_a']
    if other_id in await moderation.hidden_user_ids(db, user_id):
        raise HTTPException(status_code=404, detail="Swap not found")
    other_user = await db.users.find_one({"id": other_id})
    messages = await db.swap_messages.find({"swap_id": swap_id}).sort("created_at", 1).to_list(200)
    # Mark their messages as read
    await db.swap_messages.update_many(
        {"swap_id": swap_id, "sender_id": other_id, "is_read": False},
        {"$set": {"is_read": True}}
    )
    return {
        "swap": serialize_doc(swap),
        "other_user": _public_user(other_user, user_id),
        "messages": [serialize_doc(msg) for msg in messages],
    }


class SwapMessageInput(BaseModel):
    body: str


@api_router.post("/swaps/{swap_id}/messages")
async def send_swap_message(swap_id: str, input: SwapMessageInput, current_user: dict = Depends(get_current_user)):
    """Send a message within a swap conversation."""
    user_id = current_user['user_id']
    await _require_swap_eligible(user_id)
    swap = await db.swaps.find_one({
        "id": swap_id,
        "$or": [{"user_a": user_id}, {"user_b": user_id}],
        "status": {"$in": ["matched", "messaging", "confirmed"]},
    })
    if not swap:
        raise HTTPException(status_code=404, detail="Swap not found or not active")
    if (swap['user_b'] if swap['user_a'] == user_id else swap['user_a']) in await moderation.hidden_user_ids(db, user_id):
        raise HTTPException(status_code=404, detail="Swap not found or not active")
    if not input.body.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")
    content_filter.check(input.body, "swap_message", user_id)
    # Upgrade status to messaging on first message
    if swap['status'] == 'matched':
        await db.swaps.update_one({"id": swap_id}, {"$set": {"status": "messaging", "updated_at": datetime.now(timezone.utc).isoformat()}})
    other_id = swap['user_b'] if swap['user_a'] == user_id else swap['user_a']
    msg_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    msg = {
        "id": msg_id,
        "swap_id": swap_id,
        "sender_id": user_id,
        "body": input.body.strip()[:1000],
        "is_read": False,
        "created_at": now,
    }
    await db.swap_messages.insert_one(msg)
    # Notify recipient
    user_doc = await db.users.find_one({"id": user_id})
    await create_notification(
        user_id=other_id, ntype="swap_message",
        title="New swap message",
        body=f"@{(user_doc or {}).get('username', 'someone')}: {input.body.strip()[:80]}",
        entity_type="swap", entity_id=swap_id,
        actor_id=user_id,
    )
    return serialize_doc(msg)


@api_router.post("/swaps/{swap_id}/confirm")
async def confirm_swap(swap_id: str, current_user: dict = Depends(get_current_user)):
    """Both users must confirm to complete a swap."""
    user_id = current_user['user_id']
    await _require_swap_eligible(user_id)
    swap = await db.swaps.find_one({
        "id": swap_id,
        "$or": [{"user_a": user_id}, {"user_b": user_id}],
        "status": {"$in": ["matched", "messaging", "confirmed"]},
    })
    if not swap:
        raise HTTPException(status_code=404, detail="Swap not found or not active")
    confirm_field = "confirmed_a" if swap['user_a'] == user_id else "confirmed_b"
    other_confirm = "confirmed_b" if swap['user_a'] == user_id else "confirmed_a"
    now = datetime.now(timezone.utc).isoformat()
    update = {"$set": {confirm_field: True, "updated_at": now}}
    # If the other side already confirmed, complete the swap
    if swap.get(other_confirm):
        update["$set"]["status"] = "completed"
        update["$set"]["completed_at"] = now
    else:
        update["$set"]["status"] = "confirmed"
    await db.swaps.update_one({"id": swap_id}, update)
    # If completed, award badges
    if swap.get(other_confirm):
        await check_and_award_badges(swap['user_a'])
        await check_and_award_badges(swap['user_b'])
        # Notify both
        for uid in [swap['user_a'], swap['user_b']]:
            await create_notification(
                user_id=uid, ntype="swap_completed",
                title="Swap completed!",
                body="Both growers confirmed — your swap is officially done. Happy growing!",
                entity_type="swap", entity_id=swap_id,
            )
        # Update user stats
        await db.users.update_one({"id": swap['user_a']}, {"$inc": {"swap_count": 1}})
        await db.users.update_one({"id": swap['user_b']}, {"$inc": {"swap_count": 1}})

    return {"confirmed": True, "completed": bool(swap.get(other_confirm))}


@api_router.post("/swaps/{swap_id}/cancel")
async def cancel_swap(swap_id: str, current_user: dict = Depends(get_current_user)):
    """Cancel an active swap."""
    user_id = current_user['user_id']
    swap = await db.swaps.find_one({
        "id": swap_id,
        "$or": [{"user_a": user_id}, {"user_b": user_id}],
        "status": {"$in": ["matched", "messaging", "confirmed"]},
    })
    if not swap:
        raise HTTPException(status_code=404, detail="Swap not found or already completed")
    await db.swaps.update_one({"id": swap_id}, {"$set": {
        "status": "cancelled", "cancelled_by": user_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }})
    other_id = swap['user_b'] if swap['user_a'] == user_id else swap['user_a']
    user_doc = await db.users.find_one({"id": user_id})
    await create_notification(
        user_id=other_id, ntype="swap_cancelled",
        title="Swap cancelled",
        body=f"@{(user_doc or {}).get('username', 'someone')} cancelled the swap. No worries — more matches will come.",
        entity_type="swap", entity_id=swap_id,
        actor_id=user_id,
    )
    return {"cancelled": True}


@api_router.get("/swaps/interests/sent")
async def get_sent_interests(current_user: dict = Depends(get_current_user)):
    """Get plants the user has expressed interest in (pending only)."""
    interests = await db.swap_interests.find({
        "user_id": current_user['user_id'], "status": "pending"
    }).sort("created_at", -1).to_list(100)
    hidden = await moderation.hidden_user_ids(db, current_user['user_id'])
    return {"interests": [serialize_doc(i) for i in interests if i.get('owner_id') not in hidden]}


@api_router.get("/swaps/interests/received")
async def get_received_interests(current_user: dict = Depends(get_current_user)):
    """Get pending interests from other users in the current user's plants."""
    interests = await db.swap_interests.find({
        "owner_id": current_user['user_id'], "status": "pending"
    }).sort("created_at", -1).to_list(100)
    hidden = await moderation.hidden_user_ids(db, current_user['user_id'])
    result = []
    for i in interests:
        if i['user_id'] in hidden:
            continue
        user_doc = await db.users.find_one({"id": i['user_id']})
        plant_doc = await db.plants.find_one({"id": i['plant_id']}, {"_id": 0})
        result.append({
            "interest": serialize_doc(i),
            "user": _public_user(user_doc, current_user['user_id']),
            "plant": serialize_doc(plant_doc) if plant_doc else None,
        })
    return {"interests": result}

def _demo_routes_only_outside_production():
    """The demo reset tools wipe and reseed test accounts, so they don't exist on a deployed server."""
    if is_production():
        raise HTTPException(status_code=404, detail="Not found")


@api_router.get("/admin/demo/status", dependencies=[Depends(_demo_routes_only_outside_production)])
async def get_demo_status(current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user.get('is_admin'):
        _deny_admin(current_user)
    
    # Get status for all test accounts
    test_users = ["mayagreens", "rootsandstems", "clarenolan_studio", "groveling"]
    status_data = []
    
    for username in test_users:
        user_doc = await db.users.find_one({"username": username})
        if not user_doc:
            continue
        
        check_in_summary = await check_ins_mod.get_summary(db, user_doc['id'])
        plants_count = await db.plants.count_documents({"user_id": user_doc['id'], "is_archived": {"$ne": True}})
        bouquets_count = await db.bouquets.count_documents({"user_id": user_doc['id'], "is_active": True})
        
        # Last care log
        last_care = await db.care_logs.find_one(
            {"user_id": user_doc['id']},
            sort=[("logged_at", -1)]
        )
        
        status_data.append({
            "username": username,
            "display_name": user_doc.get('display_name', username),
            "tier": user_doc.get('tier', 'free'),
            "check_ins_this_week": check_in_summary["this_week"],
            "plants_count": plants_count,
            "active_bouquets": bouquets_count,
            "last_care_log": last_care['logged_at'] if last_care else None
        })
    
    return {"accounts": status_data}

@api_router.post("/admin/demo/reset/{username}", dependencies=[Depends(_demo_routes_only_outside_production)])
async def reset_test_account(username: str, current_user: dict = Depends(get_current_user)):
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user or not user.get('is_admin'):
        _deny_admin(current_user)

    if username not in ["mayagreens", "rootsandstems", "clarenolan_studio", "groveling"]:
        raise HTTPException(status_code=400, detail="Invalid test account")

    # Dynamically import to avoid loading seed module at startup
    try:
        from seed_testing import (
            clear_test_account,
            seed_maya, seed_james, seed_clare, seed_groveling,
        )
    except Exception as e:
        logger.exception("Failed importing seed_testing")
        raise HTTPException(status_code=500, detail="The demo tools are not available right now.")

    # Cascading delete across all collections
    await clear_test_account(db, username)

    # Re-seed the specific account
    try:
        if username == "mayagreens":
            await seed_maya(db)
        elif username == "rootsandstems":
            await seed_james(db)
        elif username == "clarenolan_studio":
            await seed_clare(db)
        elif username == "groveling":
            await seed_groveling(db)
    except Exception as e:
        logger.exception(f"Seeding failed for {username}")
        raise HTTPException(status_code=500, detail="The reset did not finish. Check the server log.")

    return {"success": True, "message": f"Reset and reseeded @{username}"}

@api_router.post("/admin/demo/quick-state", dependencies=[Depends(_demo_routes_only_outside_production)])
async def set_quick_state(
    username: str,
    action: str,
    current_user: dict = Depends(get_current_user)
):
    user = await db.users.find_one({"id": current_user['user_id']})
    if not user.get('is_admin'):
        _deny_admin(current_user)
    
    target_user = await db.users.find_one({"username": username})
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # The old streak and unlock shortcuts are gone: the community is open to
    # everyone and check-ins come from real activity.
    return {"success": False, "message": "Unknown action"}

# ---------------------------------------------------------------------------
# Waitlist (public, no auth). Used by the /waitlist landing page (Studio 12).
# The reply is the same whether or not the email was already on the list, so the
# endpoint can't be used to find out who has signed up. Only a brand-new signup gets
# a token, and the token is what lets that visitor change their beta opt-in.
# ---------------------------------------------------------------------------
class WaitlistJoinInput(BaseModel):
    email: EmailStr
    source: Optional[str] = Field(default=None, max_length=40)


class WaitlistBetaInput(BaseModel):
    token: str = Field(min_length=10, max_length=64)
    beta: bool


def _waitlist_caller(request: Request) -> str:
    """Who to count a signup against. The landing page sends signups through its own server function, so the backend
    sees that function's address for every visitor. When the request carries the shared secret (LANDING_SHARED_SECRET
    on both sides), the visitor address the function reports is used. Without the secret the header is ignored, so
    nobody can pick their own bucket."""
    secret = os.environ.get("LANDING_SHARED_SECRET", "")
    given = request.headers.get("x-landing-key", "")
    visitor = request.headers.get("x-visitor-ip", "").strip()[:64]
    if secret and visitor and hmac.compare_digest(given.encode(), secret.encode()):
        return visitor
    return rate_limit.client_ip(request)


@api_router.post("/waitlist")
async def join_waitlist(input: WaitlistJoinInput, request: Request):
    rate_limit.check(f"waitlist:ip:{_waitlist_caller(request)}", rate_limit.WAITLIST_IP)
    email = str(input.email).strip().lower()
    existing = await db.waitlist.find_one({"email": email}, {"_id": 0})
    if existing:
        return {"status": "ok", "token": None}
    token = secrets.token_urlsafe(16)
    now = datetime.now(timezone.utc).isoformat()
    await db.waitlist.insert_one({
        "id": str(uuid.uuid4()),
        "email": email,
        "beta": False,
        "source": input.source or "waitlist",
        "token_hash": auth_flow.hash_token(token),  # the token itself is only in the reply, like the other link tokens
        "created_at": now,
        "updated_at": now,
    })
    return {"status": "ok", "token": token}


@api_router.patch("/waitlist/beta")
async def set_waitlist_beta(input: WaitlistBetaInput):
    # A token is stored as a hash. Entries made before that still hold the token itself, so look for either.
    key = {"token_hash": auth_flow.hash_token(input.token)}
    entry = await db.waitlist.find_one(key, {"_id": 0})
    if not entry:
        key = {"token": input.token}
        entry = await db.waitlist.find_one(key, {"_id": 0})
    if not entry:
        raise HTTPException(status_code=404, detail="Not found")
    await db.waitlist.update_one(
        key,
        {"$set": {"beta": input.beta, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"beta": input.beta}


@app.get("/healthz")
async def healthz():
    # Used by the hosting platform to tell the server is up; no database call so it stays fast.
    return {"ok": True}


app.include_router(api_router)


def cors_origins(env=os.environ):
    """The addresses allowed to call the API from a browser. Local development may leave CORS_ORIGINS unset (any
    address). With APP_ENV=production it must name the app's address: '*' together with credentials would let any
    site make signed-in calls, so the server refuses to start instead. Spaces after commas are ignored."""
    raw = env.get('CORS_ORIGINS', '').strip()
    origins = [o.strip() for o in raw.split(',') if o.strip()] or ['*']
    if is_production(env) and '*' in origins:
        raise RuntimeError("CORS_ORIGINS must list the app's address (not *) in production")
    return origins


MAX_BODY_BYTES = 2 * 1024 * 1024  # most requests are small JSON
MAX_MEDIA_BODY_BYTES = 14 * 1024 * 1024  # a 10 MB photo, as a file or as base64 text, plus its wrapping
_MEDIA_PATH_HINTS = ("/upload", "/photo", "/photos", "/identify", "/scan-room", "/diagnose", "/validate-photo")


class BodySizeLimit:
    """Refuse a request whose declared size is more than any screen sends, before its body is read into memory.
    Photo routes get photo room; everything else gets a small limit. A request that doesn't declare its size is not
    caught here (the proxy in front is the place for that)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            raw = dict(scope.get("headers") or []).get(b"content-length")
            try:
                size = int(raw) if raw is not None else 0
            except ValueError:
                size = 0
            path = scope.get("path", "")
            limit = MAX_MEDIA_BODY_BYTES if any(h in path for h in _MEDIA_PATH_HINTS) else MAX_BODY_BYTES
            if size > limit:
                await JSONResponse({"detail": "That request is too large."}, status_code=413)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(BodySizeLimit)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)
