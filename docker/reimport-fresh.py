import json, subprocess
from neo4j import GraphDatabase

auth = subprocess.check_output(
    ["docker", "inspect", "neo4j", "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
    text=True)
a = [l[11:] for l in auth.splitlines() if l.startswith("NEO4J_AUTH=")][0]
user, pw = a.split("/", 1)
rows = json.load(open("/home/terry/projects/digital-twins/docker/backups/fresh-11-sourceitems.json"))
drv = GraphDatabase.driver("bolt://localhost:7687", auth=(user, pw))
n = 0
with drv.session(database="neo4j") as s:
    for r in rows:
        s.run("MERGE (si:SourceItem {item_id: $id}) SET si += $props",
              id=r["properties"]["item_id"], props=r["properties"])
        n += 1
drv.close()
print(f"reimported {n} fresh SourceItems")
