"""OpenAPI contract regenerate / drift check.

Canonical contract: backend/contracts/openapi.json. Route/schema
badle to yahi chalao, warna contract purana pad jayega:

    python scripts/export_openapi.py           # regenerate
    python scripts/export_openapi.py --check   # drift ho to exit 1

AI_RUNTIME_ENABLED=true rakha hai taaki runtime routes bhi contract
me aayein (canonical roop wahi hai). Koi DB/model call nahi hota;
sirf app banta hai aur schema dump hota hai. Secret kabhi nahi
chhapta.
"""

import argparse
import json
import os
import sys

os.environ.setdefault("ENV", "test")
os.environ.setdefault("JOB_SECRET", "test-only-job-secret-at-least-32-chars")
os.environ.setdefault("AI_RUNTIME_ENABLED", "true")
for _var in list(os.environ):
    if "proxy" in _var.lower():
        del os.environ[_var]

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

CONTRACT = os.path.join(
    os.path.dirname(__file__), "..", "contracts", "openapi.json"
)


def render() -> str:
    from app.main import create_app

    schema = create_app().openapi()
    # Purana canonical roop: indent=2, bina sort (route kram waisa hi).
    return json.dumps(schema, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="contract drift ho to exit 1, file mat badlo",
    )
    args = parser.parse_args()
    rendered = render()
    path = os.path.abspath(CONTRACT)
    if args.check:
        try:
            with open(path, encoding="utf-8") as handle:
                current = handle.read()
        except OSError:
            print("openapi contract missing:", path)
            return 1
        if current != rendered:
            print(
                "openapi drift: contracts/openapi.json purana hai; "
                "python scripts/export_openapi.py chalao"
            )
            return 1
        print("openapi contract up to date")
        return 0
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(rendered)
    print("openapi contract written:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
