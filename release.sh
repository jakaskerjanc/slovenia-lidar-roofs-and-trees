#!/usr/bin/env bash
# The results live in GitHub Releases, not in git.
#   ./release.sh get [tag]       bring the chunks of a release (default: the newest) to data/results; what is there stays as it is.
#                                With ONLY=buildings the trees are left out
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
  # Releases of before the trees have no tree-chunks.tar.
  if [ "${ONLY:-}" = buildings ]; then trees=(); else trees=(-p tree-chunks.tar); fi
  gh release download "$tag" -p chunks.tar "${trees[@]}" -p SHA256SUMS -D "$into"
  (cd "$into" && sha256sum -c --ignore-missing SHA256SUMS)
  mkdir -p "$DATA/results"
  for f in "$into"/*.tar; do
    tar -C "$DATA/results" --skip-old-files -xf "$f"
    echo "$(tar -tf "$f" | grep -c '/chunk.json$') chunks of $(basename "$f") of $tag are in $DATA/results"
  done
}

publish() {
  TAG=${1:-results-$(date +%F)}
  latest=$(newest)
  if [ -n "$latest" ]; then
    # What the last release has must not get lost, as it is the only place where all results are kept.
    lost=$(gh release download "$latest" -p about.json -O - | jq -r --slurpfile plan "$DATA/plan/plan.json" '($plan[0].chunks | keys) - .chunks_missing + (.trees.chunks // []) | .[]' |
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
  whole() { (cd "$DATA/results" && ls -d */chunk.json | cut -d/ -f1); }
  whole | grep -v -e '-trees$' | tar -C "$DATA/results" -cf "$out/chunks.tar" -T -
  if [ "$(jq '.trees.chunks | length' "$DATA/dist/about.json")" != 0 ]; then
    tar -C "$DATA/dist" -cf "$out/trees.tar" trees
    whole | grep -e '-trees$' | tar -C "$DATA/results" -cf "$out/tree-chunks.tar" -T -
  fi
  for f in "$out"/*; do
    [ "$(stat -c %s "$f")" -lt "$MOST" ] || { echo "$f is over 2 GB, more than GitHub takes for one file."; exit 1; }
  done
  (cd "$out" && sha256sum -- * > SHA256SUMS)

  done=$(jq .chunks "$out/about.json")
  left=$(jq '.chunks_missing | length' "$out/about.json")
  all=$((done + left))
  no_trees=$(jq '.trees.chunks_missing | length' "$out/about.json")
  notes=$(mktemp); trap 'rm -f "$notes"' EXIT
  jq -r --arg all "$all" '"3D models of buildings in Slovenia with real roof shapes" + (if (.trees.chunks | length) > 0 then ", and trees" else "" end)
    + ", from the national laser scan: \(.chunks) of \($all) chunks of 5 × 5 km."
    + (if (.trees.chunks | length) > 0 then " \(.trees.count) trees, each with its place, ground, height and crown." else "" end)
    + (if (.chunks_missing | length) > 0 then " **Not the whole country yet**; the missing chunks are listed in `about.json`." else "" end) + "\n\n"
    + "| Status | Buildings |\n|---|---|\n" + (.buildings | to_entries | sort_by(-.value) | map("| \(.key) | \(.value) |") | join("\n"))
    + "\n\n| File | |\n|---|---|\n| `cityjson.tar` | the models, CityJSON 2.0, LoD 2.2, one file for each chunk, in EPSG:3794 |\n| `buildings.parquet` | a row for each building: status, height, fit |\n"
    + "| `sightline.tar` | roofs for Sightline, one file for each map tile |\n| `chunks.tar` | the results by chunk, to unpack in `data/results` and go on from |\n"
    + (if (.trees.chunks | length) > 0 then "| `trees.tar` | \(.trees.count) trees for Sightline, one file for each map tile, from \(.trees.chunks | length) of \((.trees.chunks + .trees.chunks_missing) | length) chunks |\n| `tree-chunks.tar` | the same by chunk, to go on from |\n" else "" end)
    + "| `about.json`, `SHA256SUMS` | counts, sources and checksums |\n\n"
    + "What each status means is in the [README](https://github.com/jakaskerjanc/slovenia-lidar-roofs-and-trees#the-release).\n\n**Sources and licence**\n\n- Scan: \(.scan)\n- Outlines: \(.outlines)\n"
    + (if (.outlines | contains("ODbL")) then "\nThe files of buildings are therefore under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/): share what you make of the data under the same licence, and name the sources.\n" else "" end)
    + (if (.trees.chunks | length) > 0 then "\nThe trees come from the scan alone and are under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): name the source of the scan.\n" else "" end)' "$out/about.json" > "$notes"

  title="Results: $done of $all chunks"
  part=true
  if [ "$left$no_trees" = 00 ]; then
    part=false
    title=$(jq -r '"All of Slovenia: \([.buildings[]] | add / 100000 | round / 10) million buildings"
      + (if (.trees.chunks | length) > 0 then " and \(.trees.count / 1000000 | round) million trees" else "" end)' "$out/about.json")
  fi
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
  *) sed -n '3,5s/^# *//p' "$0"; exit 1 ;;
esac
