// claude-ui-kit hooks: give each repository its own desktop background color,
// read from the repo's committed .claude/ui-kit.json ({"theme": {"hue": 240}}).
// A repo without the file, or a session outside a repo, keeps the app's look.
import type { EngineInterface, Register } from 'claude-code'

import { makeColors } from './make-colors.js'
import { CONFIG_PATH, anchorsForHue, parseConfig } from './repo-theme'

async function applyRepoTheme($: EngineInterface): Promise<void> {
  const repo = await $.session.repo()
  if (repo === null || repo === undefined) return

  const path = `${repo.root}/${CONFIG_PATH}`
  if (!(await $.fs.exists(path))) return

  const theme = parseConfig(await $.fs.read(path))
  if (theme === undefined) return

  const { theme: colors, problems } = makeColors({
    label: `Repo hue ${theme.hue}`,
    only: 'dark',
    dark: { gray: { anchors: anchorsForHue(theme.hue) } },
  })
  const unpainted = problems.find(line => line.startsWith("Desktop won't paint"))
  if (unpainted !== undefined) throw new Error(unpainted)

  await $.theme.set({ colors, overrideColorScheme: 'dark' })
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    // A theme fault must never cost the person their session: say it and go on.
    try {
      await applyRepoTheme($)
    } catch (error) {
      void $.ui.toast(`claude-ui-kit theme: ${error instanceof Error ? error.message : String(error)}`)
    }
    return next(e)
  })
}
