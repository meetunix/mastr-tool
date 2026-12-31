#!/usr/bin/env bash
# Build the images mastr-tool:latest and mastr-static:latest from the current
# checkout. Tagging and pushing to a registry is a manual step.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

# "-dirty" marks uncommitted changes: they end up in the image. The revision is
# stored as a label, "docker inspect" shows what is behind a tag like latest.
revision="$(git describe --tags --always --dirty)"

build() { # image name, build context
  echo "building $1:latest from $(git branch --show-current) ($revision)"
  docker build --pull --label "org.opencontainers.image.revision=$revision" --tag "$1:latest" "$2"
}

build mastr-tool .
build mastr-static httpd-static
