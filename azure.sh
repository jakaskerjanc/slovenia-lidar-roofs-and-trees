#!/usr/bin/env bash
# Runs the chunks on Azure Container Apps, many at the same time. See "On Azure" in the README.
set -euo pipefail
cd "$(dirname "$0")"

GROUP=${ROOFS_GROUP:-slovenia-roofs-jobs}
# An environment that exists already. Only a mount called "roofs" is added to it.
ENV_GROUP=${ROOFS_ENV_GROUP:-bicikelj-rg}
ENV_NAME=${ROOFS_ENV:-bicikelj-env}
IMAGE=${ROOFS_IMAGE:-ghcr.io/jakaskerjanc/slovenia-roofs:latest}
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

files() {  # az storage file ..., on our share
  if [ -z "${AZURE_STORAGE_KEY:-}" ]; then
    AZURE_STORAGE_ACCOUNT=$(az storage account list -g "$GROUP" --query "[?starts_with(name, 'roofs')].name | [0]" -o tsv)
    AZURE_STORAGE_KEY=$(az storage account keys list -g "$GROUP" -n "$AZURE_STORAGE_ACCOUNT" --query '[0].value' -o tsv)
    export AZURE_STORAGE_ACCOUNT AZURE_STORAGE_KEY
  fi
  az storage "$@"
}

executions() { az containerapp job execution list -g "$GROUP" -n roofs --query "[].properties.status" -o tsv; }
running() { executions | grep -c -E 'Running|Processing' || true; }

create() {
  [ -f "$DATA/plan/plan.json" ] || { echo "There is no plan in $DATA/plan. Run \`prepare\` first."; exit 1; }
  # A container must be in the region of its environment.
  region=$(az containerapp env show -g "$ENV_GROUP" -n "$ENV_NAME" --query location -o tsv | tr -d ' ' | tr '[:upper:]' '[:lower:]')
  [ "$(az group exists -n "$GROUP")" = true ] || az group create -n "$GROUP" -l "$region" -o none
  echo "making the storage and the job in $region"
  az deployment group create -g "$GROUP" -n main -f azure/main.bicep -o none \
    -p image="$IMAGE" environmentGroup="$ENV_GROUP" environmentName="$ENV_NAME"
  files directory create -s roofs -n plan -o none
  if [ "$(files file exists -s roofs -p plan/plan.json --query exists -o tsv)" = true ]; then
    echo "the plan is there already"
    return
  fi
  echo "uploading the plan and the results so far; this takes some minutes"
  for d in results failed; do files directory create -s roofs -n $d -o none; done
  if [ -d "$DATA/results" ]; then files file upload-batch -d roofs --destination-path results -s "$DATA/results" --max-connections 8 -o none; fi
  files file upload-batch -d roofs --destination-path plan/chunks -s "$DATA/plan/chunks" --max-connections 8 -o none
  # Last, so that a plan that is there is whole.
  for f in scan.json plan.json; do files file upload -s roofs --source "$DATA/plan/$f" -p plan/$f -o none; done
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
  echo "runs:"; executions | sort | uniq -c
  echo "chunks on the share: $(files file list -s roofs -p results --num-results '*' --query 'length(@)' -o tsv)"
  failed=$(files file list -s roofs -p failed --num-results '*' --query '[].name' -o tsv)
  if [ -n "$failed" ]; then echo "failed (\`fetch\` brings the reasons):" $failed; fi
}

fetch() {
  into="$DATA/work/azure"
  rm -rf "$into"; mkdir -p "$into"
  for d in results failed; do files file download-batch -s roofs -d "$into" --pattern "$d/*" --max-connections 8 -o none; done
  mkdir -p "$into/results"
  uv run python -m roofs collect "$into/results"
  uv run python -m roofs check
  if [ -d "$into/failed" ] && [ -n "$(ls "$into/failed")" ]; then echo "The reasons of failures are in $into/failed"; rm -rf "$into/results"; else rm -rf "$into"; fi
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
