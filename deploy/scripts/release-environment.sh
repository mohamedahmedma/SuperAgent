#!/usr/bin/env bash
# Promote the frozen image manifest into exactly one isolated estate.
set -euo pipefail
deploy_path="${1:?deployment path required}"
image_tag="${2:?image tag required}"
image_prefix="${3:?registry prefix required}"
environment="${4:?environment required}"
[[ "$environment" =~ ^[a-z][a-z0-9-]*$ ]] || { echo 'Invalid environment name'; exit 2; }
[[ "$image_tag" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected a commit SHA'; exit 2; }
cd "$deploy_path"
[ -f "deploy/environments/$environment.env" ] || { echo "Unknown environment $environment"; exit 2; }
source deploy/scripts/load-deployment-profile.sh
[ "$DEPLOY_ENVIRONMENT" = "$environment" ] || { echo 'Environment mismatch'; exit 2; }
# Each estate lives in the one directory its profile names, so two can never share one.
[ "$deploy_path" = "$DEPLOY_DIRECTORY" ] || { echo "$environment belongs in $DEPLOY_DIRECTORY"; exit 2; }
[ -s .env ] || { echo 'Environment credentials absent'; exit 1; }
# A plain `docker compose` typed in this directory reads only .env, and without its own
# STACK_NAME it falls back to the project name `superagent`: PRODUCTION's containers. That
# is the route that took production down on 2026-09-11 (DEVOPS.md), so a dev or qc estate
# must name its own stack before anything is released into it.
if [ "$environment" != production ]; then
  declared="$(sed -n 's/^STACK_NAME=//p' .env | tail -n 1 | tr -d "\r\"' ")"
  if [ "$declared" != "$STACK_NAME" ]; then
    echo "Add STACK_NAME=$STACK_NAME to $deploy_path/.env (found '${declared:-nothing}')." >&2
    echo "Without it, docker compose in this directory manages production's containers." >&2
    exit 1
  fi
fi
candidate_tags=".candidate-image-tags-$image_tag"
[ -s "$candidate_tags" ] || { echo 'Approved release manifest absent'; exit 1; }
declare -A candidate_values=()
while IFS='=' read -r key value; do
  case "$key" in
    REGISTRY_IMAGE_PREFIX) [ "$value" = "$image_prefix" ] || exit 2 ;;
    BACKEND_IMAGE_TAG|FRONTEND_IMAGE_TAG|IDENTITY_IMAGE_TAG|RECORDS_IMAGE_TAG|SIS_IMAGE_TAG)
      [[ "$value" =~ ^[0-9a-f]{40}$ ]] || exit 2 ;;
    *) echo 'Unknown manifest setting'; exit 2 ;;
  esac
  [ -z "${candidate_values[$key]+x}" ] || { echo 'Duplicate manifest setting'; exit 2; }
  candidate_values["$key"]="$value"
done < "$candidate_tags"
[ "${#candidate_values[@]}" -eq 6 ] || { echo 'Incomplete manifest'; exit 2; }
# Infrastructure, application data and keys belong to this stack's named volumes.
compose=(docker compose --env-file .env --env-file .deployment.env
  --env-file .release-image-tags -f docker-compose.yml -f docker-compose.prod.yml)
had_previous=false
if [ -f .release-image-tags ]; then
  cp .release-image-tags .release-image-tags.previous
  had_previous=true
fi
umask 077
{
  printf 'REGISTRY_IMAGE_PREFIX=%s\n' "$image_prefix"
  for service in BACKEND FRONTEND IDENTITY RECORDS SIS; do
    printf '%s_IMAGE_TAG=%s\n' "$service" "${candidate_values[${service}_IMAGE_TAG]}"
  done
} > .release-image-tags.next
mv .release-image-tags.next .release-image-tags
apps=(backend frontend identity records sis)
current_env_hash="$(cat .env .deployment.env | sha256sum | awk '{print $1}')"
previous_env_hash=""
if [ -f .current-env-sha256 ]; then previous_env_hash="$(cat .current-env-sha256)"; fi

healthy() {
  local service container state url
  for service in "${apps[@]}"; do
    container="$("${compose[@]}" ps -q "$service")"
    [ -n "$container" ] || return 1
    state="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$container")"
    case "$state" in 'running healthy') ;; *) return 1 ;; esac
  done
  for url in $LOCAL_CHECK_URLS; do curl -fsS --max-time 5 "$url" >/dev/null || return 1; done
  curl -fsS --max-time 10 "http://127.0.0.1:$BACKEND_HOST_PORT/ready" >/dev/null || return 1
}
wait_healthy() {
  local i
  for i in $(seq 1 120); do
    if healthy; then return 0; fi
    sleep 5
  done
  return 1
}
rollback() {
  echo 'Release failed; collecting status and restoring the previous image manifest' >&2
  "${compose[@]}" ps || true
  # Application logs can contain personal information; do not copy them into public CI logs.
  if [ "$had_previous" = true ]; then
    cp .release-image-tags.previous .release-image-tags
    "${compose[@]}" up -d --no-deps --no-build --pull never "${apps[@]}" || true
    wait_healthy || true
  fi
}
pull_images() {
  # Pull only what this host lacks. The release workflow normally delivers every image
  # beforehand (from the registry, or from the runner over SSH when this host's
  # registry connection keeps dropping), so this usually finds nothing to do.
  local service key missing=()
  for service in "${apps[@]}"; do
    key="${service^^}_IMAGE_TAG"
    docker image inspect "$image_prefix/$service:${candidate_values[$key]}" >/dev/null 2>&1 \
      || missing+=("$service")
  done
  if [ "${#missing[@]}" -eq 0 ]; then
    echo 'Every release image is already on this host'
    return 0
  fi
  local images=()
  for service in "${missing[@]}"; do
    key="${service^^}_IMAGE_TAG"
    images+=("$image_prefix/$service:${candidate_values[$key]}")
  done
  bash deploy/scripts/pull-images.sh "${images[@]}"
}
attempt() {
  pull_images || return 1
  "${compose[@]}" up -d --no-build --pull missing --wait --wait-timeout 300 \
    postgres redis etcd minio standalone attu || return 1
  bash deploy/scripts/apply-env.sh --path "$deploy_path" </dev/null || return 1
  if [ "$current_env_hash" != "$previous_env_hash" ]; then
    "${compose[@]}" up -d --no-deps --no-build --pull never --force-recreate \
      backend identity records sis || return 1
  fi
  # Preserve incremental deployment: unchanged images remain running.
  "${compose[@]}" up -d --no-deps --no-build --pull never "${apps[@]}" || return 1
  wait_healthy || return 1
  local service actual key
  for service in "${apps[@]}"; do
    actual="$(docker inspect -f '{{.Config.Image}}' "$STACK_NAME-$service")" || return 1
    key="$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')_IMAGE_TAG"
    [ "$actual" = "$image_prefix/$service:${candidate_values[$key]}" ] || return 1
  done
}
if ! attempt; then rollback; exit 1; fi
# Nginx failures also fail the release, and restore the previous application images.
if ! bash deploy/scripts/configure-public-domains.sh "${5:?public IP required}" </dev/null; then
  rollback
  exit 1
fi
printf '%s\n' "$image_tag" > .current-image-tag
printf '%s\n' "$current_env_hash" > .current-env-sha256
"${compose[@]}" ps
