const DATE_INPUT_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/

function pad(value: number): string {
  return String(value).padStart(2, "0")
}

export function isValidDateInput(value: string): boolean {
  const match = DATE_INPUT_PATTERN.exec(value)
  if (!match) return false

  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  if (month < 1 || month > 12 || day < 1 || day > 31) return false

  const date = new Date(year, month - 1, day)
  return (
    date.getFullYear() === year &&
    date.getMonth() === month - 1 &&
    date.getDate() === day
  )
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "-"

  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value.trim())
  if (!match) return value

  return `${match[1]}-${match[2]}-${match[3]}`
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "-"

  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)
  const isDateTime = value.includes("T") || value.includes(" ")

  // The API stores UTC. If a value arrives without an offset, tell the
  // browser it is UTC so it is not mistaken for local time.
  let normalized = value
  if (isDateTime && !hasTimezone) {
    normalized = `${normalized.replace(" ", "T")}Z`
  }

  const date = new Date(normalized)
  if (Number.isNaN(date.getTime())) return value

  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(
    date.getDate(),
  )} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function titleCase(value: string | null | undefined): string {
  if (!value) return "-"
  return value.replace(/\b\w/g, (character) => character.toUpperCase())
}

export function getInitials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return "?"
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
}

export function todayInputValue(): string {
  const now = new Date()
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}
