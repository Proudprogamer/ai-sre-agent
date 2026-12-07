import argparse

from aisre.api import create_app, raise_incident

p = argparse.ArgumentParser(prog="aisre.api")
sub = p.add_subparsers(dest="cmd", required=True)
r = sub.add_parser("raise")
r.add_argument("symptom")
r.add_argument("--service")
r.add_argument("--detected-at")
s = sub.add_parser("serve")
s.add_argument("--port", type=int, default=8000)
a = p.parse_args()
if a.cmd == "raise":
    print(raise_incident(a.symptom, a.service, a.detected_at))
else:
    create_app().run(port=a.port)
