export function formatDate(value: string | null | undefined): string {
  if (!value) return "-"

  const [year, month, day] = value.split("-").map(Number)
  if (!year || !month || !day) return value

  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
  }).format(new Date(year, month - 1, day))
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

  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date)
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
  const month = String(now.getMonth() + 1).padStart(2, "0")
  const day = String(now.getDate()).padStart(2, "0")
  return `${now.getFullYear()}-${month}-${day}`
}
