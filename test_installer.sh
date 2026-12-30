#!/bin/sh
set -eu
cd "$(dirname "$0")"
sh -n dist/install.sh
tmp=$(mktemp -d)
export HOME="$tmp" SEED_RELEASE="$PWD/dist"
mkdir "$HOME/.codex" "$HOME/bin"
cat > "$HOME/bin/curl" <<'STUB'
#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do
  case "$1" in
    https://seed.fangorn.network/seed-*) file=${1##*/} ;;
    -o) shift; target=$1 ;;
  esac
  shift
done
cp "$SEED_RELEASE/$file" "$target"
if [ -n "${CORRUPT:-}" ]; then echo bad >> "$target"; fi
STUB
chmod 700 "$HOME/bin/curl"
export PATH="$HOME/bin:/usr/bin:/bin"
unset FANGORN_TOKEN CODEX_HOME CLAUDE_CONFIG_DIR
CORRUPT=1 script -qec 'cat dist/install.sh | sh' /dev/null </dev/null | grep 'failed verification'
(sleep 1; echo) | script -qec 'cat dist/install.sh | sh -s -- --token' /dev/null | grep 'Token required'
test ! -e "$HOME/.codex/hooks.json"
test ! -e "$HOME/.seed/config.json"
echo 'Installer integrity failure and empty-token cancellation passed.'
