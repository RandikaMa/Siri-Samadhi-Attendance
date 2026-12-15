import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react"
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { cn } from "cn"

type ToastVariant = "success" | "error" | "info"

type ToastInput = {
  title: string
  description?: string
  variant?: ToastVariant
}

type ToastItem = ToastInput & {
  id: number
  variant: ToastVariant
}

type ToastContextValue = {
  toast: (input: ToastInput) => void
}

const ToastContext = createContext<ToastContextValue | undefined>(undefined)

let nextToastId = 0

const icons = {
  success: CheckCircle2,
  error: AlertCircle,
  info: Info,
}

const iconClasses: Record<ToastVariant, string> = {
  success: "text-emerald-600",
  error: "text-destructive",
  info: "text-sky-600",
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((item) => item.id !== id))
  }, [])

  const toast = useCallback(
    (input: ToastInput) => {
      const id = ++nextToastId
      setToasts((current) => [
        ...current,
        { ...input, id, variant: input.variant ?? "info" },
      ])
      window.setTimeout(() => dismiss(id), 5000)
    },
    [dismiss],
  )

  const value = useMemo(() => ({ toast }), [toast])

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        className="pointer-events-none fixed right-4 bottom-4 z-[100] flex w-full max-w-sm flex-col gap-2"
        aria-live="polite"
      >
        {toasts.map((item) => {
          const Icon = icons[item.variant]
          return (
            <Alert
              key={item.id}
              variant={item.variant === "error" ? "destructive" : "default"}
              className="pointer-events-auto bg-popover pr-10 shadow-lg ring-1 ring-foreground/10"
            >
              <Icon className={cn("mt-0.5", iconClasses[item.variant])} />
              <AlertTitle>{item.title}</AlertTitle>
              {item.description && (
                <AlertDescription>{item.description}</AlertDescription>
              )}
              <button
                type="button"
                onClick={() => dismiss(item.id)}
                className="absolute top-2 right-2 rounded-md p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                aria-label="Dismiss notification"
              >
                <X className="size-3.5" />
              </button>
            </Alert>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  const context = useContext(ToastContext)
  if (!context) {
    throw new Error("useToast must be used within a ToastProvider")
  }
  return context
}
