import * as React from "react"
import { Popover as PopoverPrimitive } from "radix-ui"
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react"
import { cn } from "cn"

import { Input } from "@/components/ui/input"
import { isValidDateInput, todayInputValue } from "@/lib/format"

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
]

const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"]

function pad(value: number): string {
  return String(value).padStart(2, "0")
}

function toDateValue(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, "0")}-${pad(month)}-${pad(day)}`
}

function parseDateValue(
  value: string,
): { year: number; month: number; day: number } | null {
  if (!isValidDateInput(value)) return null
  const [year, month, day] = value.split("-").map(Number)
  return { year, month, day }
}

const navButtonClass =
  "inline-flex size-8 items-center justify-center rounded-md text-foreground/70 transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-40"

const selectClass =
  "h-8 rounded-md border border-input bg-popover px-1.5 text-sm text-popover-foreground outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/50"

type DateInputProps = Omit<
  React.ComponentProps<typeof Input>,
  "type" | "value" | "defaultValue" | "onChange" | "min" | "max"
> & {
  value: string
  onChange: (value: string) => void
  min?: string
  max?: string
}

function initialViewDate(value: string): { year: number; month: number } {
  const parsed = parseDateValue(value) ?? parseDateValue(todayInputValue())
  if (parsed) return { year: parsed.year, month: parsed.month }
  const now = new Date()
  return { year: now.getFullYear(), month: now.getMonth() + 1 }
}

function DateInput({
  value,
  onChange,
  min,
  max,
  disabled,
  className,
  placeholder = "YYYY-MM-DD",
  ...props
}: DateInputProps) {
  const [open, setOpen] = React.useState(false)
  const containerRef = React.useRef<HTMLDivElement>(null)
  const [viewYear, setViewYear] = React.useState(
    () => initialViewDate(value).year,
  )
  const [viewMonth, setViewMonth] = React.useState(
    () => initialViewDate(value).month,
  )

  function handleOpenChange(nextOpen: boolean) {
    if (disabled) return
    setOpen(nextOpen)
    if (nextOpen) {
      const focusDate =
        parseDateValue(value) ?? parseDateValue(todayInputValue())
      if (focusDate) {
        setViewYear(focusDate.year)
        setViewMonth(focusDate.month)
      }
    }
  }

  function changeMonth(delta: number) {
    let nextMonth = viewMonth + delta
    let nextYear = viewYear
    if (nextMonth < 1) {
      nextMonth = 12
      nextYear -= 1
    } else if (nextMonth > 12) {
      nextMonth = 1
      nextYear += 1
    }
    setViewMonth(nextMonth)
    setViewYear(nextYear)
  }

  function isOutOfRange(candidate: string): boolean {
    if (min && candidate < min) return true
    if (max && candidate > max) return true
    return false
  }

  function selectDate(candidate: string) {
    if (isOutOfRange(candidate)) return
    onChange(candidate)
    setOpen(false)
  }

  const today = todayInputValue()
  const currentYear = new Date().getFullYear()
  const firstYear = Math.min(1900, viewYear)
  const lastYear = Math.max(currentYear + 5, viewYear)
  const years: number[] = []
  for (let year = lastYear; year >= firstYear; year -= 1) {
    years.push(year)
  }

  const firstWeekday = new Date(viewYear, viewMonth - 1, 1).getDay()
  const daysInMonth = new Date(viewYear, viewMonth, 0).getDate()
  const cells: Array<number | null> = [
    ...Array.from({ length: firstWeekday }, () => null),
    ...Array.from({ length: daysInMonth }, (_, index) => index + 1),
  ]
  while (cells.length % 7 !== 0) cells.push(null)

  return (
    <div ref={containerRef} className="relative w-full">
      <Input
        {...props}
        id={props.id}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        placeholder={placeholder}
        maxLength={10}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onClick={() => {
          if (!disabled) setOpen(true)
        }}
        disabled={disabled}
        className={cn("pr-10", className)}
      />
      <PopoverPrimitive.Root open={open} onOpenChange={handleOpenChange}>
        <PopoverPrimitive.Trigger asChild>
          <button
            type="button"
            aria-label="Open calendar"
            title="Open calendar"
            disabled={disabled}
            className="absolute top-1/2 right-1 z-10 inline-flex size-8 -translate-y-1/2 items-center justify-center rounded-md border border-input bg-card text-foreground shadow-sm transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
          >
            <CalendarDays className="size-4" aria-hidden="true" />
          </button>
        </PopoverPrimitive.Trigger>
        <PopoverPrimitive.Portal>
          <PopoverPrimitive.Content
            align="start"
            sideOffset={6}
            collisionPadding={12}
            onOpenAutoFocus={(event) => event.preventDefault()}
            onInteractOutside={(event) => {
              if (
                event.target instanceof Node &&
                containerRef.current?.contains(event.target)
              ) {
                event.preventDefault()
              }
            }}
            className="z-50 w-[19rem] rounded-xl border border-border bg-popover p-3 text-popover-foreground shadow-xl outline-none data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95"
          >
            <div className="mb-3 flex items-center justify-between gap-1">
              <button
                type="button"
                aria-label="Previous month"
                className={navButtonClass}
                onClick={() => changeMonth(-1)}
              >
                <ChevronLeft className="size-4" />
              </button>
              <div className="flex items-center gap-1">
                <select
                  aria-label="Month"
                  className={selectClass}
                  value={viewMonth}
                  onChange={(event) =>
                    setViewMonth(Number(event.target.value))
                  }
                >
                  {MONTH_NAMES.map((name, index) => (
                    <option key={name} value={index + 1}>
                      {name}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Year"
                  className={selectClass}
                  value={viewYear}
                  onChange={(event) =>
                    setViewYear(Number(event.target.value))
                  }
                >
                  {years.map((year) => (
                    <option key={year} value={year}>
                      {year}
                    </option>
                  ))}
                </select>
              </div>
              <button
                type="button"
                aria-label="Next month"
                className={navButtonClass}
                onClick={() => changeMonth(1)}
              >
                <ChevronRight className="size-4" />
              </button>
            </div>

            <div className="grid grid-cols-7 gap-1 text-center text-[0.7rem] font-medium text-muted-foreground">
              {WEEKDAYS.map((weekday) => (
                <div key={weekday} className="py-1">
                  {weekday}
                </div>
              ))}
            </div>

            <div className="mt-1 grid grid-cols-7 gap-1">
              {cells.map((day, index) => {
                if (day === null) {
                  return <div key={`blank-${index}`} className="size-9" />
                }
                const candidate = toDateValue(viewYear, viewMonth, day)
                const isSelected = candidate === value
                const isToday = candidate === today
                const outOfRange = isOutOfRange(candidate)
                return (
                  <button
                    key={candidate}
                    type="button"
                    aria-label={candidate}
                    aria-pressed={isSelected}
                    disabled={outOfRange}
                    onClick={() => selectDate(candidate)}
                    className={cn(
                      "inline-flex size-9 items-center justify-center rounded-lg text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
                      !outOfRange && "hover:bg-muted",
                      isSelected
                        ? "bg-primary font-medium text-primary-foreground hover:bg-primary/90"
                        : isToday && "ring-1 ring-ring ring-inset",
                      outOfRange && "pointer-events-none opacity-35",
                    )}
                  >
                    {day}
                  </button>
                )
              })}
            </div>

            <div className="mt-3 flex items-center justify-between border-t border-border pt-2">
              <button
                type="button"
                disabled={isOutOfRange(today)}
                onClick={() => selectDate(today)}
                className="rounded-md px-2 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-40"
              >
                Today
              </button>
              <span className="text-xs text-muted-foreground">YYYY-MM-DD</span>
            </div>
          </PopoverPrimitive.Content>
        </PopoverPrimitive.Portal>
      </PopoverPrimitive.Root>
    </div>
  )
}

export { DateInput }
