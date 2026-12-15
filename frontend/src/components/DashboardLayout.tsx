import type { ReactNode } from "react"

import { AppSidebar } from "@/components/app-sidebar"
import { SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { useAuth } from "@/context/auth-context"

type DashboardLayoutProps = {
  title: string
  description?: ReactNode
  actions?: ReactNode
  children: ReactNode
}

export function DashboardLayout({
  title,
  description,
  actions,
  children,
}: DashboardLayoutProps) {
  const { user, logout } = useAuth()

  return (
    <div className="app flex min-h-screen flex-col">
      <SidebarProvider>
        <AppSidebar />
        <main className="flex-1 min-w-0">
          <header className="sticky top-0 z-20 border-b border-white/60 bg-[#f5f6fa]/85 backdrop-blur-xl dark:border-white/5 dark:bg-[#0b1524]/80">
            <div className="mx-auto flex flex-wrap items-center justify-between gap-4 px-6 py-4 sm:px-8">
              <div className="flex min-w-0 items-center gap-3">
                <SidebarTrigger className="rounded-xl border border-border bg-card text-foreground shadow-sm hover:text-primary" />
                <div className="min-w-0">
                  <h1 className="text-xl font-bold tracking-tight text-foreground sm:text-2xl">
                    {title}
                  </h1>
                  {description && (
                    <p className="mt-0.5 truncate text-xs text-muted-foreground sm:text-sm">
                      {description}
                    </p>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-3">
                {actions}
                <button
                  type="button"
                  className="hidden text-xs font-medium text-muted-foreground transition-colors hover:text-foreground lg:inline"
                  onClick={logout}
                  title={user?.email}
                >
                  {user?.email}
                </button>
              </div>
            </div>
          </header>

          <div className="mx-auto w-full max-w-7xl px-5 py-6 sm:px-8 sm:py-7 text-left">
            {children}
          </div>
        </main>
      </SidebarProvider>
    </div>
  )
}

export default DashboardLayout
