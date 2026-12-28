import json, subprocess, sys
from neo4j import GraphDatabase

auth = subprocess.check_output(
    ["docker", "inspect", "neo4j", "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
    text=True)
a = [l[11:] for l in auth.splitlines() if l.startswith("NEO4J_AUTH=")][0]
user, pw = a.split("/", 1)
drv = GraphDatabase.driver("bolt://localhost:7687", auth=(user, pw))
rows = []
with drv.session(database="neo4j") as s:
    for rec in s.run("MATCH (n:SourceItem) RETURN properties(n) AS p, labels(n) AS labels"):
        rows.append({"labels": rec["labels"], "properties": rec["p"]})
drv.close()
out = "/home/terry/projects/digital-twins/docker/backups/fresh-11-sourceitems.json"
with open(out, "w") as f:
    json.dump(rows, f, indent=2, default=str)
print(f"exported {len(rows)} SourceItems -> {out}")
