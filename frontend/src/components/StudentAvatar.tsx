import { cn } from "cn"
import { getInitials } from "@/lib/format"

export function StudentAvatar({
  name,
  size = "md",
  className,
}: {
  name: string
  size?: "sm" | "md" | "lg"
  className?: string
}) {
  const sizeClasses =
    size === "sm"
      ? "size-8 text-[10px]"
      : size === "lg"
        ? "size-14 text-base"
        : "size-10 text-xs"

  return (
    <div
      aria-hidden
      className={cn(
        "flex shrink-0 select-none items-center justify-center rounded-full bg-gradient-to-br from-[#214266] to-[#0e2438] font-bold text-[#e3c15c] ring-1 ring-white/20",
        sizeClasses,
        className,
      )}
    >
      {getInitials(name)}
    </div>
  )
}

export default StudentAvatar
