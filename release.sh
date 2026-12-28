#!/usr/bin/env bash
# The results live in GitHub Releases, not in git. See "Results" in the README.
#   ./release.sh get [tag]       bring the chunks of a release (default: the newest) to data/results; what is there stays as it is
#   ./release.sh publish [tag]   put the results together and publish them (default: results-<today>), then build the demo page anew
set -euo pipefail
cd "$(dirname "$0")"

DATA=${ROOFS_DATA:-data}
MOST=2147483648  # bytes GitHub takes for one file

newest() { gh release list --exclude-drafts --limit 100 --json tagName,publishedAt --jq '[.[] | select(.tagName | startswith("results-"))] | sort_by(.publishedAt) | last | .tagName // empty'; }

get() {
  tag=${1:-$(newest)}
  [ -n "$tag" ] || { echo "There is no release with results."; exit 1; }
  into=$(mktemp -d); trap 'rm -rf "$into"' EXIT
  gh release download "$tag" -p chunks.tar -p SHA256SUMS -D "$into"
  (cd "$into" && sha256sum -c --ignore-missing SHA256SUMS)
  mkdir -p "$DATA/results"
  tar -C "$DATA/results" --skip-old-files -xf "$into/chunks.tar"
  echo "$(tar -tf "$into/chunks.tar" | grep -c '/chunk.json$') chunks of $tag are in $DATA/results"
}

publish() {
  TAG=${1:-results-$(date +%F)}
  latest=$(newest)
  if [ -n "$latest" ]; then
    # What the last release has must not get lost, as it is the only place where all results are kept.
    lost=$(gh release download "$latest" -p about.json -O - | jq -r --slurpfile plan "$DATA/plan/plan.json" '($plan[0].chunks | keys) - .chunks_missing | .[]' |
      while read -r c; do [ -f "$DATA/results/$c/chunk.json" ] || echo "$c"; done)
    if [ -n "$lost" ]; then echo "$latest has $(wc -w <<<"$lost") chunks that are not here. Run \`./release.sh get\` first."; exit 1; fi
  fi

  uv run python -m roofs check
  uv run python -m roofs finish

  out="$DATA/dist/release"
  mkdir -p "$out"
  ln "$DATA/dist/buildings.parquet" "$DATA/dist/cityjson.tar" "$DATA/dist/about.json" "$out"
  tar -C "$DATA/dist" -cf "$out/sightline.tar" sightline
  # The chunks as they are, to go on from or to run `finish` again. Only whole ones.
  (cd "$DATA/results" && ls -d */chunk.json | cut -d/ -f1) | tar -C "$DATA/results" -cf "$out/chunks.tar" -T -
  for f in "$out"/*; do
    [ "$(stat -c %s "$f")" -lt "$MOST" ] || { echo "$f is over 2 GB, more than GitHub takes for one file."; exit 1; }
  done
  (cd "$out" && sha256sum -- * > SHA256SUMS)

  done=$(jq .chunks "$out/about.json")
  all=$((done + $(jq '.chunks_missing | length' "$out/about.json")))
  notes=$(mktemp); trap 'rm -f "$notes"' EXIT
  jq -r --arg all "$all" '"3D models of buildings in Slovenia with real roof shapes, from the national laser scan: \(.chunks) of \($all) chunks of 5 × 5 km."
    + (if (.chunks_missing | length) > 0 then " **Not the whole country yet**; the missing chunks are listed in `about.json`." else "" end) + "\n\n"
    + "| Status | Buildings |\n|---|---|\n" + (.buildings | to_entries | sort_by(-.value) | map("| \(.key) | \(.value) |") | join("\n"))
    + "\n\n| File | |\n|---|---|\n| `cityjson.tar` | the models, CityJSON 2.0, LoD 2.2, one file for each chunk, in EPSG:3794 |\n| `buildings.parquet` | a row for each building: status, height, fit |\n"
    + "| `sightline.tar` | roofs for Sightline, one file for each map tile |\n| `chunks.tar` | the results by chunk, to unpack in `data/results` and go on from |\n| `about.json`, `SHA256SUMS` | counts, sources and checksums |\n\n"
    + "What each status means is in the [README](https://github.com/jakaskerjanc/slovenia-roofs#results).\n\n**Sources and licence**\n\n- Scan: \(.scan)\n- Outlines: \(.outlines)\n"
    + (if (.outlines | contains("ODbL")) then "\nThese files are therefore under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/): share what you make of the data under the same licence, and name the sources.\n" else "" end)' "$out/about.json" > "$notes"

  title="Results: $done of $all chunks"
  part=true; [ "$done" != "$all" ] || { title="Results: all of Slovenia"; part=false; }
  # One that was broken off while uploading is there as a draft.
  if gh release view "$TAG" > /dev/null 2>&1; then
    gh release upload "$TAG" "$out"/* --clobber
    gh release edit "$TAG" --draft=false --title "$title" --notes-file "$notes" --prerelease=$part
  else
    gh release create "$TAG" "$out"/* --target "$(git rev-parse HEAD)" --title "$title" --notes-file "$notes" --prerelease=$part
  fi
  # A release does not start the workflow by itself, and the page is built from `main`.
  gh workflow run pages.yml --ref main
}

case ${1:-} in
  get|publish) "$@" ;;
  *) sed -n '3,4s/^# *//p' "$0"; exit 1 ;;
esac
