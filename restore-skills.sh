#!/usr/bin/env bash
set -euo pipefail

echo "Restoring managed Skills..."
npx skills add nanameru/github-issue-driven-dev-skill --skill github-issue-driven-dev -g -y --copy
npx skills add nanameru/agent-skills --skill loop-engineering-core -g -y --copy
npx skills add nanameru/agent-skills --skill test-case-board -g -y --copy
npx skills add nanameru/agent-skills --skill loop-engineering-dev -g -y --copy
npx skills add nanameru/agent-skills --skill skills-repo-manager -g -y --copy
npx skills add nanameru/agent-skills --skill ptcg-postgame-audit -g -y --copy
npx skills add nanameru/agent-skills --skill chaos-engineer -g -y --copy
npx skills add nanameru/agent-skills --skill x-search -g -y --copy
npx skills add nanameru/agent-skills --skill official-case-study-research -g -y --copy
npx skills add nanameru/agent-skills --skill slide-design-guide -g -y --copy
npx skills add nanameru/slide-archetype-gen-skill --skill slide-archetype-gen -g -y --copy
npx skills add nanameru/agent-skills --skill figma-design-source -g -y --copy
npx skills add nanameru/agent-skills --skill promo-video-remotion -g -y --copy
npx skills add nanameru/agent-skills --skill implementation-showcase -g -y --copy
npx skills add nanameru/agent-skills --skill t3-status-card -g -y --copy
npx skills add nanameru/agent-skills --skill cure-slack-to-instagram -g -y --copy

mkdir -p "$HOME/.local/bin" "$HOME/.claude/skills" "$HOME/.codex/skills"
ln -sfn "$HOME"/.agents/skills/github-issue-driven-dev "$HOME"/.claude/skills/github-issue-driven-dev
ln -sfn "$HOME"/.agents/skills/loop-engineering-core "$HOME"/.claude/skills/loop-engineering-core
ln -sfn "$HOME"/.agents/skills/loop-engineering-dev "$HOME"/.claude/skills/loop-engineering-dev
ln -sfn "$HOME"/.agents/skills/test-case-board/bin/test-board "$HOME"/.local/bin/test-board
ln -sfn "$HOME"/.agents/skills/test-case-board "$HOME"/.claude/skills/test-case-board
ln -sfn "$HOME"/.agents/skills/skills-repo-manager "$HOME"/.claude/skills/skills-repo-manager
ln -sfn "$HOME"/.agents/skills/ptcg-postgame-audit "$HOME"/.claude/skills/ptcg-postgame-audit
ln -sfn "$HOME"/.agents/skills/ptcg-postgame-audit "$HOME"/.codex/skills/ptcg-postgame-audit
ln -sfn "$HOME"/.agents/skills/x-search "$HOME"/.claude/skills/x-search
ln -sfn "$HOME"/.agents/skills/official-case-study-research "$HOME"/.claude/skills/official-case-study-research
ln -sfn "$HOME"/.agents/skills/official-case-study-research "$HOME"/.codex/skills/official-case-study-research
ln -sfn "$HOME"/.agents/skills/slide-design-guide "$HOME"/.claude/skills/slide-design-guide
ln -sfn "$HOME"/.agents/skills/slide-design-guide "$HOME"/.codex/skills/slide-design-guide
ln -sfn "$HOME"/.agents/skills/slide-archetype-gen "$HOME"/.claude/skills/slide-archetype-gen
ln -sfn "$HOME"/.agents/skills/slide-archetype-gen "$HOME"/.codex/skills/slide-archetype-gen
ln -sfn "$HOME"/.agents/skills/figma-design-source "$HOME"/.claude/skills/figma-design-source
ln -sfn "$HOME"/.agents/skills/figma-design-source "$HOME"/.codex/skills/figma-design-source
ln -sfn "$HOME"/.agents/skills/implementation-showcase "$HOME"/.claude/skills/implementation-showcase
ln -sfn "$HOME"/.agents/skills/implementation-showcase "$HOME"/.codex/skills/implementation-showcase
ln -sfn "$HOME"/.agents/skills/cure-slack-to-instagram "$HOME"/.claude/skills/cure-slack-to-instagram
ln -sfn "$HOME"/.agents/skills/cure-slack-to-instagram "$HOME"/.codex/skills/cure-slack-to-instagram

echo "Done."
