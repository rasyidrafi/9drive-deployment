#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077

say() { printf '9drive-release: %s\n' "$*" >&2; }
die() { say "$*"; exit 1; }
usage() {
  printf '%s\n' 'Usage: ops/release/deploy.sh --project NAME --state-dir DIR [--env-file FILE]' \
    '                             [--expected-sha SHA] [--external-env] [--confirm-external-ready]'
}

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
project= state_dir= expected_sha= env_file="$root/.env" external_env=0 external_ready=0
while (( $# )); do
  case $1 in
    --project|--state-dir|--env-file|--expected-sha)
      (( $# >= 2 )) && [[ -n $2 && $2 != --* ]] || die "missing argument to $1"
      case $1 in
        --project) project=$2 ;;
        --state-dir) state_dir=$2 ;;
        --env-file) env_file=$2 ;;
        --expected-sha) expected_sha=$2 ;;
      esac
      shift 2 ;;
    --external-env) external_env=1; shift ;;
    --confirm-external-ready) external_ready=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done

[[ $project =~ ^[a-z0-9][a-z0-9_-]{0,62}$ ]] || die 'set --project to the existing Compose project name'
[[ -n $state_dir && -d $state_dir && ! -L $state_dir && -O $state_dir && -w $state_dir ]] ||
  die 'set --state-dir to an existing private, writable directory owned by this user'
[[ $(stat -c '%a' -- "$state_dir") == 700 ]] || die 'state directory must have mode 0700'
state_dir=$(realpath -e -- "$state_dir")
[[ $state_dir != "$root" && $state_dir != "$root/"* ]] || die 'state directory must be outside the checkout'
[[ -f $env_file && ! -L $env_file && -O $env_file && -r $env_file ]] ||
  die 'env file must be a readable, non-symlink regular file owned by this user'
case $(stat -c '%a' -- "$env_file") in
  400|600) ;;
  *) die 'env file must have mode 0400 or 0600' ;;
esac
env_file=$(realpath -e -- "$env_file")
if (( external_env )); then
  [[ $env_file != "$root" && $env_file != "$root/"* ]] || die 'runner env file must be outside the checkout'
  if [[ -n ${RUNNER_WORKSPACE:-} ]]; then
    runner_workspace=$(realpath -e -- "$RUNNER_WORKSPACE")
    for path in "$env_file" "$state_dir"; do
      [[ $path != "$runner_workspace" && $path != "$runner_workspace/"* ]] ||
        die 'runner configuration and state must be outside the runner workspace'
    done
  fi
fi

# Every invocation for this Docker host/project must use the same state directory.
# Never unlink the lock file; another process may already hold an open descriptor.
exec {lock_fd}>>"$state_dir/$project.lock"
flock -n "$lock_fd" || die 'another release already holds this project lock'
pending="$state_dir/$project.pending"
[[ ! -e $pending && ! -L $pending ]] || die 'an interrupted release requires operator recovery before retrying'

g() { env -i PATH="$PATH" GIT_OPTIONAL_LOCKS=0 git "$@"; }
head=$(g -C "$root" rev-parse --verify HEAD) || die 'cannot identify deployment commit'
[[ -z $expected_sha || $head == "$expected_sha" ]] || die 'checkout is not the requested deployment commit'
g -C "$root" diff --quiet --ignore-submodules=all HEAD -- || die 'deployment checkout has tracked changes'
read -r mode kind pin path <<< "$(g -C "$root" ls-tree HEAD -- 9drive)"
[[ $mode == 160000 && $kind == commit && $path == 9drive ]] || die 'deployment commit does not pin a 9drive gitlink'
[[ $(g -C "$root/9drive" rev-parse --show-toplevel) == "$root/9drive" &&
   $(g -C "$root/9drive" rev-parse --verify HEAD) == "$pin" ]] || die '9drive checkout does not match the pinned gitlink'
app_status=$(g -C "$root/9drive" status --porcelain=v1 --ignore-submodules=none --untracked-files=all --ignored=matching) ||
  die 'cannot inspect the pinned build contexts'
[[ -z $app_status ]] || die '9drive must be pristine, including ignored and untracked files'
nested=$(g -C "$root/9drive" submodule status --recursive) || die 'cannot inspect nested submodules'
[[ -z $nested ]] || die 'nested 9drive submodules are not supported by the release checks'

work=$(mktemp -d -- "$state_dir/$project.XXXXXXXXXX")
mkdir -- "$work/docker"
# Use the local daemon and a fresh client config, with no inherited Compose,
# registry, buildx or app interpolation environment. Do not print Compose output.
d() {
  env -i PATH="$PATH" HOME="$work" DOCKER_CONFIG="$work/docker" COMPOSE_REMOVE_ORPHANS=false \
    COMPOSE_IGNORE_ORPHANS=true COMPOSE_BAKE=false timeout --kill-after=15s "$1" \
    docker --host unix:///var/run/docker.sock "${@:2}"
}
c() {
  local limit=$1 override=$2
  shift 2
  local -a args=(--project-directory "$root" --project-name "$project" --env-file "$env_file" -f "$root/docker-compose.yml")
  [[ -z $override ]] || args+=(-f "$override")
  d "$limit" compose "${args[@]}" "$@"
}
container() {
  local id
  id=$(c 30s '' ps --all --quiet "$1" 2>/dev/null) || return 1
  [[ $id =~ ^[a-f0-9]{12,64}$ ]] || return 1
  printf '%s\n' "$id"
}
running_image() {
  local id image
  id=$(container "$1") || return 1
  image=$(d 30s inspect --type container --format '{{if .State.Running}}{{.Image}}{{end}}' "$id" 2>/dev/null) || return 1
  [[ $image =~ ^sha256:[a-f0-9]{64}$ ]] || return 1
  printf '%s\n' "$image"
}
mysql_healthy() {
  local id health
  id=$(container mysql) && [[ $id == "$mysql_id" ]] || return 1
  health=$(d 30s inspect --type container --format '{{if .State.Running}}{{.State.Health.Status}}{{end}}' "$id" 2>/dev/null) || return 1
  [[ $health == healthy ]]
}
loopback_port() {
  local actual
  actual=$(c 30s '' port "$1" "$2" 2>/dev/null) || return 1
  [[ $actual == "127.0.0.1:$3" ]]
}
http_status() {
  env -i PATH="$PATH" curl --disable --noproxy '*' --proto '=http' --silent \
    --connect-timeout 2 --max-time 4 --output "$work/probe" --write-out '%{http_code}' \
    "http://127.0.0.1:$1$2"
}
probe() {
  local status
  status=$(http_status "$@") || return 1
  [[ $status == 200 ]] || return 1
  if [[ $2 == /api/* ]]; then grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' "$work/probe" || return 1; return 0; fi
  [[ $2 != / ]] || grep -Fq '<div id="root"></div>' "$work/probe"
}
wait_for() {
  local attempt
  for (( attempt=1; attempt<=66; attempt++ )); do
    if probe "$@"; then return 0; fi
    if (( attempt <= 8 )); then sleep 0.5; elif (( attempt < 66 )); then sleep 2; fi
  done
  return 1
}
rollback_launch_override() {
  local service=$1 id
  id=$(container "$service") || return 1
  # Read only launch settings, not the environment. Quoted Compose values
  # must escape dollars so shell expressions survive another Compose pass.
  if [[ $service == backend ]]; then
    d 30s inspect --type container --format '{{if .Config.Healthcheck}}{{json .Config.Healthcheck.Test}}{{else}}null{{end}}' "$id" 2>/dev/null |
      python3 -c 'import json,sys; test=json.load(sys.stdin); print("    healthcheck:"); print("      test: " + json.dumps(test).replace("$", "$$") if test else "      disable: true")'
  else
    d 30s inspect --type container --format '{{json .Config.Entrypoint}}{{println}}{{json .Config.Cmd}}' "$id" 2>/dev/null |
      python3 -c 'import json,sys; entry,cmd=map(json.loads,sys.stdin.read().splitlines()); print("    entrypoint: " + json.dumps(entry).replace("$", "$$")); print("    command: " + json.dumps(cmd).replace("$", "$$"))'
  fi
}
write_override() {
  local file=$1 backend=$2 frontend=$3 probe=${4:-} worker=${5:-} compression_worker=${6:-} processing_worker=${7:-} worker_mode=${8:-} image_coordinator=${9:-${5:-$2}} video_coordinator=${10:-${5:-$2}}
  {
    printf 'services:\n  backend:\n    image: %s\n' "$backend"
    [[ -z $worker_mode ]] || printf '    environment:\n      WORKER_MODE: %s\n' "$worker_mode"
    if [[ -n $probe ]]; then
      rollback_launch_override backend || return 1
    fi
    printf '  frontend:\n    image: %s\n' "$frontend"
    printf '  rendition-image-worker:\n    image: %s\n' "$image_coordinator"
    [[ -z $worker_mode ]] || printf '    environment:\n      WORKER_MODE: %s\n' "$worker_mode"
    if [[ -n $probe && $image_coordinator != "${worker:-$backend}" ]]; then
      rollback_launch_override rendition-image-worker || return 1
    fi
    printf '  rendition-video-worker:\n    image: %s\n' "$video_coordinator"
    [[ -z $worker_mode ]] || printf '    environment:\n      WORKER_MODE: %s\n' "$worker_mode"
    if [[ -n $probe && $video_coordinator != "${worker:-$backend}" ]]; then
      rollback_launch_override rendition-video-worker || return 1
    fi
    if [[ -n $worker ]]; then
      printf '  media-worker:\n    image: %s\n' "$worker"
    fi
    if [[ -n $compression_worker ]]; then
      printf '  compression-worker:\n    image: %s\n' "$compression_worker"
    fi
    if [[ -n $processing_worker ]]; then
      printf '  processing-worker:\n    image: %s\n' "$processing_worker"
      if [[ -n $probe ]]; then
        rollback_launch_override processing-worker || return 1
      fi
    fi
  } > "$file"
}
# Candidate tags are unique to each release, even on cache hits. Compare the
# resolved service (including environment) using the running tag. If Compose
# cannot establish equivalence, do the normal checked replacement instead.
unchanged() {
  local service=$1 old=$2 built=$3 id ref hash expected
  [[ -n $old && $old == "$built" ]] || return 1
  id=$(container "$service") || return 1
  read -r ref hash < <(d 30s inspect --type container --format \
    '{{.Config.Image}} {{index .Config.Labels "com.docker.compose.config-hash"}}' "$id" 2>/dev/null) || return 1
  [[ $ref =~ ^[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9_.-]+$ && $hash =~ ^[a-f0-9]{64}$ ]] || return 1
  printf 'services:\n  %s:\n    image: %s\n' "$service" "$ref" > "$work/compare.yml" || return 1
  expected=$(c 30s "$work/compare.yml" config --hash "$service" 2>/dev/null) || return 1
  [[ $expected == "$service $hash" ]] || return 1
  say "$service image and configuration unchanged; keeping container"
}
recreate() {
  c 3m "$1" up --detach --no-deps --force-recreate --no-build --pull never "$2" >/dev/null 2>&1
}

rollback="$work/rollback.yml"
candidate="$work/candidate.yml"
armed=0 touched_backend=0 touched_worker=0 touched_compression_worker=0 touched_processing_worker=0 touched_image_coordinator=0 touched_video_coordinator=0 touched_frontend=0 committed=0
cleanup() {
  local result=$? ok=1
  trap - EXIT
  trap '' HUP INT TERM
  set +e
  if (( armed && ! committed )); then
    result=1
    say 'release failed; restoring touched services from their original images (no database restore)'
    if (( touched_backend )); then
      if recreate "$rollback" backend && [[ $(running_image backend) == "$old_backend" ]] && loopback_port backend 4000 4000; then
        # Some pre-readiness releases only implement /health. We use that route
        # for rollback only when explicitly observed on this same baseline.
        wait_for 4000 "$old_backend_probe" || ok=0
      else
        ok=0
      fi
    fi
    if (( touched_worker )); then
      if [[ -n $old_worker ]]; then
        if ! recreate "$rollback" media-worker || [[ $(running_image media-worker) != "$old_worker" ]]; then
          ok=0
        fi
      elif ! c 3m "$rollback" rm --stop --force media-worker >/dev/null 2>&1; then
        ok=0
      fi
    fi
    if (( touched_compression_worker )); then
      if [[ -n $old_compression_worker ]]; then
        if ! recreate "$rollback" compression-worker || [[ $(running_image compression-worker) != "$old_compression_worker" ]]; then
          ok=0
        fi
      elif ! c 3m "$rollback" rm --stop --force compression-worker >/dev/null 2>&1; then
        ok=0
      fi
    fi
    if (( touched_processing_worker )); then
      if [[ -n $old_processing_worker ]]; then
        if ! recreate "$rollback" processing-worker || [[ $(running_image processing-worker) != "$old_processing_worker" ]]; then
          ok=0
        fi
      elif ! c 3m "$rollback" rm --stop --force processing-worker >/dev/null 2>&1; then
        ok=0
      fi
    fi
    for coordinator in image video; do
      touched_var="touched_${coordinator}_coordinator"; old_var="old_${coordinator}_coordinator"
      if (( ${!touched_var} )); then
        if [[ -n ${!old_var} ]]; then
          recreate "$rollback" "rendition-$coordinator-worker" && [[ $(running_image "rendition-$coordinator-worker") == "${!old_var}" ]] || ok=0
        else
          c 3m "$rollback" rm --stop --force "rendition-$coordinator-worker" >/dev/null 2>&1 || ok=0
        fi
      fi
    done
    # nginx resolves the backend address at startup. A backend-only rollback
    # can change that address even if frontend was never replaced.
    if (( touched_frontend )) || ! probe 5173 "/api$old_backend_probe"; then
      if recreate "$rollback" frontend && [[ $(running_image frontend) == "$old_frontend" ]] && loopback_port frontend 80 5173; then
        wait_for 5173 / && probe 5173 "/api$old_backend_probe" || ok=0
      else
        ok=0
      fi
    fi
    [[ $(running_image backend) == "$old_backend" && $(running_image frontend) == "$old_frontend" ]] && mysql_healthy || ok=0
    if [[ -n $old_worker ]]; then
      [[ $(running_image media-worker) == "$old_worker" ]] || ok=0
    elif c 30s "$rollback" ps --all --quiet media-worker 2>/dev/null | grep -q .; then
      ok=0
    fi
    if [[ -n $old_compression_worker ]]; then
      [[ $(running_image compression-worker) == "$old_compression_worker" ]] || ok=0
    elif c 30s "$rollback" ps --all --quiet compression-worker 2>/dev/null | grep -q .; then
      ok=0
    fi
    if [[ -n $old_processing_worker ]]; then
      [[ $(running_image processing-worker) == "$old_processing_worker" ]] || ok=0
    elif c 30s "$rollback" ps --all --quiet processing-worker 2>/dev/null | grep -q .; then
      ok=0
    fi
    for coordinator in image video; do
      old_var="old_${coordinator}_coordinator"
      if [[ -n ${!old_var} ]]; then
        [[ $(running_image "rendition-$coordinator-worker") == "${!old_var}" ]] || ok=0
      elif c 30s "$rollback" ps --all --quiet "rendition-$coordinator-worker" 2>/dev/null | grep -q .; then
        ok=0
      fi
    done
    if (( ! ok )); then
      say "rollback incomplete or unhealthy; preserve $pending and follow the recovery runbook"
      exit "$result"
    fi
    say 'original app images restored; MySQL was not recreated'
  fi
  if [[ -L $pending && $(readlink -- "$pending") == "$work" ]]; then
    rm -- "$pending" || exit 1
  fi
  rm -rf -- "$work" || exit 1
  exit "$result"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

c 30s '' config --quiet >/dev/null 2>&1 || die 'root Compose config validation failed'
worker_mode=$(c 30s '' config --format json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["backend"]["environment"].get("WORKER_MODE", "hybrid"))') || die 'cannot resolve backend worker mode'
case $worker_mode in hybrid|builtin-only|external-only) ;; *) die 'invalid backend WORKER_MODE' ;; esac
mysql_id=$(container mysql) && mysql_healthy || die 'existing project must have exactly one healthy MySQL container'
old_backend=$(running_image backend) && old_frontend=$(running_image frontend) ||
  die 'existing project must have exactly one running backend and frontend'
backend_id=$(container backend) || die 'cannot inspect existing backend'
old_worker_mode=$(d 30s inspect --type container --format '{{json .Config.Env}}' "$backend_id" 2>/dev/null | python3 -c 'import json,sys; values=[v.split("=",1)[1] for v in json.load(sys.stdin) if v.startswith("WORKER_MODE=")]; assert len(values)<=1; print(values[0] if values else "hybrid")') || die 'cannot identify previous worker mode'
case $old_worker_mode in hybrid|builtin-only|external-only) ;; *) die 'invalid previous backend WORKER_MODE' ;; esac
if [[ $worker_mode == external-only && $old_worker_mode != external-only ]] && (( ! external_ready )); then
  die 'transition to external-only requires --confirm-external-ready; see the release runbook'
fi
loopback_port backend 4000 4000 && loopback_port frontend 80 5173 ||
  die 'existing backend and frontend must use the standard loopback port bindings'
# Allow upgrading a legacy /health-only backend, but never mask a failing /ready.
baseline_status=$(http_status 4000 /ready) || die 'existing backend does not respond on loopback'
case $baseline_status in
  200) old_backend_probe=/ready ;;
  404) probe 4000 /health || die 'existing legacy backend is unhealthy'; old_backend_probe=/health ;;
  *) die 'existing backend is not ready' ;;
esac
probe 5173 / || die 'existing frontend does not serve the expected app on loopback'

tag="${head:0:12}-${work##*.}"
old_backend_tag="9drive-release-rollback/$project-backend:$tag"
old_frontend_tag="9drive-release-rollback/$project-frontend:$tag"
old_worker_tag="9drive-release-rollback/$project-media-worker:$tag"
old_compression_worker_tag="9drive-release-rollback/$project-compression-worker:$tag"
old_processing_worker_tag="9drive-release-rollback/$project-processing-worker:$tag"
new_backend_tag="9drive-release/$project-backend:$tag"
new_frontend_tag="9drive-release/$project-frontend:$tag"
new_worker_tag="9drive-release/$project-media-worker:$tag"
new_processing_worker_tag="9drive-release/$project-processing-worker:$tag"
old_worker=$(running_image media-worker 2>/dev/null || true)
old_compression_worker=$(running_image compression-worker 2>/dev/null || true)
old_processing_worker=$(running_image processing-worker 2>/dev/null || true)
old_image_coordinator=$(running_image rendition-image-worker 2>/dev/null || true)
old_video_coordinator=$(running_image rendition-video-worker 2>/dev/null || true)
old_image_coordinator_tag="9drive-release-rollback/$project-rendition-image-worker:$tag"
old_video_coordinator_tag="9drive-release-rollback/$project-rendition-video-worker:$tag"
write_override "$candidate" "$new_backend_tag" "$new_frontend_tag" "" "$new_worker_tag" "$new_worker_tag" "$new_processing_worker_tag"
d 30s image tag "$old_backend" "$old_backend_tag" >/dev/null 2>&1 &&
  d 30s image tag "$old_frontend" "$old_frontend_tag" >/dev/null 2>&1 || die 'cannot tag original images; no app containers changed'
if [[ -n $old_worker ]]; then
  d 30s image tag "$old_worker" "$old_worker_tag" >/dev/null 2>&1 ||
    die 'cannot tag original media worker; no app containers changed'
fi
if [[ -n $old_compression_worker ]]; then
  d 30s image tag "$old_compression_worker" "$old_compression_worker_tag" >/dev/null 2>&1 ||
    die 'cannot tag original compression worker; no app containers changed'
fi
if [[ -n $old_processing_worker ]]; then
  d 30s image tag "$old_processing_worker" "$old_processing_worker_tag" >/dev/null 2>&1 ||
    die 'cannot tag original processing worker; no app containers changed'
fi
for coordinator in image video; do
  old_var="old_${coordinator}_coordinator"; tag_var="old_${coordinator}_coordinator_tag"
  if [[ -n ${!old_var} ]]; then
    d 30s image tag "${!old_var}" "${!tag_var}" >/dev/null 2>&1 || die 'cannot tag original coordinator image'
  fi
done
write_override "$rollback" "$old_backend_tag" "$old_frontend_tag" "$old_backend_probe" "${old_worker:+$old_worker_tag}" "${old_compression_worker:+$old_compression_worker_tag}" "${old_processing_worker:+$old_processing_worker_tag}" "$old_worker_mode" "${old_image_coordinator:+$old_image_coordinator_tag}" "${old_video_coordinator:+$old_video_coordinator_tag}" ||
  die 'cannot preserve original launch settings; no app containers changed'
rollback_tags="$old_backend_tag, $old_frontend_tag"
[[ -z $old_worker ]] || rollback_tags+=", $old_worker_tag"
[[ -z $old_compression_worker ]] || rollback_tags+=", $old_compression_worker_tag"
[[ -z $old_processing_worker ]] || rollback_tags+=", $old_processing_worker_tag"
[[ -z $old_image_coordinator ]] || rollback_tags+=", $old_image_coordinator_tag"
[[ -z $old_video_coordinator ]] || rollback_tags+=", $old_video_coordinator_tag"
say "rollback tags: $rollback_tags"
say "building deployment $head (9drive $pin)"
build_started=$SECONDS
# The two trusted coordinators share the media image even without local executors.
build_services=(backend frontend media-worker)
[[ $worker_mode == external-only ]] || build_services+=(processing-worker)
c 30m "$candidate" build "${build_services[@]}" >/dev/null 2>&1 || die 'app image build failed; no app containers changed'
new_backend=$(d 30s image inspect --format '{{.Id}}' "$new_backend_tag" 2>/dev/null) &&
  new_frontend=$(d 30s image inspect --format '{{.Id}}' "$new_frontend_tag" 2>/dev/null) &&
  new_worker=$(d 30s image inspect --format '{{.Id}}' "$new_worker_tag" 2>/dev/null) || die 'cannot identify built app images'
[[ $new_backend =~ ^sha256:[a-f0-9]{64}$ && $new_frontend =~ ^sha256:[a-f0-9]{64}$ && $new_worker =~ ^sha256:[a-f0-9]{64}$ ]] || die 'invalid built image IDs'
if [[ $worker_mode != external-only ]]; then
  new_processing_worker=$(d 30s image inspect --format '{{.Id}}' "$new_processing_worker_tag" 2>/dev/null) || die 'cannot identify processing worker image'
  [[ $new_processing_worker =~ ^sha256:[a-f0-9]{64}$ ]] || die 'invalid processing worker image ID'
fi
[[ $(running_image backend) == "$old_backend" && $(running_image frontend) == "$old_frontend" ]] && mysql_healthy ||
  die 'running project changed during build; refusing to replace it'

say "build finished in $((SECONDS - build_started))s; starting rollout"
rollout_started=$SECONDS
printf 'deployment=%s\n9drive=%s\nmysql=%s\nbackend=%s\nfrontend=%s\nworker-mode=%s\nmedia-worker=%s\ncompression-worker=%s\nprocessing-worker=%s\nrendition-image-worker=%s\nrendition-video-worker=%s\n' \
  "$head" "$pin" "$mysql_id" "$old_backend" "$old_frontend" "$old_worker_mode" "${old_worker:-}" "${old_compression_worker:-}" "${old_processing_worker:-}" "${old_image_coordinator:-}" "${old_video_coordinator:-}" > "$work/baseline"
ln -sT -- "$work" "$pending" || die 'cannot persist the rollback marker'
armed=1
if [[ $old_backend_probe != /ready ]] || ! unchanged backend "$old_backend" "$new_backend"; then
  touched_backend=1
  recreate "$candidate" backend || die 'backend recreate failed'
fi
[[ $(running_image backend) == "$new_backend" ]] || die 'backend is not running the built image'
loopback_port backend 4000 4000 || die 'backend has unexpected port bindings'
wait_for 4000 /ready || die 'backend /ready did not return HTTP 200'
mysql_healthy || die 'MySQL state changed after backend rollout'

if [[ $worker_mode != external-only ]]; then
  if ! unchanged media-worker "$old_worker" "$new_worker"; then
    touched_worker=1
    recreate "$candidate" media-worker || die 'media-worker recreate failed'
  fi
  [[ $(running_image media-worker) == "$new_worker" ]] || die 'media-worker is not running the built image'
  mysql_healthy || die 'MySQL state changed after media-worker rollout'

  if ! unchanged compression-worker "$old_compression_worker" "$new_worker"; then
    touched_compression_worker=1
    recreate "$candidate" compression-worker || die 'compression-worker recreate failed'
  fi
  [[ $(running_image compression-worker) == "$new_worker" ]] || die 'compression-worker is not running the built image'
  mysql_healthy || die 'MySQL state changed after compression-worker rollout'

  if ! unchanged processing-worker "$old_processing_worker" "$new_processing_worker"; then
    touched_processing_worker=1
    recreate "$candidate" processing-worker || die 'processing-worker recreate failed'
  fi
  [[ $(running_image processing-worker) == "$new_processing_worker" ]] || die 'processing-worker is not running the built image'
  mysql_healthy || die 'MySQL state changed after processing-worker rollout'
else
  for service in media-worker compression-worker processing-worker; do
    case $service in
      media-worker) touched_worker=1 ;;
      compression-worker) touched_compression_worker=1 ;;
      processing-worker) touched_processing_worker=1 ;;
    esac
    c 3m "$candidate" rm --stop --force "$service" >/dev/null 2>&1 || die "cannot stop $service"
    remaining=$(c 30s "$candidate" ps --all --quiet "$service" 2>/dev/null) || die "cannot inspect $service"
    [[ -z $remaining ]] || die "$service still exists"
  done
fi

for coordinator in image video; do
  service="rendition-$coordinator-worker"
  old_var="old_${coordinator}_coordinator"; touched_var="touched_${coordinator}_coordinator"
  if ! unchanged "$service" "${!old_var}" "$new_worker"; then
    printf -v "$touched_var" 1
    recreate "$candidate" "$service" || die "$service recreate failed"
  fi
  [[ $(running_image "$service") == "$new_worker" ]] || die "$service is not running the built image"
  mysql_healthy || die 'MySQL state changed after coordinator rollout'
done

if (( touched_backend )) || ! unchanged frontend "$old_frontend" "$new_frontend"; then
  touched_frontend=1
  recreate "$candidate" frontend || die 'frontend recreate failed'
fi
[[ $(running_image frontend) == "$new_frontend" ]] || die 'frontend is not running the built image'
loopback_port frontend 80 5173 || die 'frontend has unexpected port bindings'
wait_for 5173 / || die 'frontend smoke failed'
[[ $(running_image backend) == "$new_backend" && $(running_image frontend) == "$new_frontend" && $(running_image rendition-image-worker) == "$new_worker" && $(running_image rendition-video-worker) == "$new_worker" ]] &&
  probe 4000 /ready && probe 5173 /api/ready && mysql_healthy || die 'final app image or readiness checks failed'
if [[ $worker_mode == external-only ]]; then
  for service in media-worker compression-worker processing-worker; do
    remaining=$(c 30s "$candidate" ps --all --quiet "$service" 2>/dev/null) || die "cannot inspect $service"
    [[ -z $remaining ]] || die "$service unexpectedly exists"
  done
else
  [[ $(running_image media-worker) == "$new_worker" && $(running_image compression-worker) == "$new_worker" && $(running_image processing-worker) == "$new_processing_worker" ]] || die 'final worker image checks failed'
fi
committed=1
say "deployment $head passed; rollout $((SECONDS - rollout_started))s; MySQL was not recreated"
