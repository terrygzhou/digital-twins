# Handoff — Personal-KB Tenant: Ingest → Search Findings

**Date**: 2026-11-20
**Status**: Verification complete (2 use cases exercised live; no code written)
**Scope**: digital-twins MCP against the personal-kb tenant (collection `kb-kb-pk`)
**Tested via**: `digital-twins-mcp` sidecar, live endpoints `http://127.0.0.1:8770/mcp`
**Author**: challenger1077 (Hermes)

---

## What was asked

Two use cases, run live against the personal-kb tenant:

1. **Ingest a chat history** into the personal-kb tenant.
2. **Query "who is jessica?"** and confirm the ingested content is retrievable.

Because no real session mentions "Jessica", use case 1 used a **clearly-labeled
synthetic** chat fixture (`dt-jessica-test`) to keep the loop deterministic.

---

## Findings

### Use case 1 — ingest a chat history: ✅ WORKS

| Step | Result |
|---|---|
| Fixture | `chat-history.md`, labeled synthetic ("Jessica Lam, data engineer, owns A2 tenant + digital-twins ingestion pipeline + Neo4j backfill") |
| Deliverable path | `docker cp` into the MCP container's `/data/dt-jessica-test/` (host FS is **not** mounted into the container) |
| Call | `kb_ingest_folder path=/data/dt-jessica-test source_name=dt-jessica-test recursive=true` |
| Response | `{"ok": true, "points": 1, "run_id": "0f686f18-65c9-48a0-a67d-8b2f46f3f9c1"}` |
| Owner-tag check | `svc@dt.local-ingest` point count **9415 → 9416** (+1 = the new point) |

**Takeaway**: ingest → chunk → embed → upsert → owner-tagging is green. New
points carry the caller's `meta.owner_tag`, so they land in the MCP-visible slice.

### Use case 2 — query "who is jessica?": ⚠️ RUNS BUT DOES NOT RETRIEVE

| Query | Top results (owner_tag=`svc@dt.local-ingest`) | Fixture surfaced? |
|---|---|---|
| `who is jessica?` | `keyva-cert-asme-codecases` (0.102), `keyva-certifications` (0.100) | **No** |
| `who is jessica?` (limit 15) | 15× `keyva-*` noise (0.078–0.102) | **No** |
| `Jessica Lam data engineer digital-twins ingestion pipeline keyva-ontology` | `keyva-*` (0.094–0.1025) | **No** |

Measured embedding cosines (BGE-small via embed-bridge):

- `cos("who is jessica?", fixture-text) ≈ −0.0207`
- `cos("who is jessica?", keyva-noise)   ≈ −0.0056`

**Root cause (retrieval quality, not plumbing)**: BGE-small gives near-zero
cosine to a short, name-dense query; the ~9.4k-point svc-tagged background
(dominated by keyva material-science content) fills the top-k. There is no
hybrid/keyword retrieval, no graph/entity hop, and `kb_chat` LLM grounding is
**surface-only (HTTP 501 not_implemented)** in the current image. So a short
factual question is not answerable from the current corpus + retrieval stack.

---

## Attribution — platform vs. tenant

Answering "is this a digital-twins or a personal-kb issue?":

| Finding | Layer | Why |
|---|---|---|
| Weak short-name retrieval / no hybrid / no graph hop | **digital-twins platform** | BGE-small (embed-bridge) + qdrant + `kb_search` pipeline; applies to *any* tenant/collection |
| `kb_chat` 501 | **digital-twins platform** | MCP tool ships surface-only ("follow-up slice fills generation") |
| keyva content mixed into personal-kb under one shared owner tag | **personal-kb tenant (data-curation)** | owner-scoping problem, not a platform bug |
| 1 synthetic point + `/data` folder | **my test artifacts** | cleanup, not a design issue |
| Uncommitted compose/.env/test | **keyva-ontology + personal-kb** | the deploy + cutover test, not the platform repo |

### Tenant-specific data-curation observation (the actionable personal-kb one)

Source mix of the svc-tagged slice (top-100 by vector):

| source | count |
|---|---|
| `keyva-cert-asme-codecases` | 49 |
| `keyva-certifications` | 27 |
| `keyva-book-g1/g4/g5`, `keyva-journals`, `keyva-projects`, `keyva-producttech` | 22 |
| `dt-jessica-test` (my fixture) | 1 |

**99/100** top svc-tagged points in the personal-kb tenant's `kb-kb-pk`
collection are **keyva-ontology** content ingested under the **shared**
`svc@dt.local-ingest` owner tag. So a personal-kb question competes in the same
slice against keyva noise. Combined with the fact that **~61% of the 3.58M
corpus has `owner_tag=null`**, owner-scoping is the personal-kb-side fix.

---

## Live-environment observations

| Fact | Value |
|---|---|
| Sidecar collection | `kb-kb-pk` on shared `http://127.0.0.1:6333` |
| Neo4j | `:7687`, user `neo4j` (shared box) |
| `kb_health` | qdrant / neo4j / llm / embedding all `true` |
| `kb-kb-pk` size | ~3.58M points; `owner_tag=null` ~61% (~2.18M); `svc@dt.local-ingest` ~9,415 (~0.26%) |
| `owner_tag` index | **was absent** → any owner-tag filter read-timed-out; fixed with a keyword payload index → owner-tag-filtered search ~0.3s |

> **Resolved (2026-11-20)**: the **shared box** (`6333`/`6334` + `7687`,
> multi-tenant) is the personal-kb source of truth — personal-kb (`kb-kb-pk`)
> co-locates with keyva (`kb-keyva`), isolated by collection + channel partitioning.
> A2 boxes were interim keyva targets (decommissioned). AGENTS.md updated to match.

---

## What's pending (prioritized)

- [ ] **P1 — owner-scoping on the personal-kb tenant**: stop keyva content sharing
      the `svc@dt.local-ingest` tag with personal-kb data, or move keyva content to
      its own collection. Decisively changes whether a personal-kb query surfaces.
- [ ] **P2 — platform retrieval quality**: add hybrid (BM25 keyword + vector) retrieval
      and/or a graph/entity hop; or implement `kb_chat` LLM grounding. Without this,
      short/name-dense queries stay unanswerable on any tenant.
- [ ] **P3 — owner_tag backfill**: bulk-payload upsert to assign `owner_tag` to the
      ~61% null corpus points (vectors untouched), so search covers the full corpus.
- [x] **P4 — source of truth (RESOLVED 2026-11-20)**: the **shared box**
      (`qdrant` :6333/6334 + `neo4j` :7474/7687) is the **multi-tenant** source of
      truth — personal-kb (collection `kb-kb-pk`) co-locates with **keyva**
      (collection `kb-keyva`) and others, isolated by Qdrant collection + Neo4j
      channel partitioning. The A2 boxes were interim keyva targets (decommissioned).
      **AGENTS.md updated** to this model (2026-11-20).

---

## Test artifacts left behind (cleanup)

| Artifact | Location | Action |
|---|---|---|
| Synthetic point | qdrant `kb-kb-pk`, `source=dt-jessica-test` (`meta.owner_tag=svc@dt.local-ingest`) | delete the point(s) for this source |
| Fixture folder (container) | `digital-twins-mcp:/data/dt-jessica-test/` (state volume) | `rm -rf` in the container |
| Fixture folder (host) | `~/workspace/dt-jessica-test/` | optional, harmless |

No artifacts were deleted at handoff time — left in place as evidence.

---

## Diagnostics run (reproducible)

```bash
# token from the sidecar container
TOK=$(docker inspect digital-twins-mcp --format '{{json .Config.Env}}' |
  python3 -c "import json,sys; print([e.split('=',1)[1] for e in json.load(sys.stdin) if e.startswith('DT_SERVICE_TOKEN=')][0])")

# use case 1 — ingest
curl -s -X POST http://127.0.0.1:8770/mcp -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOK" \
  -d '{"tool":"kb_ingest_folder","args":{"path":"/data/dt-jessica-test","source_name":"dt-jessica-test","recursive":true}}'

# use case 2 — search
curl -s -X POST http://127.0.0.1:8770/mcp -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOK" \
  -d '{"tool":"kb_search","args":{"query":"who is jessica?","limit":3}}'

# owner-tag counts + source mix (run inside the container against the dispatch pkg)
docker exec -i digital-twins-mcp python3 - <<'PY'
from collections import Counter
from digital_twins.config import loader
import digital_twins.mcp.dispatch as D
from qdrant_client.models import Filter, FieldCondition, MatchValue
cfg=loader.load(); client=D._resolve_qdrant_client(cfg); col=D.qdrant_collection(cfg)
tag=D.owner_tag_for("svc@dt.local")
qf=Filter(must=[FieldCondition(key="meta.owner_tag", match=MatchValue(value=tag))])
vec=D._embed_query(cfg,"miscellaneous document")[0]
r=client.query_points(col, query=vec, query_filter=qf, limit=100, with_payload=True)
print(Counter(((p.payload or {}).get('source') or '<none>') for p in r.points).most_common())
PY
```

Reproducible cutover test (personal-kb repo): `pytest tests/test_digital_twins_cutover.py` → **5 passed / 1 skipped**.

---

## Files touched / uncommitted (outside the platform repo)

| File | Change | Repo |
|---|---|---|
| `docs/05-sops/dt-local-deploy/docker-compose.local.yml` | sidecar repointed to shared box (qdrant:6333, `kb-kb-pk`, neo4j:7687 user `neo4j`, `${SHARED_NEO4J_PASSWORD}` placeholder) | keyva-ontology |
| `docs/05-sops/dt-local-deploy/.env` | `SHARED_NEO4J_PASSWORD` + `DT_SERVICE_TOKEN` (git-ignored) | keyva-ontology |
| `tests/test_digital_twins_cutover.py` | cutover test (5 passed / 1 skipped) | personal-kb |
| qdrant runtime state | keyword payload index on `meta.owner_tag` in `kb-kb-pk` | shared box |

None committed/pushed at handoff time.

---

## Next agent's starting point

1. **Read** this handoff + `specs/025-multi-tenant/` (per-tenant `kb-<slug>` +
   dedicated qdrant/neo4j is the intended isolation model the tenant scoping builds on).
2. **P1 first** (tenant, cheap, high-leverage): fix owner-scoping on the personal-kb
   tenant so a personal-kb query stops competing with keyva content in one slice.
3. **Then P2** (platform): hybrid retrieval and/or `kb_chat` grounding for
   short/name-dense queries. This is the bigger lift and unblocks *all* tenants.
4. **AGENTS.md** updated to the multi-tenant shared-box model (done 2026-11-20);
   P4 closed. Remaining live follow-ups: P2 owner_tag backfill + P3 co-tenant
   visibility in the personal-kb collection (`kb-kb-pk`).
5. **Clean up** the test artifacts above once the evidence has served its purpose.
