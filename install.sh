#!/usr/bin/env bash
# Puts `blender-craft` on your PATH and the blender-craft skill where Claude Code and Pi find it.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")" && pwd)
chmod +x "$ROOT/bin/blender-craft"
mkdir -p "$HOME/.local/bin" "$HOME/.agents/skills" "$HOME/.claude/skills"
ln -sfn "$ROOT/bin/blender-craft" "$HOME/.local/bin/blender-craft"
# The skill goes in ~/.agents/skills, which Pi reads, with Claude Code's link pointing at it, so both see it.
ln -sfn "$ROOT/skill" "$HOME/.agents/skills/blender-craft"
ln -sfn "$HOME/.agents/skills/blender-craft" "$HOME/.claude/skills/blender-craft"
command -v ffmpeg > /dev/null || echo "note: install ffmpeg for look --video"
"$ROOT/bin/blender-craft" doctor
echo "installed: blender-craft on PATH (~/.local/bin), skill in ~/.agents/skills and ~/.claude/skills"
