#!/bin/sh
set -eu
cd "$(dirname "$0")"
[ "$(uname -s)-$(uname -m)" = Linux-x86_64 ]
build=$(mktemp -d)
uv run --no-project --python 3.13 --with pyinstaller==6.22.3 pyinstaller --log-level WARN --clean --onefile --add-data "$PWD/skills/seed/SKILL.md:skills/seed" --distpath "$build" --workpath "$build/work" --specpath "$build" seed.py
hash=$(sha256sum <"$build/seed")
hash=${hash%% *}
mkdir -p dist
mv "$build/seed" "dist/seed-$hash"
sed "s/@SHA256@/$hash/g" install.sh.in > dist/install.sh
cp seed.py index.html _headers dist/
printf '%s\n' "Built dist/seed-$hash"
