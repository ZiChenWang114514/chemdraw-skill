"""Where each coding agent keeps its Skills: the one list the installer and `cdx.py doctor` share."""
from pathlib import Path

# Skill folders per agent: (user scope relative to the home folder, project scope).
# `agents` is the shared Agent Skills folder that most agents read in addition to their own.
AGENTS = {
    'claude': ('.claude/skills', '.claude/skills'),
    'agents': ('.agents/skills', '.agents/skills'),
    'gemini': ('.gemini/skills', '.gemini/skills'),
    'copilot': ('.copilot/skills', '.github/skills'),
    'cursor': ('.cursor/skills', '.cursor/skills'),
    'opencode': ('.config/opencode/skills', '.opencode/skills'),
    'kimi': ('.kimi-code/skills', '.kimi-code/skills'),
    'pi': ('.pi/agent/skills', '.pi/skills'),
}
AGENT_ALIASES = {
    'codex': ('.agents/skills', '.agents/skills'),
    'antigravity': ('.gemini/antigravity/skills', '.agent/skills'),
    'windsurf': ('.codeium/windsurf/skills', '.windsurf/skills'),
    'cline': ('.cline/skills', '.cline/skills'),
    'roo': ('.roo/skills', '.roo/skills'),
    'goose': ('.config/goose/skills', '.goose/skills'),
    'trae': ('.trae/skills', '.trae/skills'),
    'kiro': ('.kiro/skills', '.kiro/skills'),
    'aider': ('.aider/skills', '.aider/skills'),
    'amp': ('.config/agents/skills', '.agents/skills'),
    'qwen': ('.qwen/skills', '.qwen/skills'),
    'continue': ('.continue/skills', '.continue/skills'),
    'zed': ('.zed/skills', '.zed/skills'),
    'openhands': ('.openhands/skills', '.openhands/skills'),
    'zcode': ('.zcode/skills', '.zcode/skills'),
    'dsh': ('.dsh/skills', '.dsh/skills'),
    'qoder': ('.qoder/skills', '.qoder/skills'),
    'codebuddy': ('.codebuddy/skills', '.codebuddy/skills'),
    'lingma': ('.lingma/skills', '.lingma/skills'),
    'comate': ('.comate/skills', '.comate/skills'),
    'bailian': ('.bailian/skills', '.bailian/skills'),
    'codegeex': ('.codegeex/skills', '.codegeex/skills'),
}
ALL_AGENTS = {**AGENTS, **AGENT_ALIASES}
# Second user folder of an agent, used when the named parent folder exists.
VARIANT_SKILL_DIRS = {
    'qoder': ('.qoder-cn', '.qoder-cn/skills'),
    'trae': ('.trae-cn', '.trae-cn/skills'),
    'codebuddy': ('.workbuddy', '.workbuddy/connectors/skills'),
}
# User folders of earlier releases; an agent may still read a copy left there.
LEGACY_SKILL_DIRS = ('.codex/skills', '.kimi/skills', '.windsurf/skills')


def installed_copies(home, name='chemdraw'):
    """Every Skill folder `name` under `home`: the listed folders, then any other ~/.<agent>/skills."""
    home = Path(home)
    listed = [folders[0] for folders in ALL_AGENTS.values()]
    listed += [folder for _parent, folder in VARIANT_SKILL_DIRS.values()]
    candidates = [home / rel / name for rel in (*listed, *LEGACY_SKILL_DIRS)]
    for pattern in ('.*/skills', '.*/agent/skills'):
        candidates += sorted(folder / name for folder in home.glob(pattern))
    return [folder for folder in dict.fromkeys(candidates) if (folder / 'SKILL.md').is_file()]
