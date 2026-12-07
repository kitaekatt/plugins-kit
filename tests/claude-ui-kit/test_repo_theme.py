"""Tests for hooks/repo-theme.ts: the per-repo desktop theme's config parser
and palette.

The module is pure TypeScript with no imports, so node runs it directly under
its own type stripping. Run: uv run --extra dev pytest tests/claude-ui-kit/test_repo_theme.py
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "plugins" / "claude-ui-kit" / "hooks"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _node(body: str):
    """Run an ES module body with repo-theme and make-colors imported; return its JSON output."""
    script = (
        f"import * as rt from {json.dumps((HOOKS / 'repo-theme.ts').as_uri())}\n"
        f"import {{ makeColors }} from {json.dumps((HOOKS / 'make-colors.js').as_uri())}\n"
        f"{body}\n"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def _parse(text: str):
    return _node(
        "try { console.log(JSON.stringify({ ok: rt.parseConfig(" + json.dumps(text) + ") ?? null })) }"
        " catch (e) { console.log(JSON.stringify({ error: e.message })) }"
    )


class TestParseConfig:
    def test_reads_the_hue(self):
        assert _parse('{"theme": {"hue": 240}}') == {"ok": {"hue": 240}}

    def test_no_theme_key_means_no_theme(self):
        assert _parse('{"other": 1}') == {"ok": None}

    @pytest.mark.parametrize("text, fragment", [
        ("not json", "not valid JSON"),
        ("[]", "must hold a JSON object"),
        ('{"theme": 240}', '"theme" must be an object'),
        ('{"theme": {"hue": 360}}', '"theme.hue" must be a number'),
        ('{"theme": {"hue": -1}}', '"theme.hue" must be a number'),
        ('{"theme": {"hue": "240"}}', '"theme.hue" must be a number'),
        ('{"theme": {}}', '"theme.hue" must be a number'),
    ])
    def test_malformed_config_names_the_fault(self, text, fragment):
        result = _parse(text)
        assert "error" in result
        assert fragment in result["error"]
        assert ".claude/ui-kit.json" in result["error"]


class TestPalette:
    def test_desktop_paints_every_hue(self):
        # Desktop ignores a whole theme that makeColors reports as unpaintable,
        # so every hue a repo may choose must produce no such line.
        blocked = _node(
            "const bad = []\n"
            "for (let h = 0; h < 360; h += 5) {\n"
            "  const { problems } = makeColors({ label: 'x', only: 'dark', dark: { gray: { anchors: rt.anchorsForHue(h) } } })\n"
            "  const b = problems.filter(p => p.startsWith(\"Desktop won't paint\"))\n"
            "  if (b.length) bad.push([h, b[0]])\n"
            "}\n"
            "console.log(JSON.stringify(bad))"
        )
        assert blocked == []

    def test_page_color_follows_the_hue(self):
        # The terminal palette's hues: 240 is blue, 120 green, 0 red. The page
        # color's dominant channel must be the hue's own primary.
        pages = _node(
            "console.log(JSON.stringify([0, 120, 240].map(h => rt.anchorsForHue(h)['surface-0'])))"
        )
        channels = [[int(p[i:i + 2], 16) for i in (1, 3, 5)] for p in pages]
        for expected_index, rgb in zip((0, 1, 2), channels):
            assert max(range(3), key=lambda i: rgb[i]) == expected_index

    def test_hues_share_one_brightness(self):
        # Only the hue changes between repos: every page color sits at the same
        # OKLCH lightness, so relative luminance stays in a narrow band.
        lums = _node(
            "const lin = c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4\n"
            "const out = []\n"
            "for (let h = 0; h < 360; h += 30) {\n"
            "  const x = rt.anchorsForHue(h)['surface-0']\n"
            "  const [r, g, b] = [1, 3, 5].map(i => lin(parseInt(x.slice(i, i + 2), 16) / 255))\n"
            "  out.push(0.2126 * r + 0.7152 * g + 0.0722 * b)\n"
            "}\n"
            "console.log(JSON.stringify(out))"
        )
        assert max(lums) / min(lums) < 1.6


class TestRepoKey:
    @pytest.mark.parametrize("remote, key", [
        ("git@github.com:kitaekatt/plugins-kit.git", "kitaekatt/plugins-kit"),
        ("git@github.com:kitaekatt/codex-settings", "kitaekatt/codex-settings"),
        ("https://github.com/afterplayai/afterplay.git", "afterplayai/afterplay"),
        ("https://github.com/SpryFox/Woodworking-Game/", "spryfox/woodworking-game"),
        ("ssh://git@github.com/kitaekatt/tasks.git", "kitaekatt/tasks"),
    ])
    def test_owner_name_from_remote(self, remote, key):
        assert _node(f"console.log(JSON.stringify(rt.repoKey({json.dumps(remote)})))") == key

    @pytest.mark.parametrize("remote", [None, "", "not-a-url"])
    def test_no_key_without_an_owner_and_name(self, remote):
        assert _node(f"console.log(JSON.stringify(rt.repoKey({json.dumps(remote)}) ?? null))") is None


def _resolve(project, user, key):
    return _node(
        "try { console.log(JSON.stringify({ ok: rt.resolveTheme("
        f"{json.dumps(project)} ?? undefined, {json.dumps(user)} ?? undefined, {json.dumps(key)} ?? undefined) ?? null }})) }}"
        " catch (e) { console.log(JSON.stringify({ error: e.message })) }"
    )


USER = '{"repos": {"kitaekatt/plugins-kit": {"theme": {"hue": 240}}}}'


class TestResolveTheme:
    def test_user_level_entry_applies(self):
        assert _resolve(None, USER, "kitaekatt/plugins-kit") == {"ok": {"hue": 240}}

    def test_project_file_wins_over_user_level(self):
        assert _resolve('{"theme": {"hue": 10}}', USER, "kitaekatt/plugins-kit") == {"ok": {"hue": 10}}

    def test_project_file_without_theme_falls_back_to_user_level(self):
        assert _resolve('{"other": 1}', USER, "kitaekatt/plugins-kit") == {"ok": {"hue": 240}}

    def test_repo_missing_from_user_level_gets_no_theme(self):
        assert _resolve(None, USER, "kitaekatt/env-config") == {"ok": None}

    def test_no_key_gets_no_user_level_theme(self):
        assert _resolve(None, USER, None) == {"ok": None}

    def test_neither_file_gets_no_theme(self):
        assert _resolve(None, None, "kitaekatt/plugins-kit") == {"ok": None}

    @pytest.mark.parametrize("user, fragment", [
        ('{"repos": []}', '"repos" must be an object'),
        ('{"repos": {"kitaekatt/plugins-kit": {"theme": {"hue": 400}}}}', '"theme.hue" must be a number'),
    ])
    def test_malformed_user_config_names_the_fault(self, user, fragment):
        result = _resolve(None, user, "kitaekatt/plugins-kit")
        assert fragment in result["error"]
        assert "~/.claude/ui-kit.json" in result["error"]
