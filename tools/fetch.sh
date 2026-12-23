#!/usr/bin/env bash
# Download one pinned Linux binary, check its SHA-256, and unpack it into ./bin/<name>.
# Usage: tools/fetch.sh prometheus|otelcol|grafana
set -euo pipefail

case "${1:-}" in
  prometheus)
    url=https://github.com/prometheus/prometheus/releases/download/v3.17.0/prometheus-3.17.0.linux-amd64.tar.gz
    sha=9a73a05033c76ccec9dba2285eabdd897d347186908fa79417356f915fdb9427
    strip=1 ;;
  otelcol)
    url=https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v0.167.0/otelcol-contrib_0.167.0_linux_amd64.tar.gz
    sha=d18d46290e760f6bdd3bed1a5d867e3431609532f429976d70082f37418872b8
    strip=0 ;;
  grafana)
    url=https://dl.grafana.com/grafana/release/13.4.1/grafana_13.4.1_50820429376_linux_amd64.tar.gz
    sha=b5b19a018c5cd20bb94b6fdbe248a1572a04a51b060e9cf4ee16275ccc8f32ba
    strip=1 ;;
  *)
    echo "usage: $0 prometheus|otelcol|grafana" >&2
    exit 2 ;;
esac

root=$(cd "$(dirname "$0")/.." && pwd)
dest="$root/bin/$1"
[ -d "$dest" ] && exit 0
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl -fsSL --retry 3 -o "$archive" "$url"
echo "$sha  $archive" | sha256sum --check --quiet
rm -rf "$dest.partial"
mkdir -p "$dest.partial"
tar -xzf "$archive" -C "$dest.partial" --strip-components="$strip"
mv "$dest.partial" "$dest"
echo "unpacked $1 into bin/$1"
