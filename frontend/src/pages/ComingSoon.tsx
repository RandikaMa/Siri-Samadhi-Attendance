import { Link, useLocation } from "react-router-dom"
import { ArrowLeft, Construction } from "lucide-react"

import { DashboardLayout } from "@/components/DashboardLayout"
import { Button } from "@/components/ui/button"

const TITLES: Record<string, string> = {
  "/attendance": "Attendance",
  "/settings": "Settings",
  "/help": "Help & Support",
}

export default function ComingSoon() {
  const location = useLocation()
  const title = TITLES[location.pathname] ?? "This module"

  return (
    <DashboardLayout
      title={title}
      description="This module is planned for a future release."
      actions={
        <Button asChild variant="outline" className="h-9 px-3">
          <Link to="/dashboard">
            <ArrowLeft />
            Back to dashboard
          </Link>
        </Button>
      }
    >
      <div className="rounded-xl bg-card text-card-foreground ring-1 ring-foreground/10 p-12 flex flex-col items-center text-center gap-4">
        <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground">
          <Construction className="size-6" />
        </div>
        <div>
          <p className="font-medium text-foreground">{title} is coming soon</p>
          <p className="mt-1 text-sm text-muted-foreground">
            This section has not been built yet. Student management is
            available from the Students section in the sidebar.
          </p>
        </div>
        <Button asChild size="sm">
          <Link to="/students">Go to Students</Link>
        </Button>
      </div>
    </DashboardLayout>
  )
}
