#!/bin/sh
cd "$(dirname "$0")"
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker was not found. Drag Docker into your Applications folder, open it from there, and try again."
  read -r _; exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Open Docker Desktop, wait until it is ready, and try again."
  read -r _; exit 1
fi
docker compose up -d --build || { echo "Starting failed. Send a screenshot of the messages above."; read -r _; exit 1; }
echo "Starting the database and the site. The first start takes a minute or two..."
tries=0
until curl -sf -o /dev/null http://127.0.0.1:5001/health; do
  tries=$((tries + 1))
  if [ "$tries" -gt 60 ]; then echo "The site did not start. Run: docker compose logs flask"; read -r _; exit 1; fi
  sleep 3
done
echo "Ready: http://127.0.0.1:5001/"
open http://127.0.0.1:5001/
