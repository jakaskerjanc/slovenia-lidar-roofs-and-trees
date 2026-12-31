#!/usr/bin/env bash
# Runs the chunks on Azure Container Apps, many at the same time. See "On Azure" in docs/running.md.
set -euo pipefail
cd "$(dirname "$0")"

GROUP=${ROOFS_GROUP:-slovenia-roofs-jobs}
# An environment that exists already. Only a mount called "roofs" is added to it.
ENV_GROUP=${ROOFS_ENV_GROUP:-bicikelj-rg}
ENV_NAME=${ROOFS_ENV:-bicikelj-env}
IMAGE=${ROOFS_IMAGE:-ghcr.io/jakaskerjanc/slovenia-lidar-roofs-and-trees:latest}
DATA=${ROOFS_DATA:-data}
export AZURE_CORE_ONLY_SHOW_ERRORS=true

usage() {
  cat <<'T'
./azure.sh create             make the storage and the job, and upload the plan and the results so far; again to change the image
./azure.sh start [N] [...]    start N runs (default 50), each with its own part; the rest goes to `roofs run`, such as names of chunks
./azure.sh status             what runs, what is done and what failed
./azure.sh stop               stop all runs; finished chunks stay
./azure.sh fetch              copy the results here and check them
./azure.sh delete             remove everything from Azure, results included
T
}

login() {  # to the share, for `az storage` and curl
  AZURE_STORAGE_ACCOUNT=$(az storage account list -g "$GROUP" --query "[?starts_with(name, 'roofs')].name | [0]" -o tsv)
  AZURE_STORAGE_KEY=$(az storage account keys list -g "$GROUP" -n "$AZURE_STORAGE_ACCOUNT" --query '[0].value' -o tsv)
  export AZURE_STORAGE_ACCOUNT AZURE_STORAGE_KEY
}

names() { az storage file list -s roofs -p "$1" --num-results '*' --query '[].name' -o tsv; }

upload() {  # a folder of files or chunks. `az` sends one file after another, so several of them share the work by the start of the names
  find "$1" -mindepth 1 -maxdepth 1 -printf '%f\n' | cut -c1-3 | sort -u |
    xargs -P 8 -I{} az storage file upload-batch -d roofs --destination-path "$2" -s "$1" --pattern '{}*' --no-progress -o none
}

download() {  # reads paths on the share, puts them in $1, many at a time
  local pass
  pass=$(az storage share generate-sas -n roofs --permissions r --https-only --expiry "$(date -u -d '+3 hours' +%Y-%m-%dT%H:%MZ)" -o tsv)
  # By way of a file description, as the pass should not show in the list of processes.
  curl -sS --parallel --parallel-max 24 --fail --retry 5 --create-dirs --config <(
    while read -r path; do printf 'url = "https://%s.file.core.windows.net/roofs/%s?%s"\noutput = "%s/%s"\n' "$AZURE_STORAGE_ACCOUNT" "$path" "$pass" "$1" "$path"; done)
}

executions() {  # the state of each; Azure lists them in pages of 20, and `az containerapp` shows only the first
  local next page
  next="https://management.azure.com$(az containerapp job show -g "$GROUP" -n roofs --query id -o tsv)/executions?api-version=2024-03-01"
  while [ -n "$next" ]; do
    page=$(az rest --url "$next")
    jq -r '.value[].properties.status' <<<"$page"
    next=$(jq -r '.nextLink // empty' <<<"$page")
  done
}
running() { executions | grep -c -E 'Running|Processing' || true; }

create() {
  [ -f "$DATA/plan/plan.json" ] || { echo "There is no plan in $DATA/plan. Run \`prepare\` first."; exit 1; }
  # A container must be in the region of its environment.
  region=$(az containerapp env show -g "$ENV_GROUP" -n "$ENV_NAME" --query location -o tsv | tr -d ' ' | tr '[:upper:]' '[:lower:]')
  [ "$(az group exists -n "$GROUP")" = true ] || az group create -n "$GROUP" -l "$region" -o none
  echo "making the storage and the job in $region"
  az deployment group create -g "$GROUP" -n main -f azure/main.bicep -o none \
    -p image="$IMAGE" environmentGroup="$ENV_GROUP" environmentName="$ENV_NAME"
  login
  for d in results failed plan plan/chunks; do az storage directory create -s roofs -n $d -o none; done
  if [ "$(az storage file exists -s roofs -p plan/plan.json --query exists -o tsv)" = true ]; then
    echo "the plan is there already"
    return
  fi
  echo "uploading the plan and the results so far"
  if [ -d "$DATA/results" ]; then upload "$DATA/results" results; fi
  upload "$DATA/plan/chunks" plan/chunks
  # Last, so that a plan that is there is whole.
  for f in scan.json plan.json; do az storage file upload -s roofs --source "$DATA/plan/$f" -p plan/$f --no-progress -o none; done
}

start() {
  parts=50
  if [[ ${1:-} =~ ^[0-9]+$ ]]; then parts=$1; shift; fi
  [ "$(running)" = 0 ] || { echo "Some runs are still going, and new ones could do the same chunks twice. Wait, or use \`stop\`."; exit 1; }
  job=$(az containerapp job show -g "$GROUP" -n roofs -o json)
  export URL="https://management.azure.com$(jq -r .id <<<"$job")/start?api-version=2024-03-01"
  # Azure does not number the containers of a job, so each part is a run of its own. The mount stays, though it cannot be named here.
  for i in $(seq "$parts"); do
    jq -c --arg part "$i/$parts" '{containers: [.properties.template.containers[0] | {name, image, resources: {cpu: .resources.cpu, memory: .resources.memory},
      args: (["run", "--share", "/share", "--jobs", "1", "--part", $part] + $ARGS.positional)}]}' --args "$@" <<<"$job"
  done | xargs -d '\n' -P 8 -I{} az rest --method post --url "$URL" --body {} --query name -o tsv
  echo "$parts runs asked for"
}

status() {
  login
  echo "runs:"; executions | sort | uniq -c
  echo "chunks on the share: $(names results | wc -l)"
  failed=$(names failed)
  if [ -n "$failed" ]; then echo "in work, broken off or failed (\`fetch\` brings the reasons):" $failed; fi
}

fetch() {
  login
  into="$DATA/work/azure"
  rm -rf "$into"; mkdir -p "$into/results"
  # chunk.json tells which chunks are whole and which we have. Those still being written have none, hence curl may complain here.
  names results > "$into/there"
  sed 's|.*|results/&/chunk.json|' "$into/there" | download "$into" 2>/dev/null || true
  found=$(find "$into/results" -name chunk.json | wc -l)
  echo "$found of $(wc -l < "$into/there") chunks on the share are whole"
  [ "$found" != 0 ] || { echo "None could be read, so something is wrong."; exit 1; }
  for c in "$into"/results/*/; do
    c=$(basename "$c")
    [ -f "$into/results/$c/chunk.json" ] || continue
    if cmp -s "$into/results/$c/chunk.json" "$DATA/results/$c/chunk.json"; then rm -r "${into:?}/results/$c"; continue; fi
    jq -r --arg c "$c" '.files | keys[] | "results/\($c)/\(.)"' "$into/results/$c/chunk.json"
  done > "$into/wanted"
  if [ -s "$into/wanted" ]; then download "$into" < "$into/wanted"; fi
  uv run python -m roofs collect "$into/results"
  uv run python -m roofs check
  rm -rf "$into"
  failed=$(names failed)
  if [ -n "$failed" ]; then
    sed 's|^|failed/|' <<<"$failed" | download "$into"
    echo "Chunks in work, broken off or failed: see $into/failed"
  fi
}

delete() {
  read -rp "This deletes the resource group $GROUP with all results in it. Have you fetched them? Type its name to go on: " answer
  [ "$answer" = "$GROUP" ] || { echo "Nothing was deleted."; exit 1; }
  az group delete -n "$GROUP" -y
  az containerapp env storage remove -g "$ENV_GROUP" -n "$ENV_NAME" --storage-name roofs -y -o none
}

case ${1:-} in
  create|start|status|fetch|delete) "$@" ;;
  stop) az containerapp job stop -g "$GROUP" -n roofs -o none ;;
  *) usage; exit 1 ;;
esac
