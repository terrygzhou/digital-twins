#!/usr/bin/env python3
"""Seed sufficient data for the multi-tenant test cases (Mike / Keyva).

Idempotent seed for both the state DB and the live stores:

  * tenants ``keyva`` (``kb-keyva``) and ``personal-kb`` (collection
    preserved from the existing tenant row — ``personal_kb`` on the live
    install, ``kb-personal-kb`` on a fresh one), install tenant untouched;
  * local accounts bound to their tenant: ``mike@keyva.example`` (reader),
    ``alice@keyva.example`` (admin), ``sam@keyva.example`` (scheduler),
    ``carol@personal-kb.example`` (reader), ``terry@personal-kb.example``
    (admin) — mirroring the Keycloak ``dt-*`` roles in idp-infra;
  * one active service token per tenant (reused on re-run, plaintext
    printed only when newly minted) and one personal token for Mike;
  * Qdrant seed points per tenant collection — deterministic point ids
    (uuid5), payloads shaped exactly like pipeline points
    (``meta.owner_tag``, ``channel`` via ``source``), embedded through
    the configured embedding endpoint when reachable, else a
    deterministic hash vector (documented fallback);
  * Neo4j ``:SourceItem`` nodes per seed item, channel ``keyva`` /
    ``personal`` (Community channel partitioning, 025 T5);
  * tenant-scoped ``highwater`` cursors + one ``audit_runs`` row per
    tenant (trigger ``seed``).

Usage (from the repo root, or inside the ``digital-twins`` container):

    python3 scripts/seed_mike_keyva.py --state-dir .kbstate --dry-run
    python3 scripts/seed_mike_keyva.py --state-dir /data   # live container

Qdrant / Neo4j come from ``KB_QDRANT__*`` / ``KB_NEO4J__*`` env vars or
the config layer; ``--skip-qdrant`` / ``--skip-neo4j`` seed the state DB
only (used by the unit test). Passwords: ``SEED_<LOCALPART>_PASSWORD``
then ``SEED_PASSWORD``, else the demo default ``SeedPass123!``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import urllib.request
import uuid

DIMENSION = 384
_SEED_NS = uuid.UUID("7d3f1a2e-5b4c-4e6a-9f01-2c8d7e5a6b3d")
DEMO_PASSWORD = "SeedPass123!"

# slug -> display name
TENANTS = {
    "keyva": "Keyva",
    "personal-kb": "Personal KB",
}

# (email, local role, tenant slug) — local roles mirror the IDP dt-* roles
ACCOUNTS = [
    ("mike@keyva.example", "reader", "keyva"),
    ("alice@keyva.example", "admin", "keyva"),
    ("sam@keyva.example", "scheduler", "keyva"),
    ("carol@personal-kb.example", "reader", "personal-kb"),
    ("terry@personal-kb.example", "admin", "personal-kb"),
]

# (tenant slug, owner email, channel, item_key, text)
SEED_ITEMS = [
    ("keyva", "mike@keyva.example", "keyva", "seed://keyva/001",
     "KEYVA-SEED-001: Mike's Keyva project alpha. Keyva tenant isolation "
     "test fixture — Keyva knowledge only, visible to Mike in the keyva realm."),
    ("keyva", "alice@keyva.example", "keyva", "seed://keyva/002",
     "KEYVA-SEED-002: Alice's Keyva admin note. Keyva tenant isolation test "
     "fixture — Keyva knowledge only, owned by the Keyva admin."),
    ("keyva", "sam@keyva.example", "keyva", "seed://keyva/003",
     "KEYVA-SEED-003: Sam's Keyva scheduler note. Keyva tenant isolation test "
     "fixture — Keyva knowledge only, owned by the Keyva scheduler."),
    ("personal-kb", "carol@personal-kb.example", "personal",
     "seed://personal-kb/001",
     "PERSONAL-SEED-001: Carol's personal-kb fixture. Personal tenant "
     "isolation test fixture — personal knowledge only, must never leak "
     "into Keyva."),
    ("personal-kb", "terry@personal-kb.example", "personal",
     "seed://personal-kb/002",
     "PERSONAL-SEED-002: Terry's personal-kb fixture. Personal tenant "
     "isolation test fixture — personal knowledge only, owned by the "
     "personal-kb admin."),
]


def _password_for(email: str) -> str:
    local = email.split("@")[0].upper().replace(".", "_").replace("-", "_")
    return (os.environ.get(f"SEED_PASSWORD_{local}")
            or os.environ.get("SEED_PASSWORD") or DEMO_PASSWORD)


def _point_id(item_key: str) -> str:
    return str(uuid.uuid5(_SEED_NS, item_key))


def _hash_vector(text: str) -> list[float]:
    """Deterministic 384-dim vector (compose reference stand-in shape)."""
    vals = []
    for i in range(DIMENSION):
        digest = hashlib.sha256(f"{i}|{text}".encode()).digest()
        vals.append(int.from_bytes(digest[:4], "big") / 4294967295.0 - 0.5)
    norm = sum(v * v for v in vals) ** 0.5 or 1.0
    return [v / norm for v in vals]


def _embed(texts: list[str], endpoint: str | None, model: str | None) -> list[list[float]]:
    """Embed via the OpenAI-compatible endpoint; hash-vector fallback."""
    if endpoint:
        try:
            req = urllib.request.Request(
                endpoint.rstrip("/") + "/embeddings",
                data=json.dumps({"model": model or "BAAI/bge-small-en-v1.5",
                                 "input": texts}).encode(),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read())
            by_index = {d["index"]: d["embedding"]
                        for d in sorted(data["data"], key=lambda d: d["index"])}
            if len(by_index) == len(texts) and all(len(v) == DIMENSION
                                                   for v in by_index.values()):
                print("seed: embedded via embedding endpoint")
                return [by_index[i] for i in range(len(texts))]
        except Exception as exc:  # endpoint down / wrong shape: fall through
            print(f"seed: embedding endpoint unavailable ({exc}); hash vectors")
    return [_hash_vector(t) for t in texts]


def _cfg_get(cfg, dotted, default=None):
    try:
        from digital_twins.config.schema import get
        val = get(cfg, dotted)
        return val if val not in (None, "") else default
    except Exception:
        return default


def _ensure_tenant(conn, slug: str, qdrant_client) -> int:
    row = conn.execute("SELECT id, qdrant_collection FROM tenants "
                       "WHERE slug=?", (slug,)).fetchone()
    if row:
        print(f"seed: tenant {slug} exists (id={row[0]}, "
              f"collection={row[1]!r}) — preserved")
        return row[0]
    from digital_twins.tenant_service import provision_tenant
    tid = provision_tenant(conn, slug, name=TENANTS[slug],
                           dimension=DIMENSION, qdrant_client=qdrant_client)
    print(f"seed: provisioned tenant {slug} (id={tid})")
    return tid


def _ensure_account(conn, email: str, role: str, tenant_id: int) -> None:
    from digital_twins import accounts as acct
    existing = conn.execute("SELECT role, tenant_id FROM accounts "
                            "WHERE email=?", (email,)).fetchone()
    if existing:
        if existing != (role, tenant_id):
            conn.execute("UPDATE accounts SET role=?, tenant_id=? "
                         "WHERE email=?", (role, tenant_id, email))
            conn.commit()
            print(f"seed: account {email} -> role={role} tenant_id={tenant_id}")
        else:
            print(f"seed: account {email} already role={role} "
                  f"tenant_id={tenant_id}")
        return
    acct.create_account(conn, email, _password_for(email), role=role)
    # create_account() has no tenant_id knob (defaults to install, id 1);
    # bind the account to its tenant explicitly.
    conn.execute("UPDATE accounts SET tenant_id=? WHERE email=?",
                 (tenant_id, email))
    conn.commit()
    print(f"seed: account {email} created role={role} tenant_id={tenant_id}")


def _ensure_service_token(conn, slug: str, tenant_id: int) -> None:
    from digital_twins.tenant_service import issue_service_token, \
        list_service_tokens
    if any(not t["revoked"] for t in list_service_tokens(conn, tenant_id)):
        print(f"seed: {slug} already has an active service token (reused)")
        return
    print(f"seed: {slug} service token (shown once): "
          f"{issue_service_token(conn, tenant_id)}")


def _ensure_personal_token(conn, email: str) -> None:
    from digital_twins import auth
    if any(not t.get("revoked", False) for t in auth.list_personal_tokens(conn, email)):
        print(f"seed: {email} already has an active personal token (reused)")
        return
    print(f"seed: {email} personal token (shown once): "
          f"{auth.create_personal_token(conn, email)[1]}")


def _seed_qdrant(client, tenant_id: int, collection: str,
                 items: list[tuple], endpoint, model) -> None:
    from qdrant_client.models import Distance, PointStruct, VectorParams
    if not client.collection_exists(collection):
        client.create_collection(
            collection,
            vectors_config=VectorParams(size=DIMENSION,
                                        distance=Distance.COSINE))
        print(f"seed: created collection {collection!r} (384-dim, Cosine)")
    vectors = _embed([it[4] for it in items], endpoint, model)
    points = []
    for (_, owner, channel, item_key, text), vector in zip(items, vectors):
        points.append(PointStruct(
            id=_point_id(item_key), vector=vector,
            payload={
                "source": channel, "source_url": item_key,
                "item_key": item_key, "chunk_index": 0,
                "chunk_hash": hashlib.sha256(text.encode()).hexdigest(),
                "text": text, "full_content": text,
                "meta": {"owner": owner, "owner_tag": f"{owner}-ingest"},
                "seed": True,
            }))
    client.upsert(collection, points=points, wait=True)
    print(f"seed: upserted {len(points)} points into {collection!r}")


def _seed_neo4j(driver, items: list[tuple]) -> None:
    with driver.session() as session:
        for _, _, channel, item_key, text in items:
            session.run(
                "MERGE (si:SourceItem {item_id: $id}) "
                "SET si.channel = $ch, si.content_hash = $h",
                id=item_key, ch=channel,
                h=hashlib.sha256(text.encode()).hexdigest())
    print(f"seed: upserted {len(items)} SourceItem nodes in Neo4j")


def _seed_state(conn, tenant_ids: dict[str, int]) -> None:
    from digital_twins.state import models
    for slug, tenant_id in tenant_ids.items():
        items = [it for it in SEED_ITEMS if it[0] == slug]
        for _, _, _, item_key, _ in items:
            models.upsert_highwater(conn, "seed", item_key, "seed-1",
                                    tenant_id=tenant_id)
        run_id = f"seed-mike-keyva-{slug}"
        try:
            models.start_audit_run(conn, run_id, trigger="seed",
                                   scheduled_by="seed-mike-keyva",
                                   tenant_id=tenant_id)
            models.finish_audit_run(conn, run_id, "ok",
                                    {"seed": len(items)})
        except sqlite3.IntegrityError:
            print(f"seed: audit run {run_id} already present (kept)")
        print(f"seed: state for {slug}: {len(items)} highwater rows, "
              f"audit run {run_id} (tenant_id={tenant_id})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state-dir", default=os.environ.get("KB_STATE_DIR",
                                                         ".kbstate"))
    ap.add_argument("--qdrant-url", default=None)
    ap.add_argument("--qdrant-api-key", default=None)
    ap.add_argument("--neo4j-url", default=None)
    ap.add_argument("--neo4j-user", default=None)
    ap.add_argument("--neo4j-password", default=None)
    ap.add_argument("--skip-qdrant", action="store_true")
    ap.add_argument("--skip-neo4j", action="store_true")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the plan only; touch nothing")
    args = ap.parse_args(argv)

    if args.dry_run:
        print(f"seed: dry-run — state-dir={args.state_dir}")
        for slug in TENANTS:
            print(f"seed: tenant {slug} ({TENANTS[slug]})")
        for email, role, slug in ACCOUNTS:
            print(f"seed: account {email} role={role} tenant={slug}")
        for slug, owner, channel, item_key, _ in SEED_ITEMS:
            print(f"seed: point {item_key} -> {slug} channel={channel} "
                  f"owner={owner}")
        return 0

    from digital_twins.state.db import connect
    conn = connect(args.state_dir)  # migrates on open

    cfg = None
    try:
        from digital_twins.config.loader import load
        cfg = load()
    except Exception:
        pass  # explicit flags / env still apply

    qdrant_client = None
    if not args.skip_qdrant:
        url = args.qdrant_url or _cfg_get(cfg, "qdrant.url") \
            or os.environ.get("KB_QDRANT__URL")
        if not url:
            print("seed: no qdrant url (KB_QDRANT__URL / config) — skipping")
        else:
            from qdrant_client import QdrantClient
            qdrant_client = QdrantClient(
                url=url,
                api_key=args.qdrant_api_key or _cfg_get(cfg, "qdrant.api_key")
                or os.environ.get("KB_QDRANT__API_KEY") or None)
            print(f"seed: Qdrant at {url}")

    driver = None
    if not args.skip_neo4j:
        url = args.neo4j_url or _cfg_get(cfg, "neo4j.url") \
            or os.environ.get("KB_NEO4J__URL")
        user = args.neo4j_user or _cfg_get(cfg, "neo4j.user") \
            or os.environ.get("KB_NEO4J__USER") or "neo4j"
        password = args.neo4j_password or _cfg_get(cfg, "neo4j.password") \
            or os.environ.get("KB_NEO4J__PASSWORD")
        if url and password:
            from neo4j import GraphDatabase
            driver = GraphDatabase.driver(url, auth=(user, password))
            driver.verify_connectivity()
            print(f"seed: Neo4j at {url}")
        else:
            print("seed: no neo4j url/password — skipping")

    tenant_ids: dict[str, int] = {}
    for slug in TENANTS:
        tenant_ids[slug] = _ensure_tenant(conn, slug, qdrant_client)
    for email, role, slug in ACCOUNTS:
        _ensure_account(conn, email, role, tenant_ids[slug])
    for slug, tenant_id in tenant_ids.items():
        _ensure_service_token(conn, slug, tenant_id)
    _ensure_personal_token(conn, "mike@keyva.example")

    if qdrant_client is not None:
        for slug, tenant_id in tenant_ids.items():
            collection = conn.execute(
                "SELECT qdrant_collection FROM tenants WHERE id=?",
                (tenant_id,)).fetchone()[0]
            _seed_qdrant(qdrant_client, tenant_id, collection,
                         [it for it in SEED_ITEMS if it[0] == slug],
                         _cfg_get(cfg, "embedding.endpoint")
                         or os.environ.get("KB_EMBEDDING__ENDPOINT"),
                         _cfg_get(cfg, "embedding.model")
                         or os.environ.get("KB_EMBEDDING__MODEL"))
    if driver is not None:
        _seed_neo4j(driver, SEED_ITEMS)
        driver.close()
    _seed_state(conn, tenant_ids)
    conn.close()
    print("seed: done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
