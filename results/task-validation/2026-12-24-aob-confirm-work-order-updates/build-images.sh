#!/bin/bash
# Cloud-session build of the AssetOpsBench images: the session proxy needs its CA during pip install.
# The Dockerfiles are used unchanged except for lines after FROM (session CA for pip and apt, apt over https), added on a temp copy.
set -euo pipefail
src=$1; dockerfile=$2; tag=$3
tmp=$(mktemp -d); cp -a "$src"/. "$tmp"/; cp /root/.ccr/ca-bundle.crt "$tmp"/.session-ca.crt
awk 'BEGIN{d=0} {print} /^FROM /&&!d{print "COPY .session-ca.crt /tmp/.session-ca.crt"; print "ENV PIP_CERT=/tmp/.session-ca.crt"; print "RUN cp /tmp/.session-ca.crt /usr/local/share/ca-certificates/session.crt && update-ca-certificates >/dev/null && sed -i s#http://#https://#g /etc/apt/sources.list.d/debian.sources"; d=1}' "$src/$dockerfile" > "$tmp/$dockerfile.session"
docker build --network host --build-arg HTTPS_PROXY="$HTTPS_PROXY" --build-arg HTTP_PROXY="${HTTP_PROXY:-$HTTPS_PROXY}" \
  --build-arg https_proxy="$HTTPS_PROXY" -f "$tmp/$dockerfile.session" -t "$tag" "$tmp"
rm -rf "$tmp"
