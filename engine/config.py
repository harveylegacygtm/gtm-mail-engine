"""Load and validate campaign.yaml.

Everything that can be wrong with a campaign is caught HERE, before a single
row is processed or a single API credit is spent. A run that is going to fail
should fail in the first second, not after twenty minutes of enrichment.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

VALID_SOURCE_MODES = {'manual', 'api', 'cli'}
VALID_METHODS = {
    'derived',            # from the source row (first name, company, ...)
    'derived_from_zip',   # city/state looked up from the ZIP
    'from_column',        # copy a source column straight through
    'static',             # the same value on every piece
    'web_search',         # researched per row -- needs Claude Code
    'llm',                # judged per row -- needs Claude Code
}
RESEARCH_METHODS = {'web_search', 'llm'}

# Fields the pipeline can always provide, so copy may reference them freely.
BUILT_IN_TOKENS = {
    'name', 'first_name', 'last_name', 'company', 'title', 'city', 'state',
    'zip', 'street', 'email', 'domain',
}


class ConfigError(Exception):
    """Raised for any campaign.yaml problem. The message is the fix."""


@dataclass
class Campaign:
    raw: dict
    path: str
    warnings: list[str] = field(default_factory=list)

    # convenience accessors -------------------------------------------------
    @property
    def name(self) -> str:
        return str(self.raw.get('campaign', 'campaign'))

    @property
    def volume(self) -> int | None:
        value = self.raw.get('volume')
        return int(value) if value else None

    @property
    def volume_is_ceiling(self) -> bool:
        return str(self.raw.get('volume_is', 'target')).lower() == 'ceiling'

    @property
    def source(self) -> dict:
        return self.raw.get('source', {}) or {}

    @property
    def icp(self) -> dict:
        return self.raw.get('icp', {}) or {}

    @property
    def buyer_role(self) -> str:
        return str((self.raw.get('buyer', {}) or {}).get('role', 'decision maker'))

    @property
    def penalize_scope(self) -> list[str]:
        return (self.raw.get('buyer', {}) or {}).get('penalize_scope', []) or []

    @property
    def geography(self) -> dict:
        return self.raw.get('geography', {}) or {}

    @property
    def dedupe(self) -> dict:
        return self.raw.get('dedupe', {}) or {}

    @property
    def suppression(self) -> dict:
        return self.raw.get('suppression', {}) or {}

    @property
    def variables(self) -> list[dict]:
        return self.raw.get('variables', []) or []

    @property
    def copy(self) -> dict:
        return self.raw.get('copy', {}) or {}

    @property
    def columns(self) -> dict:
        return self.raw.get('columns', {}) or {}

    @property
    def on_failure(self) -> str:
        return str(self.raw.get('on_failure', 'hold')).lower()

    @property
    def research_variables(self) -> list[dict]:
        return [v for v in self.variables
                if v.get('method') in RESEARCH_METHODS]


def _validate(raw: dict, path: str) -> list[str]:
    warnings: list[str] = []

    if not raw.get('campaign'):
        raise ConfigError("campaign.yaml needs a 'campaign:' name")

    # ---- source -----------------------------------------------------------
    source = raw.get('source') or {}
    mode = str(source.get('mode', '')).lower()
    if mode not in VALID_SOURCE_MODES:
        raise ConfigError(
            f"source.mode must be one of {sorted(VALID_SOURCE_MODES)}, "
            f"got {source.get('mode')!r}. Use 'manual' if you export a CSV "
            f"yourself.")
    if mode == 'manual':
        target = source.get('file')
        if not target:
            raise ConfigError("source.mode is 'manual' so source.file is required")
        if not os.path.exists(target):
            raise ConfigError(f'source.file does not exist: {target}')
    if mode == 'api':
        if not source.get('provider'):
            raise ConfigError("source.mode is 'api' so source.provider is required")
        auth = str(source.get('auth', ''))
        if auth.startswith('env:'):
            var = auth.split(':', 1)[1]
            if not os.environ.get(var):
                raise ConfigError(
                    f'source.auth points at ${var} but that environment '
                    f'variable is not set. Export it, or switch to '
                    f"source.mode: manual.")
        elif auth:
            warnings.append('source.auth holds a literal value. Prefer '
                            "'env:VAR_NAME' so keys stay out of the repo.")
    if mode == 'cli' and not source.get('command'):
        raise ConfigError("source.mode is 'cli' so source.command is required")

    # ---- variables --------------------------------------------------------
    seen: set[str] = set()
    for variable in raw.get('variables', []) or []:
        name = variable.get('name')
        if not name:
            raise ConfigError('every entry under variables: needs a name')
        if name in seen:
            raise ConfigError(f'variable {name!r} is defined twice')
        seen.add(name)

        method = variable.get('method')
        if method not in VALID_METHODS:
            raise ConfigError(
                f'variable {name!r} has method {method!r}; valid methods are '
                f'{sorted(VALID_METHODS)}')

        required = bool(variable.get('required', False))
        has_fallback = variable.get('fallback') not in (None, '')

        # The rule that keeps holes off printed mail.
        if not required and not has_fallback:
            raise ConfigError(
                f"variable {name!r} is optional but declares no fallback. An "
                f"unresolved optional variable would print an empty gap on a "
                f"physical piece. Either add fallback: \"...\" or set "
                f"required: true so the row is held instead.")
        if required and has_fallback:
            warnings.append(
                f'variable {name!r} is required AND has a fallback; the '
                f'fallback will never be used.')
        if method in RESEARCH_METHODS and not variable.get('question'):
            raise ConfigError(
                f"variable {name!r} uses method {method!r} and needs a "
                f"'question:' describing what to find out.")

    # ---- copy -------------------------------------------------------------
    from engine import render as render_mod

    available = BUILT_IN_TOKENS | seen
    missing = render_mod.undefined_tokens(raw.get('copy', {}) or {}, available)
    if missing:
        raise ConfigError(
            f'your copy uses {{{{{", ".join(sorted(missing))}}}}} but nothing '
            f'defines those. Add them under variables:, or correct the '
            f'spelling. Available: {", ".join(sorted(available))}')

    if not (raw.get('copy') or {}):
        warnings.append('no copy: block, so the merge check will be skipped.')

    # ---- suppression ------------------------------------------------------
    for target in (raw.get('suppression', {}) or {}).get('files', []) or []:
        if not os.path.exists(target):
            raise ConfigError(f'suppression file does not exist: {target}')

    if raw.get('on_failure', 'hold') not in ('hold', 'ship', 'stop'):
        raise ConfigError("on_failure must be 'hold', 'ship' or 'stop'")

    return warnings


def load(path: str = 'campaign.yaml') -> Campaign:
    if not os.path.exists(path):
        raise ConfigError(
            f'{path} not found. Copy campaign.example.yaml to campaign.yaml '
            f'and edit it, or ask Claude to build one for you.')
    with open(path, encoding='utf-8') as handle:
        raw = yaml.safe_load(handle) or {}
    warnings = _validate(raw, path)
    return Campaign(raw=raw, path=path, warnings=warnings)
