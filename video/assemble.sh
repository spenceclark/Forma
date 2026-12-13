#!/usr/bin/env bash
# Build the demo video from the recorded takes in var/video/takes:
#   data for the stage -> music bed -> 1080p30 picture -> final cut with sound, and a silent cut.
# Run from the repository root:  bash video/assemble.sh
set -euo pipefail
out=var/video/out
mkdir -p "$out"

node video/prep.mjs
uv run --with numpy --with scipy python video/music.py "$out/music.wav"
node video/render.mjs --video "$out/forma-demo-silent.mp4" --workers 4
ffmpeg -y -loglevel error -i "$out/forma-demo-silent.mp4" -i "$out/music.wav" \
  -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -ar 48000 -shortest -movflags +faststart "$out/forma-demo.mp4"
ffprobe -v error -show_entries format=duration,size:stream=codec_name,width,height,r_frame_rate,pix_fmt,sample_rate,channels \
  -of default=nw=1 "$out/forma-demo.mp4"
