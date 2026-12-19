import { useState } from "react"
import { cn } from "cn"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuItem,
  SidebarSeparator,
} from "@/components/ui/sidebar"
import { useLocation, useNavigate } from "react-router-dom"
import { useAuth } from "@/context/auth-context"
import { useSystemStatus } from "@/hooks/use-system-status"
import { changeDesktopServer, useDesktopClient } from "@/lib/desktop"
import { getSyncPresentation, TONE_DOT_CLASS } from "@/lib/system-status"
import {
  LayoutDashboard,
  ClipboardList,
  GraduationCap,
  Settings,
  LogOut,
  Activity,
  LifeBuoy,
  Server,
  ShieldCheck,
} from "lucide-react"

const navItems = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/attendance", label: "Attendance", icon: ClipboardList },
  { href: "/students", label: "Students", icon: GraduationCap },
  { href: "/system", label: "System & Sync", icon: Activity },
  { href: "/settings", label: "Settings", icon: Settings },
] as const

function initialsOf(email: string | undefined) {
  if (!email) return "?"
  const name = email.split("@")[0].replace(/[._-]+/g, " ").trim()
  const parts = name.split(" ").filter(Boolean)
  if (parts.length === 0) return email[0]?.toUpperCase() ?? "?"
  return parts
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("")
}

export function AppSidebar() {
  const { user, logout: authLogout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const activePath = location.pathname
  const isDesktop = useDesktopClient()
  const [changingServer, setChangingServer] = useState(false)
  const {
    status: systemStatus,
    error: systemError,
    loading: systemLoading,
  } = useSystemStatus(20000)
  const syncInfo = systemError && !systemStatus
    ? {
        label: "Local server unreachable",
        detail: systemError,
        tone: "danger" as const,
      }
    : getSyncPresentation(systemStatus)

  function isActive(href: string) {
    return activePath === href || activePath.startsWith(`${href}/`)
  }

  function handleLogout() {
    authLogout()
  }

  async function handleChangeServer() {
    setChangingServer(true)
    const changed = await changeDesktopServer()
    if (!changed) {
      setChangingServer(false)
      window.alert(
        "Could not open the server settings. Close and reopen the app, then try again."
      )
    }
  }

  return (
    <Sidebar
      className="border-r border-white/10 text-sidebar-foreground"
      style={{
        background:
          "linear-gradient(168deg, #10253c 0%, #0a1a2b 45%, #030c16 100%)",
      }}
    >
      {/* Brand */}
      <SidebarHeader className="px-5 pt-6 pb-5 border-b border-white/10">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-[#ecd878] via-[#c9a227] to-[#8a6d10] shadow-[0_6px_18px_-4px_rgba(201,162,39,0.55),inset_0_1px_1px_rgba(255,255,255,0.6)]">
            <ShieldCheck className="size-6 text-[#0e2438]" strokeWidth={2.25} />
          </div>
          <div className="min-w-0">
            <p className="text-[15px] font-bold leading-tight tracking-tight text-white">
              Siri Samadhi
            </p>
            <p className="whitespace-nowrap text-[9px] font-semibold uppercase tracking-[0.18em] text-[#c9a227]">
              Dhamma School · Kandy
            </p>
          </div>
        </div>
      </SidebarHeader>

      <SidebarContent className="pb-4">
        <SidebarGroup className="px-3 pt-5">
          <SidebarGroupLabel className="px-3 pb-2 text-[10px] font-bold uppercase tracking-[0.22em] text-white/35">
            Menu
          </SidebarGroupLabel>
          <SidebarMenu className="gap-1.5">
            {navItems.map((item) => {
              const Icon = item.icon
              const itemIsActive = isActive(item.href)
              return (
                <SidebarMenuItem key={item.href}>
                  <button
                    onClick={() => navigate(item.href)}
                    aria-current={itemIsActive ? "page" : undefined}
                    className={cn(
                      "group relative w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all duration-200",
                      itemIsActive
                        ? "bg-gradient-to-r from-[#e3c15c] via-[#c9a227] to-[#a8842a] text-[#0e2438] shadow-[0_10px_24px_-10px_rgba(201,162,39,0.65)]"
                        : "text-white/65 hover:bg-white/[0.06] hover:text-white"
                    )}
                  >
                    <Icon
                      className={cn(
                        "size-[18px] shrink-0 transition-transform duration-200",
                        itemIsActive
                          ? "text-[#0e2438]"
                          : "text-white/55 group-hover:scale-110 group-hover:text-[#e3c15c]"
                      )}
                      strokeWidth={itemIsActive ? 2.25 : 1.75}
                    />
                    <span className="tracking-tight">{item.label}</span>
                    {itemIsActive && (
                      <span className="ml-auto h-1.5 w-1.5 rounded-full bg-[#0e2438]" />
                    )}
                  </button>
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarSeparator className="my-4 mx-5 bg-white/10" />

        <SidebarGroup className="px-3">
          <SidebarGroupLabel className="px-3 pb-2 text-[10px] font-bold uppercase tracking-[0.22em] text-white/35">
            Support
          </SidebarGroupLabel>
          <SidebarMenu>
            <SidebarMenuItem>
              <button
                onClick={() => navigate("/help")}
                className={cn(
                  "group w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors duration-200",
                  isActive("/help")
                    ? "bg-white/[0.07] text-white"
                    : "text-white/65 hover:bg-white/[0.06] hover:text-white"
                )}
              >
                <LifeBuoy className="size-[18px] shrink-0 text-white/55 transition-colors group-hover:text-[#e3c15c]" strokeWidth={1.75} />
                <span className="tracking-tight">Help &amp; Support</span>
              </button>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter className="border-t border-white/10 px-4 py-4">
        <button
          type="button"
          onClick={() => navigate("/system")}
          title={syncInfo.detail}
          className={cn(
            "mb-3 flex w-full items-center gap-2.5 rounded-xl border border-white/10 bg-white/[0.04] px-3 py-2 text-left text-xs transition-colors hover:border-[#c9a227]/40 hover:bg-[#c9a227]/10",
            isActive("/system") && "border-[#c9a227]/50 bg-[#c9a227]/10"
          )}
        >
          <span
            className={cn(
              "relative flex size-2 shrink-0 rounded-full",
              TONE_DOT_CLASS[syncInfo.tone],
              !systemLoading &&
                (syncInfo.tone === "success" || syncInfo.tone === "info") &&
                "shadow-[0_0_0_3px_rgba(52,211,153,0.12)]"
            )}
            aria-hidden
          />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-semibold text-white/85">
              {systemLoading && !systemStatus ? "Checking system…" : syncInfo.label}
            </span>
            {systemStatus && systemStatus.sync.pending_changes > 0 && (
              <span className="block truncate text-[10px] text-white/45">
                {systemStatus.sync.pending_changes} change
                {systemStatus.sync.pending_changes === 1 ? "" : "s"} waiting
              </span>
            )}
          </span>
        </button>
        <div className="rounded-2xl bg-white/[0.05] p-3 ring-1 ring-white/10">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#e3c15c] to-[#a8842a] text-xs font-bold text-[#0e2438]">
              {initialsOf(user?.email)}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-white">
                {user?.email ?? "Guest"}
              </p>
              <p className="text-[10px] uppercase tracking-[0.16em] text-[#c9a227]">
                {user?.role === "staff" ? "Staff" : "Administrator"}
              </p>
            </div>
          </div>
          {isDesktop && (
            <button
              type="button"
              onClick={handleChangeServer}
              disabled={changingServer}
              className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs font-semibold text-white/70 transition-all duration-200 hover:border-[#c9a227]/40 hover:bg-[#c9a227]/10 hover:text-[#e3c15c] disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Server className="size-3.5" />
              {changingServer ? "Opening server settings…" : "Change server"}
            </button>
          )}
          <button
            onClick={handleLogout}
            className={cn(
              "flex w-full items-center justify-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs font-semibold text-white/70 transition-all duration-200 hover:border-[#c9a227]/40 hover:bg-[#c9a227]/10 hover:text-[#e3c15c]",
              isDesktop ? "mt-2" : "mt-3"
            )}
          >
            <LogOut className="size-3.5" />
            Sign out
          </button>
        </div>
      </SidebarFooter>
    </Sidebar>
  )
}
