"""Check that the apps/api wheel holds every source file and migration, unchanged."""

import sys
from pathlib import Path
from zipfile import ZipFile

API = Path(__file__).parents[1] / "apps" / "api"
PACKAGE = API / "src" / "heimdall_api"

expected = {
    f"heimdall_api/{file.relative_to(PACKAGE).as_posix()}": file
    for file in PACKAGE.rglob("*")
    if file.is_file() and "__pycache__" not in file.parts
}
migrations = sorted((API / "migrations").glob("*.sql"))
expected |= {f"heimdall_api/migrations/{file.name}": file for file in migrations}
if not migrations or "heimdall_api/pool.json" not in expected:
    sys.exit("pool.json or the migrations are missing from the source")

with ZipFile(sys.argv[1]) as wheel:
    packed = set(wheel.namelist())
    wrong = [n for n, f in expected.items() if n not in packed or wheel.read(n) != f.read_bytes()]
if wrong:
    sys.exit(f"missing from the wheel or different: {', '.join(sorted(wrong))}")
print(f"wheel holds all {len(expected)} files, including {len(migrations)} migrations")
