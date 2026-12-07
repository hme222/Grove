"""Blocking and reporting: the rules for people who see each other's content.

Blocking is two-way. When either of two people blocks the other, each is hidden from the other everywhere (posts,
comments, group chat, member lists, swaps, notifications). Nothing tells the blocked person, their content just stops
appearing. Reports go to a queue an admin works through; every decision is recorded.
"""

REPORT_REASONS = ("spam", "harassment", "inappropriate", "unsafe", "impersonation", "other")
REPORT_TARGETS = ("post", "comment", "grove_message", "swap_message", "user")
RESOLVE_ACTIONS = ("dismiss", "remove_content", "suspend_user")


async def hidden_user_ids(db, me: str) -> set:
    """Everyone `me` has blocked, plus everyone who has blocked `me`."""
    hidden = set()
    async for b in db.blocks.find({"user_id": me}):
        hidden.add(b["blocked_id"])
    async for b in db.blocks.find({"blocked_id": me}):
        hidden.add(b["user_id"])
    return hidden
