"""Export rule metadata from passive analysis without capturing request contents."""

import json
import time
from urllib.parse import urlsplit
from urllib.request import urlopen


def query(path):
    with urlopen(f"http://rental-zap:8090/JSON/{path}", timeout=5) as response:
        return json.load(response)


version = query("core/view/version/")["version"]
for _ in range(60):
    if int(query("pscan/view/recordsToScan/")["recordsToScan"]) == 0:
        break
    time.sleep(1)
else:
    raise RuntimeError("Passive processing did not finish")

items = query("core/view/alerts/?baseurl=http%3A%2F%2Frental-app%3A8000")["alerts"]
alerts = []
for item in items:
    if urlsplit(item["url"]).hostname == "rental-app":
        alerts.append({
            "rule": item["pluginId"],
            "name": item["alert"],
            "risk": item["risk"],
            "confidence": item["confidence"],
            "path": urlsplit(item["url"]).path,
        })
print(json.dumps({"mode": "passive", "zap_version": version, "records_remaining": 0, "alerts": alerts}, indent=2))
