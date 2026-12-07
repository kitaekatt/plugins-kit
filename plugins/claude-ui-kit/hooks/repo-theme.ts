// Per-repo desktop theme: parse the repo's config and derive the dark palette.
// Pure, with no imports, so tests run it under node's own type stripping.
//
// The palette follows the fleet's terminal-color pattern: only the hue changes
// from repo to repo; lightness and saturation are the same for every repo.
// Hues are given in HSL degrees, as in ~/.claude/config/terminal-colors.yaml,
// and drawn at a fixed OKLCH lightness and chroma, so every hue looks equally
// bright (HSL lightness 20% makes green and yellow far brighter than blue,
// and Desktop then refuses to paint them).

/** The project config file, relative to the repository root. Wins over the user file. */
export const CONFIG_PATH = '.claude/ui-kit.json'
/** The user config file, in the Claude config directory, keyed by repository `owner/name`. */
export const USER_CONFIG_NAME = 'ui-kit.json'
const USER_LABEL = '~/.claude/ui-kit.json'

/** OKLCH lightness of the page (surface-0); each later surface is a step lighter. */
export const SURFACE_LIGHTNESS = [0.26, 0.29, 0.32, 0.34] as const
/** OKLCH chroma of the surfaces; reduced per hue only where sRGB can't hold it. */
export const SURFACE_CHROMA = 0.12

export type RepoTheme = { hue: number }

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v)

function parseJsonObject(text: string, label: string): Record<string, unknown> {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch (error) {
    throw new Error(`${label} is not valid JSON: ${(error as Error).message}`)
  }
  if (!isObject(data)) throw new Error(`${label} must hold a JSON object`)
  return data
}

/** A `{"theme": {"hue": N}}` block's theme, or undefined when it sets none. */
function themeOf(block: Record<string, unknown>, label: string): RepoTheme | undefined {
  const theme = block.theme
  if (theme === undefined) return undefined
  if (!isObject(theme)) throw new Error(`${label}: "theme" must be an object such as {"hue": 240}`)
  const hue = theme.hue
  if (typeof hue !== 'number' || !Number.isFinite(hue) || hue < 0 || hue >= 360) {
    throw new Error(`${label}: "theme.hue" must be a number from 0 to under 360, got ${JSON.stringify(hue)}`)
  }
  return { hue }
}

/**
 * Parses the project config text. Answers the theme, or undefined when the file
 * sets none. Throws with a message naming the fault for anything malformed.
 */
export function parseConfig(text: string): RepoTheme | undefined {
  return themeOf(parseJsonObject(text, CONFIG_PATH), CONFIG_PATH)
}

/** The theme the user config gives the repository `key`, or undefined. */
export function parseUserConfig(text: string, key: string): RepoTheme | undefined {
  const data = parseJsonObject(text, USER_LABEL)
  const repos = data.repos
  if (repos === undefined) return undefined
  if (!isObject(repos)) throw new Error(`${USER_LABEL}: "repos" must be an object keyed by "owner/name"`)
  const entry = repos[key]
  if (entry === undefined) return undefined
  if (!isObject(entry)) throw new Error(`${USER_LABEL}: "repos.${key}" must be an object such as {"theme": {"hue": 240}}`)
  return themeOf(entry, `${USER_LABEL} repos.${key}`)
}

/**
 * The repository's `owner/name`, lowercased, from its origin remote URL (scp-style,
 * ssh:// or https://, with or without .git). Undefined when the URL has no two
 * trailing path segments. This key is the same on every machine and worktree.
 */
export function repoKey(remote: string | null | undefined): string | undefined {
  if (!remote) return undefined
  const path = remote.trim().replace(/\/+$/, '').replace(/\.git$/i, '')
  const match = /[:/]([^/:]+)\/([^/:]+)$/.exec(path)
  if (match === null) return undefined
  return `${match[1]}/${match[2]}`.toLowerCase()
}

/**
 * The theme a session shows: the project file's when it sets one, else the user
 * file's entry for this repository. Undefined text means the file is absent.
 */
export function resolveTheme(
  projectText: string | undefined,
  userText: string | undefined,
  key: string | undefined,
): RepoTheme | undefined {
  const project = projectText === undefined ? undefined : parseConfig(projectText)
  if (project !== undefined) return project
  if (userText === undefined || key === undefined) return undefined
  return parseUserConfig(userText, key)
}

const toLinear = (c: number): number => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
const toGamma = (c: number): number => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055)

function oklabHueOf(rgb: [number, number, number]): number {
  const [r, g, b] = rgb.map(toLinear)
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s
  const bb = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s
  return Math.atan2(bb, a)
}

function oklabToRgb(L: number, a: number, b: number): [number, number, number] {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ].map(toGamma) as [number, number, number]
}

/** The fully saturated sRGB color at an HSL hue. */
function hslPure(hue: number): [number, number, number] {
  const f = (n: number): number => {
    const k = (n + hue / 30) % 12
    return 0.5 - 0.5 * Math.max(-1, Math.min(k - 3, 9 - k, 1))
  }
  return [f(0), f(8), f(4)]
}

/** Six-digit hex at OKLCH (L, C, hue in radians), chroma reduced until it fits sRGB. */
export function oklchHex(L: number, C: number, hueRadians: number): string {
  for (let c = C; c >= 0; c -= 0.002) {
    const rgb = oklabToRgb(L, c * Math.cos(hueRadians), c * Math.sin(hueRadians))
    if (rgb.every(v => v >= -1e-4 && v <= 1 + 1e-4)) {
      return '#' + rgb.map(v => Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, '0')).join('')
    }
  }
  throw new Error(`no sRGB color at OKLCH lightness ${L}`)
}

export type Anchors = {
  'surface-0': string
  'surface-1': string
  'surface-2': string
  'surface-3': string
  'text-primary': string
  'text-secondary': string
  'text-muted': string
}

/** The dark-mode gray anchors for a repo hue (HSL degrees). */
export function anchorsForHue(hue: number): Anchors {
  const h = oklabHueOf(hslPure(hue))
  const [s0, s1, s2, s3] = SURFACE_LIGHTNESS.map(L => oklchHex(L, SURFACE_CHROMA, h))
  return {
    'surface-0': s0,
    'surface-1': s1,
    'surface-2': s2,
    'surface-3': s3,
    'text-primary': '#ffffff',
    'text-secondary': oklchHex(0.9, 0.03, h),
    'text-muted': oklchHex(0.8, 0.04, h),
  }
}
