"""Lesson tracks and quiz resolution for Grove.

Pure functions only: no database access, so they can be unit tested.
Track names are internal labels. Users never see them.
"""
from collections import Counter
from typing import Iterable, List, Optional, Set

TRACKS = ("reset", "rebirth", "rescue", "steady_sprout", "seedling", "advanced")

# The lessons a person can start.
LIBRARY_LESSON_IDS = (
    "soil-finger-test",
    "plant-parent-reset",
    "plant-er",
    "habit-stacking",
    "light-basics",
    "window-map",
)
# Retired lessons. Their records are still read, so nook growth and badges already earned stay.
LEGACY_LESSON_IDS = ("window-blueprint",)
LESSON_IDS = LIBRARY_LESSON_IDS + LEGACY_LESSON_IDS

TRACK_LESSON = {
    "reset": "plant-parent-reset",
    "rebirth": "soil-finger-test",
    "rescue": "plant-er",
    "steady_sprout": "habit-stacking",
    "seedling": "light-basics",
    "advanced": "window-map",
}

QUIZ_OPTION_TRACK = {
    "unwell_or_guilt": "reset",
    "overwater": "rebirth",
    "gifted_no_instructions": "rescue",
    "forget": "steady_sprout",
    "design_or_no_plant": "seedling",
}

# When several answers are picked, the first track in this list wins.
TRACK_PRIORITY = ("rescue", "reset", "rebirth", "steady_sprout", "seedling")

DEFAULT_TRACK = "rebirth"
SOIL_LESSON = "soil-finger-test"
# Rebirth users already get the soil lesson first, so their second lesson is this one.
REBIRTH_SECOND_LESSON = "plant-parent-reset"
LESSON_PREFIX = "lesson:"


def resolve_primary_track(answers: Optional[Iterable[str]]) -> str:
    """Pick one track from the quiz answers. Unknown answers are ignored."""
    picked: Set[str] = set()
    for answer in answers or []:
        track = QUIZ_OPTION_TRACK.get(answer) if isinstance(answer, str) else None
        if track:
            picked.add(track)
    for track in TRACK_PRIORITY:
        if track in picked:
            return track
    return DEFAULT_TRACK


def build_lesson_queue(primary_track: Optional[str], completed: Optional[Iterable[str]]) -> List[str]:
    """Return the lessons still to do, in order.

    Lesson 1 is the primary track's lesson. Lesson 2 is the Soil Finger-Test,
    except for rebirth, whose lesson 1 already is the Soil Finger-Test.
    """
    track = primary_track if primary_track in TRACK_LESSON else DEFAULT_TRACK
    first = TRACK_LESSON[track]
    second = REBIRTH_SECOND_LESSON if first == SOIL_LESSON else SOIL_LESSON
    done = set(completed or [])
    return [lesson for lesson in (first, second) if lesson not in done]


def first_lesson(primary_track: Optional[str], completed: Optional[Iterable[str]]) -> Optional[str]:
    """The lesson the quiz picked, or None once it is done or when no track was ever saved."""
    lesson = TRACK_LESSON.get(primary_track)
    return None if lesson in set(completed or []) else lesson


def first_lesson_reason(primary_track: Optional[str], plan_answers: Optional[dict]) -> Optional[str]:
    """The answer to "What would feel like a win?" (q3), only when it points at the saved track.

    An answer that was outvoted did not pick the lesson, so it is never given as the reason.
    """
    answer = plan_answers.get("q3") if isinstance(plan_answers, dict) else None
    if primary_track and PLAN_QUESTIONS["q3"].get(answer) == primary_track:
        return answer
    return None


def with_legacy_credit(done: Iterable[str]) -> List[str]:
    """Show Part 1 of the light lessons as done for anyone who finished the retired lesson.

    This is for display and queueing only. Nothing is written, so no growth is added.
    """
    credited = list(done or [])
    if "window-blueprint" in credited and "light-basics" not in credited:
        credited.append("light-basics")
    return credited


def lesson_tutorial_id(lesson_id: str) -> str:
    """The entry stored in `tutorials_seen[]` when a lesson is completed."""
    return f"{LESSON_PREFIX}{lesson_id}"


def completed_lessons(tutorials_seen: Optional[Iterable[str]]) -> List[str]:
    """Read completed lesson ids out of `tutorials_seen[]`. Other entries are ignored."""
    out: List[str] = []
    for entry in tutorials_seen or []:
        if not isinstance(entry, str) or not entry.startswith(LESSON_PREFIX):
            continue
        lesson_id = entry[len(LESSON_PREFIX):]
        if lesson_id in LESSON_IDS and lesson_id not in out:
            out.append(lesson_id)
    return out


# ---------------------------------------------------------------------------
# First-run plan quiz: four short questions, every one skippable.
#
# Each option points at one of the tracks, or at None when it says nothing
# about where to start. The plan only ever uses lessons that already exist.
# ---------------------------------------------------------------------------
PLAN_QUESTIONS = {
    "q1": {
        "none_yet": "seedling",
        "loved_and_lost": "reset",
        "gift": "rescue",
        "few_fine": None,
        "collection": "advanced",
        "my_job": "advanced",
    },
    "q2": {
        "wonder_wrong": "reset",
        "feel_guilty": "reset",
        "water_or_sun": "rebirth",
        "check_roots": "advanced",
        "nutrients": "rescue",
        "no_plant": "seedling",
    },
    "q3": {
        "inspiration": "seedling",
        "confidence": "reset",
        "save_gift": "rescue",
        "routine": "steady_sprout",
        "advanced": "advanced",
        "skip_basics": "advanced",
    },
    "q4": {
        "blank_slate": "seedling",
        "overwhelmed": "rebirth",
        "winging_it": "steady_sprout",
        "know_basics": "advanced",
        "mechanics": "advanced",
        "botanical": "advanced",
    },
}


# When tracks tie, the first of these questions whose answer points at a tied track decides. The win the person
# asked for comes first. Every vote comes from one of these questions, so a tie is always settled.
PLAN_TIE_ORDER = ("q3", "q1", "q4", "q2")


def _usable_votes(clean: dict) -> dict:
    """Question -> track, for the answers that count. Someone with no plants has none to rescue or start over with,
    unless they also say they were given one."""
    votes = {q: PLAN_QUESTIONS[q][a] for q, a in clean.items() if PLAN_QUESTIONS[q][a]}
    if clean.get("q1") == "none_yet" or clean.get("q2") == "no_plant":
        ruled_out = {"reset"}
        if clean.get("q1") != "gift" and clean.get("q3") != "save_gift":
            ruled_out.add("rescue")
        votes = {q: t for q, t in votes.items() if t not in ruled_out}
    return votes


def resolve_plan(plan_answers: Optional[dict]) -> dict:
    """Turn the four plan answers into one track.

    `plan_answers` maps a question id ("q1".."q4") to an option id. Unknown
    questions and unknown options are ignored, and a question left out is a
    skipped question. Each answered option votes for its track; the track with
    the most votes wins and a tie is settled by PLAN_TIE_ORDER. When nothing
    votes (everything skipped, or only "a few, doing fine") the default track is used and `matched` is empty, so the plan can say so.

    Returns {"primary_track", "matched", "answers"}. `matched` lists the
    {"question", "answer"} pairs that voted for the winning track, in question
    order, so the plan text can quote exactly what the person said.
    """
    clean: dict = {}
    if isinstance(plan_answers, dict):
        for question, options in PLAN_QUESTIONS.items():
            answer = plan_answers.get(question)
            if isinstance(answer, str) and answer in options:
                clean[question] = answer
    votes = _usable_votes(clean)
    if not votes:
        return {"primary_track": DEFAULT_TRACK, "matched": [], "answers": clean}
    counts = Counter(votes.values())
    tied = {t for t, n in counts.items() if n == max(counts.values())}
    winner = next(votes[q] for q in PLAN_TIE_ORDER if votes.get(q) in tied)
    matched = [{"question": q, "answer": clean[q]} for q, t in votes.items() if t == winner]
    return {"primary_track": winner, "matched": matched, "answers": clean}
