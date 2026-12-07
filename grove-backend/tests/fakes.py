"""A small in-memory stand-in for the database, shared by the nook tests.

It supports exactly what the tests use: equality filters, `$ne`, `$in`, `$gte`,
`find().sort().limit().to_list()`, and `$set` / `$unset` / `$addToSet` / `$inc` updates, including
dotted keys such as `readiness_plant.steps.drainage` and `ai_usage.free_ids_used`.
"""


def matches(doc, flt):
    for key, value in flt.items():
        if key == "$or":
            if not any(matches(doc, sub) for sub in value):
                return False
        elif isinstance(value, dict):
            if "$ne" in value and doc.get(key) == value["$ne"]:
                return False
            if "$in" in value and doc.get(key) not in value["$in"]:
                return False
            if "$nin" in value and doc.get(key) in value["$nin"]:
                return False
            if "$gte" in value and not (doc.get(key) is not None and doc.get(key) >= value["$gte"]):
                return False
            if "$regex" in value:
                import re
                flags = re.I if "i" in value.get("$options", "") else 0
                if not isinstance(doc.get(key), str) or not re.search(value["$regex"], doc[key], flags):
                    return False
            if "$gt" in value and not (doc.get(key) is not None and doc.get(key) > value["$gt"]):
                return False
        elif doc.get(key) != value:
            return False
    return True


class Cursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def sort(self, key, direction=1):
        self.docs.sort(key=lambda d: d.get(key) or "", reverse=direction < 0)
        return self

    def skip(self, n):
        self.docs = self.docs[n:]
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    async def to_list(self, n=None):
        return self.docs if n is None else self.docs[:n]

    def __aiter__(self):
        async def gen():
            for d in self.docs:
                yield d
        return gen()


def _set_path(doc, path, value):
    parts = path.split(".")
    for part in parts[:-1]:
        doc = doc.setdefault(part, {})
    doc[parts[-1]] = value


class _Result:
    def __init__(self, n):
        self.matched_count = n
        self.modified_count = n


class _Deleted:
    def __init__(self, n):
        self.deleted_count = n


class Collection:
    def __init__(self):
        self.docs = []

    async def insert_one(self, doc):
        self.docs.append(doc)

    async def find_one(self, flt, projection=None, sort=None):
        docs = self.docs
        if sort:
            key, direction = sort[0]
            docs = sorted(docs, key=lambda d: d.get(key) or "", reverse=direction < 0)
        for doc in docs:
            if matches(doc, flt):
                return doc
        return None

    def find(self, flt=None, projection=None):
        return Cursor(d for d in self.docs if matches(d, flt or {}))

    async def update_many(self, flt, update):
        for doc in [d for d in self.docs if matches(d, flt)]:
            for key, value in update.get("$set", {}).items():
                _set_path(doc, key, value)
            for key in update.get("$unset", {}):
                doc.pop(key, None)
            for key, value in update.get("$inc", {}).items():
                doc[key] = doc.get(key, 0) + value

    async def delete_many(self, flt):
        gone = [d for d in self.docs if matches(d, flt)]
        self.docs[:] = [d for d in self.docs if not matches(d, flt)]
        return _Deleted(len(gone))

    async def delete_one(self, flt):
        doc = await self.find_one(flt)
        if doc is not None:
            self.docs.remove(doc)
        return _Deleted(0 if doc is None else 1)

    async def count_documents(self, flt):
        return sum(1 for d in self.docs if matches(d, flt))

    async def update_one(self, flt, update, upsert=False):
        doc = await self.find_one(flt)
        if doc is None and upsert:
            doc = {k: v for k, v in flt.items() if not isinstance(v, dict) and not k.startswith("$")}
            doc.update(update.get("$setOnInsert", {}))
            self.docs.append(doc)
        if doc is None:
            return _Result(0)
        for key, value in update.get("$set", {}).items():
            _set_path(doc, key, value)
        for key in update.get("$unset", {}):
            doc.pop(key, None)
        for key, value in update.get("$inc", {}).items():
            parts = key.split(".")
            target = doc
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = target.get(parts[-1], 0) + value
        for key, value in update.get("$addToSet", {}).items():
            items = doc.setdefault(key, [])
            if value not in items:
                items.append(value)
        return _Result(1)


class FakeDb:
    def __init__(self):
        for name in ("users", "plants", "care_logs", "user_missions", "user_badges", "badges", "species", "experiment_events", "ai_usage", "blocks", "reports"):
            setattr(self, name, Collection())
