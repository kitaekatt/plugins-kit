// claude-ui-kit hooks: give each repository its own desktop background color.
// Two config files, project first:
//   <repo>/.claude/ui-kit.json        {"theme": {"hue": 240}}
//   ~/.claude/ui-kit.json             {"repos": {"owner/name": {"theme": {"hue": 240}}}}
// A repo set in neither, or a session outside a repo, keeps the app's look.
import type { EngineInterface, Register } from 'claude-code'

import { makeColors } from './make-colors.js'
import { CONFIG_PATH, USER_CONFIG_NAME, anchorsForHue, repoKey, resolveTheme } from './repo-theme'

async function readIfPresent($: EngineInterface, path: string): Promise<string | undefined> {
  return (await $.fs.exists(path)) ? await $.fs.read(path) : undefined
}

/** The Claude config directory: CLAUDE_CONFIG_DIR, else ~/.claude. */
async function configDir($: EngineInterface): Promise<string | undefined> {
  const configured = await $.env.get('CLAUDE_CONFIG_DIR')
  if (configured) return configured
  const home = (await $.env.get('HOME')) || (await $.env.get('USERPROFILE'))
  return home ? `${home}/.claude` : undefined
}

async function applyRepoTheme($: EngineInterface): Promise<void> {
  const repo = await $.session.repo()
  if (repo === null || repo === undefined) return

  const dir = await configDir($)
  const theme = resolveTheme(
    await readIfPresent($, `${repo.root}/${CONFIG_PATH}`),
    dir === undefined ? undefined : await readIfPresent($, `${dir}/${USER_CONFIG_NAME}`),
    repoKey(repo.remote),
  )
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
