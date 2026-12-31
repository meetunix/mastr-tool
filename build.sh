#!/usr/bin/env bash
# Build the images mastr-tool and mastr-static from the current checkout. The
# branch sets the tag: main is built as latest, every other branch under its own
# name. Tagging for a registry and pushing is a manual step.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

# "-dirty" marks uncommitted changes: they end up in the image. The revision is
# stored as a label, "docker inspect" shows what is behind a tag like latest.
revision="$(git describe --tags --always --dirty)"

# main -> latest, devel -> devel, feature/x -> feature-x. Without a branch (a
# checked out release) the revision is the tag.
branch="$(git branch --show-current)"
case "$branch" in
  main) tag=latest ;;
  "") tag="$revision" ;;
  *) tag="${branch//[^A-Za-z0-9_.-]/-}" ;;
esac

build() { # image name, build context
  echo "building $1:$tag from ${branch:-detached HEAD} ($revision)"
  docker build --pull --label "org.opencontainers.image.revision=$revision" --tag "$1:$tag" "$2"
}

build mastr-tool .
build mastr-static httpd-static
