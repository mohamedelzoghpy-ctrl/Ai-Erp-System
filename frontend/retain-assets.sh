#!/bin/sh
# Single frontend container. Keep two prior builds for lazy imports from open tabs.
set -eu
root=/usr/share/nginx/html
cache=/var/cache/nginx/mozad
mkdir -p "$cache"
key=$(sha256sum "$root/index.html" | cut -d' ' -f1)
if [ ! -d "$cache/build-$key" ]; then
    temp=$(mktemp -d "$cache/.next.XXXXXX")
    cp -R "$root/assets/." "$temp/"
    mv "$temp" "$cache/build-$key"
fi
touch "$cache/build-$key"
count=0
for dir in $(ls -dt "$cache"/build-*); do
    count=$((count+1))
    if [ "$count" -gt 3 ]; then
        rm -rf -- "$dir"
        continue
    fi
    [ "$dir" != "$cache/build-$key" ] || continue
    for file in "$dir"/*; do
        case "$file" in
            *-*.js|*-*.css|*-*.mjs|*-*.woff2|*-*.svg)
                target="$root/assets/${file##*/}"
                if [ ! -e "$target" ]; then cp "$file" "$target"; fi ;;
        esac
    done
done
