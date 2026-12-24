#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/load-deployment-profile.sh"
check() {
  local url="$1" expected="$2" code
  code="$(curl -sS -o /dev/null -w '%{http_code}' --retry 5 --retry-delay 5 \
    --retry-all-errors --max-time 20 "$url")" || return 1
  [ "$code" = "$expected" ] || { echo "$url returned $code, expected $expected" >&2; return 1; }
  printf 'OK %s -> %s\n' "$url" "$code"
}
for url in $PUBLIC_CHECK_URLS; do check "$url" 200; done
if [ "$DEPLOY_ENVIRONMENT" = production ]; then
  for host in "$SUPERAGENT_DOMAIN" "$SIS_DOMAIN"; do
    for path in docs redoc openapi.json; do check "https://$host/$path" 404; done
  done
else
  # Proves the answer came from this estate's own vhost, which asks search engines to stay
  # away; a catch-all server would answer 200 just as well.
  for host in "$SUPERAGENT_DOMAIN" "$SIS_DOMAIN"; do
    headers="$(curl -sS -o /dev/null -D - --retry 5 --retry-delay 5 --retry-all-errors \
      --max-time 20 "https://$host/")" || { echo "https://$host/ did not answer" >&2; exit 1; }
    grep -qi '^x-robots-tag: *noindex' <<< "$headers" \
      || { echo "https://$host/ is not served by its own vhost (no X-Robots-Tag)" >&2; exit 1; }
    printf 'OK https://%s/ is marked noindex\n' "$host"
  done
  # Every estate mints tokens with the same issuer and audience, so one signed with
  # production's key is a production token, whichever estate issued it. Shared on purpose
  # for now, so this warns; it fails only an estate that publishes no key.
  python3 "$(dirname "${BASH_SOURCE[0]}")/check-signing-key.py" --environment "$DEPLOY_ENVIRONMENT"
fi
