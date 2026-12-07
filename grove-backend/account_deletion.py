"""Removing an account: the person's own data goes, what belongs to other people stays.

Order matters. Stored photos are removed by the caller first, then this runs, and the account row goes last. If anything
fails part-way the account still exists, so the person can sign in and ask again; every step here is safe to repeat.

Kept on purpose: the admin audit trail (who changed what is a record about the admins, not about this person) and the
security log lines, which hold only ids.
"""

# Collections where each row carries the owner's id in `user_id` and is simply theirs.
OWN_ROWS = (
    "plants", "care_logs", "rooms", "goals", "streaks", "check_ins", "user_missions", "notifications",
    "wishlist_items", "want_list", "water_rounds", "user_badges", "user_unlocks", "photo_validations",
    "portfolio_items", "experiment_events", "ai_usage", "email_tokens", "password_reset_tokens", "files",
    "swap_passes", "grove_messages", "kudos", "reactions", "comments", "grove_members",
)


async def _ids(db, collection, flt):
    return [d["id"] async for d in getattr(db, collection).find(flt) if d.get("id")]


async def _hand_over_groves(db, user_id):
    """A grove that would be left without an admin goes to its longest-standing member; one nobody is left in is removed."""
    mine = [m async for m in db.grove_members.find({"user_id": user_id})]
    for membership in mine:
        grove_id = membership["grove_id"]
        others = sorted(
            [m async for m in db.grove_members.find({"grove_id": grove_id}) if m.get("user_id") != user_id],
            key=lambda m: m.get("joined_at") or "",
        )
        if not others:
            await db.grove_messages.delete_many({"grove_id": grove_id})
            await db.grove_invites.delete_many({"grove_id": grove_id})
            await db.grove_members.delete_many({"grove_id": grove_id})
            await db.groves.delete_many({"id": grove_id})
            continue
        grove = await db.groves.find_one({"id": grove_id})
        has_other_admin = any(m.get("role") == "admin" for m in others)
        if membership.get("role") == "admin" and not has_other_admin:
            heir = others[0]
            await db.grove_members.update_one({"id": heir["id"]}, {"$set": {"role": "admin"}})
            others_admin = heir["user_id"]
        else:
            others_admin = next((m["user_id"] for m in others if m.get("role") == "admin"), others[0]["user_id"])
        if grove and grove.get("created_by") == user_id:
            await db.groves.update_one({"id": grove_id}, {"$set": {"created_by": others_admin}})


async def _remove_community_content(db, user_id):
    # Their posts, and everything others attached to those posts.
    post_ids = await _ids(db, "posts", {"user_id": user_id})
    if post_ids:
        for name in ("comments", "kudos", "reactions"):
            await getattr(db, name).delete_many({"post_id": {"$in": post_ids}})
        await db.posts.delete_many({"id": {"$in": post_ids}})
    # Their kudos and comments on other people's posts: take them off and keep the counts honest.
    async for kudo in db.kudos.find({"user_id": user_id}):
        await db.posts.update_one({"id": kudo.get("post_id")}, {"$inc": {"kudos_count": -1}})
    async for comment in db.comments.find({"user_id": user_id}):
        await db.posts.update_one({"id": comment.get("post_id")}, {"$inc": {"comment_count": -1}})


async def _remove_swaps(db, user_id):
    swap_ids = await _ids(db, "swaps", {"$or": [{"user_a": user_id}, {"user_b": user_id}]})
    if swap_ids:
        await db.swap_messages.delete_many({"swap_id": {"$in": swap_ids}})
        await db.swaps.delete_many({"id": {"$in": swap_ids}})
    await db.swap_interests.delete_many({"$or": [{"user_id": user_id}, {"owner_id": user_id}]})


async def _remove_bouquets(db, user_id):
    ids = await _ids(db, "bouquets", {"user_id": user_id})
    if ids:
        await db.bouquet_flowers.delete_many({"bouquet_id": {"$in": ids}})
        await db.bouquet_care_logs.delete_many({"bouquet_id": {"$in": ids}})
        await db.bouquets.delete_many({"id": {"$in": ids}})


async def delete_account(db, user_id: str, email: str, delete_files) -> None:
    """`delete_files` is an async callable that removes the person's stored photos; it runs first and may raise."""
    await delete_files(user_id)
    await _remove_community_content(db, user_id)
    await _hand_over_groves(db, user_id)
    await _remove_swaps(db, user_id)
    await _remove_bouquets(db, user_id)
    await db.grove_invites.delete_many({"created_by": user_id})
    await db.blocks.delete_many({"$or": [{"user_id": user_id}, {"blocked_id": user_id}]})
    await db.reports.delete_many({"$or": [{"reporter_id": user_id}, {"target_user_id": user_id}]})
    await db.notifications.delete_many({"actor_id": user_id})  # "Maya liked your post", sitting in someone else's list
    await db.plants.update_many({"propagated_from_user_id": user_id}, {"$set": {"propagated_from_user_id": None}})
    for name in OWN_ROWS:
        await getattr(db, name).delete_many({"user_id": user_id})
    if email:
        await db.waitlist.delete_many({"email": email.strip().lower()})
    await db.users.delete_one({"id": user_id})
