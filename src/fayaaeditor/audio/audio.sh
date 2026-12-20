#!/usr/bin/env bash
set -euo pipefail
project_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)

if (( $# < 1 || $# > 2 )) || [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $0 input-video-or-audio [tight.mp4|clean.m4a]" >&2
  exit 1
fi

input=$1
[[ -f $input ]] || { echo "Input not found: $input" >&2; exit 1; }
for tool in ffmpeg ffprobe uv; do
  command -v "$tool" >/dev/null || { echo "$tool is required" >&2; exit 1; }
done
video=$(ffprobe -v error -select_streams v:0 -show_entries stream=index -of csv=p=0 "$input")
extension=m4a
[[ -z $video ]] || extension=mp4
output=${2:-${input%.*}-clean.$extension}
[[ $extension != mp4 || $# -eq 2 ]] || output="$(dirname -- "$input")/tight.mp4"
[[ $output != "$input" && ! -e $output && ! -L $output ]] || { echo "Output already exists or matches input: $output" >&2; exit 1; }
case $output in
  *.mp4) extension=mp4 ;;
  *.m4a) extension=m4a ;;
  *) echo "Output must end in .mp4 or .m4a: $output" >&2; exit 1 ;;
esac
[[ $extension != mp4 ]] || command -v auto-editor >/dev/null || { echo "auto-editor is required" >&2; exit 1; }

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

gate='agate=threshold=0.007943282347:ratio=10:range=0.02:attack=5:release=120:detection=rms'
ffmpeg -hide_banner -nostats -i "$input" -map 0:a:0 \
  -af "$gate,loudnorm=I=-12:TP=-1:LRA=11:print_format=json" -f null - \
  2>"$tmp/measure.log"
filter=$(uv run --project "$project_root" python -c '
import json, sys
log = open(sys.argv[1]).read()
data = json.loads(log[log.rfind("{"):log.rfind("}") + 1])
keys = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
print("loudnorm=I=-12:TP=-1:LRA=11:" + ":".join(
    f"{name}={data[key]}" for name, key in zip(
        ("measured_I", "measured_TP", "measured_LRA", "measured_thresh", "offset"), keys
    )
) + ":linear=true")
' "$tmp/measure.log")

maps=(-map '0:v:0?' -map 0:a:0)
[[ $extension != m4a ]] || maps=(-map 0:a:0)
ffmpeg -v error -y -copyts -start_at_zero -i "$input" "${maps[@]}" \
  -c:v copy -af "$gate,$filter" -c:a aac -b:a 192k -ar 48000 "$tmp/clean.$extension"
if [[ $extension == mp4 ]]; then
  auto-editor "$tmp/clean.mp4" --edit "${AUTO_EDITOR_EDIT:-audio:threshold=0.04}" \
    --margin "${AUTO_EDITOR_MARGIN:-0.2s}" --no-open --output "$tmp/tight.mp4"
  mv -n -- "$tmp/tight.mp4" "$output"
  [[ ! -e $tmp/tight.mp4 ]] || { echo "Output already exists: $output" >&2; exit 1; }
else
  mv -n -- "$tmp/clean.m4a" "$output"
  [[ ! -e $tmp/clean.m4a ]] || { echo "Output already exists: $output" >&2; exit 1; }
fi
echo "Done: $output"
