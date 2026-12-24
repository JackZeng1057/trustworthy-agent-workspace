#!/bin/sh
# Try a portable TAW zip like a new user on macOS or Linux (the Windows twin is
# portable_smoke.ps1): unzip it in an empty folder, with an empty home, then check the
# version, the environment check, the heavy parts, HTTPS, the web page and one task run
# end to end against a model that cannot be reached. No API key, no cost.
#
#   sh scripts/portable_smoke.sh build/portable/taw-0.2.0-linux-x64.zip
set -eu

zip=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
here=$(mktemp -d)
cd "$here"
unzip -q "$zip"
mkdir home proj
export HOME="$here/home"
taw="$here/taw/taw"
python="$here/taw/python/bin/python3"
cd proj
printf 'apples 3\npears 5\n' > stock.txt

step() { printf '\n== %s\n' "$1"; }
fail() { printf 'FAILED: %s\n' "$1"; exit 1; }

step "version"
"$taw" version | tee version.txt
grep -q "^taw " version.txt || fail "taw version"

step "environment check"
"$taw" doctor | head -4

step "heavy parts and HTTPS"
"$python" -I -c "import faiss, numpy, fastapi, prompt_toolkit; print('imports: ok')"
"$python" -I -c "import mcp; print('mcp: ok')" || echo "mcp: not in this build"
"$python" -I -c "
import httpx
code = httpx.get('https://pypi.org/simple/taw/', timeout=30).status_code
print('https:', code)
assert code in (200, 404), code
"

export TAW_PROVIDER_BASE_URL=http://127.0.0.1:9/v1 TAW_API_KEY=placeholder TAW_MODEL=placeholder
export TAW_API_PORT=8765

step "web page"
"$taw" serve > serve.log 2>&1 &
server=$!
code=000
for _ in $(seq 1 120); do
  code=$(curl -s --noproxy '*' -o page.html -w '%{http_code}' http://127.0.0.1:8765/ || true)
  [ "$code" = 200 ] && break
  sleep 1
done
kill "$server" 2>/dev/null || true
echo "HTTP $code"
[ "$code" = 200 ] || { cat serve.log; fail "web page"; }
grep -q "<title>TAW" page.html || fail "web page title"

step "one task, model unreachable (about a minute of retries)"
if "$taw" -p "How many fruits are in stock.txt?" > task.txt 2>&1; then
  cat task.txt; fail "the task should fail without a model"
fi
cat task.txt
if grep -q "Traceback" task.txt; then fail "a crash instead of a clear error"; fi
grep -q "Provider error" task.txt || fail "no provider error"

printf '\nall checks passed\n'
